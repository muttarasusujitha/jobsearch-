"""MongoDB persistence for jobs, status history, email tracking, and API tasks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from .config import MONGODB_DATABASE, MONGODB_URI
from .models import JobPosting

STATUSES = [
    "discovered", "matched", "approved", "skipped", "needs_attention", "failed",
    "applied", "viewed", "shortlisted", "interview", "offer", "rejected",
]
TRACKING_RANK = {"applied": 0, "viewed": 1, "shortlisted": 2, "interview": 3, "offer": 4}
POST_APPLY = set(TRACKING_RANK) | {"rejected"}

_client: MongoClient | None = None
_db: Database | None = None
_indexes_ready = False


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def start_of_local_day_utc() -> str:
    local_midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return local_midnight.astimezone(timezone.utc).isoformat(timespec="seconds")


def connect() -> Database:
    """Return the process-wide MongoDB database handle and ensure indexes exist."""
    global _client, _db, _indexes_ready
    if _db is None:
        _client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
        _db = _client[MONGODB_DATABASE]
    if not _indexes_ready:
        _db.jobs.create_index([("id", ASCENDING)], unique=True)
        _db.jobs.create_index([("platform", ASCENDING), ("external_id", ASCENDING)], unique=True)
        _db.jobs.create_index([("status", ASCENDING), ("score", DESCENDING)])
        _db.jobs.create_index([("applied_at", ASCENDING)])
        _db.events.create_index([("id", ASCENDING)], unique=True)
        _db.events.create_index([("job_id", ASCENDING), ("id", DESCENDING)])
        _db.processed_emails.create_index([("message_id", ASCENDING)], unique=True)
        _db.service_tasks.create_index([("created_at", DESCENDING)])
        _db.source_health.create_index([("platform", ASCENDING)], unique=True)
        _indexes_ready = True
    return _db


def configure(uri: str | None = None, database_name: str | None = None) -> None:
    """Select a MongoDB database before seeding or starting a service process."""
    global MONGODB_URI, MONGODB_DATABASE
    global _client, _db, _indexes_ready
    close()
    if uri:
        MONGODB_URI = uri
    if database_name:
        MONGODB_DATABASE = database_name
    _indexes_ready = False


def ping() -> None:
    client = _client or MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
    finally:
        if client is not _client:
            client.close()


def close() -> None:
    global _client, _db, _indexes_ready
    if _client is not None:
        _client.close()
    _client = None
    _db = None
    _indexes_ready = False


def _next_id(database: Database, counter: str) -> int:
    row = database.counters.find_one_and_update(
        {"_id": counter}, {"$inc": {"value": 1}}, upsert=True, return_document=ReturnDocument.AFTER,
    )
    return int(row["value"])


def _add_event(database: Database, job_id: int, status: str, note: str, created_at: str) -> None:
    database.events.insert_one({
        "id": _next_id(database, "events"),
        "job_id": int(job_id),
        "status": status,
        "note": note or "",
        "created_at": created_at,
    })


def upsert_job(database: Database, job: JobPosting) -> tuple[int, bool]:
    """Insert a new opening or fill in missing detail on an existing one."""
    existing = database.jobs.find_one({"platform": job.platform, "external_id": job.external_id})
    if existing:
        updates = {key: value for key, value in {
            "description": job.description, "company": job.company, "location": job.location,
            "apply_url": job.apply_url, "application_deadline": job.application_deadline,
        }.items() if value}
        for key, value in updates.copy().items():
            if existing.get(key):
                updates.pop(key)
        if updates:
            database.jobs.update_one({"_id": existing["_id"]}, {"$set": updates})
        return int(existing["id"]), False

    ts = now_iso()
    job_id = _next_id(database, "jobs")
    document = {
        "id": job_id, "platform": job.platform, "external_id": job.external_id,
        "url": job.url, "apply_url": job.apply_url, "title": job.title,
        "company": job.company or "", "location": job.location or "",
        "description": job.description or "", "posted_at": job.posted_at,
        "application_deadline": job.application_deadline,
        "source_kind": job.source_kind,
        "discovered_at": ts, "score": None, "match_reasons": "",
        "status": "discovered", "status_updated_at": ts, "applied_at": None, "notes": "",
    }
    try:
        database.jobs.insert_one(document)
    except DuplicateKeyError:
        duplicate = database.jobs.find_one({"platform": job.platform, "external_id": job.external_id})
        return int(duplicate["id"]), False
    _add_event(database, job_id, "discovered", "", ts)
    return job_id, True


def insert_job(database: Database, document: dict[str, Any], events: list[tuple[str, str, str]]) -> int:
    """Insert a prepared job and its initial history (used by demo data)."""
    job_id = _next_id(database, "jobs")
    saved = dict(document)
    saved["id"] = job_id
    database.jobs.insert_one(saved)
    for status, note, created_at in events:
        _add_event(database, job_id, status, note, created_at)
    return job_id


def get_job(database: Database, job_id: int) -> dict[str, Any] | None:
    return database.jobs.find_one({"id": int(job_id)})


def update_job_fields(database: Database, job_id: int, fields: dict[str, Any]) -> None:
    if fields:
        database.jobs.update_one({"id": int(job_id)}, {"$set": fields})


def set_score(database: Database, job_id: int, score: float, reasons: str) -> None:
    update_job_fields(database, job_id, {"score": score, "match_reasons": reasons})


def reset_job_status(database: Database, job_id: int, status: str) -> None:
    database.jobs.update_one({"id": int(job_id)}, {"$set": {"status": status}})


def set_status(database: Database, job_id: int, status: str, note: str = "") -> None:
    if status not in STATUSES:
        raise ValueError(f"Unknown status: {status}")
    ts = now_iso()
    update: dict[str, Any] = {"status": status, "status_updated_at": ts}
    if status == "applied":
        update["applied_at"] = {"$ifNull": ["$applied_at", ts]}
        database.jobs.update_one({"id": int(job_id)}, [{"$set": update}])
    else:
        database.jobs.update_one({"id": int(job_id)}, {"$set": update})
    _add_event(database, int(job_id), status, note, ts)


def is_forward_move(current: str, new: str) -> bool:
    if current not in POST_APPLY or current in ("offer", "rejected"):
        return False
    if new == "rejected":
        return True
    return TRACKING_RANK.get(new, -1) > TRACKING_RANK.get(current, -1)


def jobs_with_status(database: Database, *statuses: str) -> list[dict[str, Any]]:
    return list(database.jobs.find({"status": {"$in": list(statuses)}}).sort([("score", DESCENDING), ("id", ASCENDING)]))


def applied_count_since(database: Database, since_iso: str, platform: str | None = None) -> int:
    query: dict[str, Any] = {"applied_at": {"$gte": since_iso, "$ne": None}}
    if platform:
        query["platform"] = platform
    return int(database.jobs.count_documents(query))


def status_counts(database: Database) -> dict[str, int]:
    counts = {status: 0 for status in STATUSES}
    for item in database.jobs.aggregate([{"$group": {"_id": "$status", "count": {"$sum": 1}}}]):
        counts[item["_id"]] = item["count"]
    return counts


def latest_notes(database: Database, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = database.events.aggregate([
        {"$match": {"job_id": {"$in": [int(job_id) for job_id in ids]}}},
        {"$sort": {"id": -1}},
        {"$group": {"_id": "$job_id", "note": {"$first": "$note"}}},
    ])
    return {int(row["_id"]): row.get("note", "") for row in rows}


def latest_event(database: Database) -> str | None:
    row = database.events.find_one(sort=[("id", DESCENDING)])
    return row.get("created_at") if row else None


def record_source_health(
    database: Database, platform: str, *, state: str, discovered: int = 0,
    error: str = "", action: str = "discover",
) -> None:
    """Persist the most recent source result for operator-facing health checks."""
    database.source_health.update_one(
        {"platform": platform},
        {"$set": {
            "platform": platform, "state": state, "action": action,
            "discovered": int(discovered), "error": error[:500],
            "updated_at": now_iso(),
        }},
        upsert=True,
    )


def recent_events(database: Database, limit: int = 7) -> list[dict[str, Any]]:
    events = list(database.events.find({
        "status": {"$in": ["applied", "viewed", "shortlisted", "interview", "offer", "rejected", "needs_attention"]}
    }, {"_id": 0}).sort("id", DESCENDING).limit(limit))
    jobs_by_id = {row["id"]: row for row in database.jobs.find({"id": {"$in": [e["job_id"] for e in events]}})}
    return [{**event, **{key: jobs_by_id.get(event["job_id"], {}).get(key, "") for key in ("platform", "title", "company")}}
            for event in events if event["job_id"] in jobs_by_id]


def find_job_candidates(database: Database) -> list[dict[str, Any]]:
    statuses = ["applied", "viewed", "shortlisted", "interview", "needs_attention"]
    return list(database.jobs.find({"status": {"$in": statuses}}).sort("applied_at", DESCENDING))


def email_processed(database: Database, message_id: str) -> bool:
    return database.processed_emails.find_one({"message_id": message_id}, {"_id": 1}) is not None


def mark_email_processed(
    database: Database, message_id: str, job_id: int | None, classification: str | None,
    subject: str, sender: str, received_at: str,
) -> None:
    database.processed_emails.update_one(
        {"message_id": message_id},
        {"$setOnInsert": {
            "message_id": message_id, "job_id": job_id, "classification": classification,
            "subject": subject[:300], "sender": sender[:200], "received_at": received_at,
            "processed_at": now_iso(),
        }},
        upsert=True,
    )


def create_manual_application(
    database: Database, *, platform: str, url: str, title: str, company: str, location: str,
) -> int:
    existing = database.jobs.find_one({"platform": platform, "url": url, "status": "applied"})
    if existing:
        return int(existing["id"])
    ts = now_iso()
    job_id = _next_id(database, "jobs")
    database.jobs.insert_one({
        "id": job_id, "platform": platform, "external_id": f"manual-{job_id}",
        "url": url, "apply_url": url, "title": title, "company": company, "location": location,
        "description": "", "posted_at": None, "discovered_at": ts, "score": None,
        "match_reasons": "", "status": "applied", "status_updated_at": ts,
        "applied_at": ts, "notes": "Manually entered in dashboard",
    })
    _add_event(database, job_id, "applied", "Manual application entered in dashboard", ts)
    return job_id
