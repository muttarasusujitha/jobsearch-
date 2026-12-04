"""One-time, resumable import of the former SQLite store into MongoDB."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from pymongo.database import Database


def migrate_sqlite(source: Path, database: Database) -> dict[str, int | bool]:
    """Copy legacy jobs, event history, and processed mail without deleting SQLite."""
    source = source.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"SQLite database not found: {source}")

    marker_id = f"sqlite-import:{source}"
    marker = database.migration_meta.find_one({"_id": marker_id})
    if marker and marker.get("status") == "complete":
        return {"already_migrated": True, "jobs": marker.get("jobs", 0), "events": marker.get("events", 0), "processed_emails": marker.get("processed_emails", 0)}
    if not marker and any(database[name].count_documents({}) for name in ("jobs", "events", "processed_emails")):
        raise RuntimeError("MongoDB already contains job data. Import into an empty database to avoid mixing records.")
    if not marker:
        database.migration_meta.insert_one({"_id": marker_id, "status": "in_progress", "source": str(source)})

    connection = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        table_names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required = {"jobs", "events", "processed_emails"}
        if not required.issubset(table_names):
            raise RuntimeError(f"SQLite database is missing tables: {', '.join(sorted(required - table_names))}")

        jobs = [dict(row) for row in connection.execute("SELECT * FROM jobs ORDER BY id")]
        events = [dict(row) for row in connection.execute("SELECT * FROM events ORDER BY id")]
        emails = [dict(row) for row in connection.execute("SELECT * FROM processed_emails ORDER BY processed_at")]
    finally:
        connection.close()

    for job in jobs:
        database.jobs.update_one({"id": job["id"]}, {"$setOnInsert": job}, upsert=True)
    for event in events:
        database.events.update_one({"id": event["id"]}, {"$setOnInsert": event}, upsert=True)
    for email in emails:
        database.processed_emails.update_one(
            {"message_id": email["message_id"]}, {"$setOnInsert": email}, upsert=True,
        )

    database.counters.update_one(
        {"_id": "jobs"}, {"$max": {"value": max((int(row["id"]) for row in jobs), default=0)}}, upsert=True,
    )
    database.counters.update_one(
        {"_id": "events"}, {"$max": {"value": max((int(row["id"]) for row in events), default=0)}}, upsert=True,
    )
    result: dict[str, Any] = {
        "_id": marker_id, "status": "complete", "source": str(source),
        "jobs": len(jobs), "events": len(events), "processed_emails": len(emails),
    }
    database.migration_meta.replace_one({"_id": marker_id}, result, upsert=True)
    return {"already_migrated": False, "jobs": len(jobs), "events": len(events), "processed_emails": len(emails)}
