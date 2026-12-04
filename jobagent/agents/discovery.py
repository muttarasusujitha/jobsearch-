"""Discovery agent: collects job openings from every enabled platform."""

from __future__ import annotations

import logging
from contextlib import nullcontext

from .. import db
from ..browser import BrowserSession
from ..config import Settings
from ..platforms import PLATFORMS
from .matcher import match_pending

log = logging.getLogger(__name__)


def run_discovery(settings: Settings, platforms: list[str] | None = None, headless: bool = False) -> dict[str, int]:
    database = db.connect()
    names = platforms or settings.enabled_platforms
    stats: dict[str, int] = {}
    failures: list[str] = []
    for name in names:
        cls = PLATFORMS.get(name)
        if not cls:
            log.warning("Unknown platform %r (available: %s)", name, ", ".join(PLATFORMS))
            continue
        adapter = cls(settings, headless=headless)
        new = 0
        try:
            session = BrowserSession(adapter.profile, headless=headless) if adapter.discovery_uses_browser else nullcontext()
            with session as s:
                page = s.new_page() if s else None
                for posting in adapter.discover(page):
                    _, created = db.upsert_job(database, posting)
                    new += int(created)
        except Exception as exc:
            log.error("Discovery failed on %s: %s", name, exc)
            message = str(exc)
            failures.append(f"{name}: {message}")
            db.record_source_health(database, name, state="failed", discovered=new, error=message)
            if "not logged in" in str(exc).lower():
                database.connections.update_one(
                    {"platform": name},
                    {"$set": {
                        "platform": name, "connected": False, "error": str(exc),
                        "updated_at": db.now_iso(),
                    }},
                    upsert=True,
                )
        else:
            # A source returning no openings is still healthy; it is different
            # from an inaccessible session or a changed site layout.
            db.record_source_health(database, name, state="healthy", discovered=new)
        stats[name] = new
        log.info("%s: %d new jobs", name, new)
    stats.update({f"match_{k}": v for k, v in match_pending(database, settings).items()})
    if failures:
        raise RuntimeError("Some sources failed; any collected jobs were saved. " + "; ".join(failures))
    return stats
