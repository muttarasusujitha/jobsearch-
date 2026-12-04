"""Matching agent: scores discovered jobs and routes them."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from .. import db
from ..config import Settings
from ..matching import score_job
from ..models import JobPosting

log = logging.getLogger(__name__)


def row_to_posting(row: Mapping[str, Any]) -> JobPosting:
    return JobPosting(
        platform=row["platform"],
        external_id=row["external_id"],
        url=row["url"],
        title=row["title"],
        company=row["company"],
        location=row["location"],
        description=row["description"],
        apply_url=row["apply_url"],
    )


def match_job(database, settings: Settings, row: Mapping[str, Any]) -> bool:
    """Score one job and set it to matched/approved/skipped. Returns True if it passed."""
    result = score_job(row_to_posting(row), settings.preferences)
    db.set_score(database, row["id"], result.score, " | ".join(result.reasons))
    if not result.passed:
        db.set_status(database, row["id"], "skipped", result.reasons[-1] if result.reasons else "")
        return False
    next_status = "matched" if settings.review_mode else "approved"
    db.set_status(database, row["id"], next_status, f"Score {result.score}")
    return True


def match_pending(database, settings: Settings) -> dict[str, int]:
    stats = {"matched": 0, "skipped": 0}
    for row in db.jobs_with_status(database, "discovered"):
        if match_job(database, settings, row):
            stats["matched"] += 1
        else:
            stats["skipped"] += 1
    log.info("Matching: %d passed, %d skipped", stats["matched"], stats["skipped"])
    return stats


def rescore_all(database, settings: Settings) -> dict[str, int]:
    """Re-run matching on matched/skipped jobs after you change your preferences."""
    rows = db.jobs_with_status(database, "matched", "skipped")
    for row in rows:
        db.reset_job_status(database, row["id"], "discovered")
    return match_pending(database, settings)
