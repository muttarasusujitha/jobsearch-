"""Zoho's public Zoho Recruit career board feeds."""

from __future__ import annotations

import logging
import sqlite3
from typing import TYPE_CHECKING, Any, Iterator

from ..answers import Answerer
from ..http import get_json
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)


class Zoho(Platform):
    name = "zoho"
    profile = "ats"
    discovery_uses_browser = False
    manual_apply = True

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        seen: set[str] = set()
        for site in self.config.get("sites", []):
            if not isinstance(site, dict) or not site.get("url"):
                continue
            company = str(site.get("company", "Zoho"))
            try:
                response: Any = get_json(str(site["url"]))
            except Exception as exc:
                log.warning("Zoho careers board %s failed: %s", company, exc)
                continue
            jobs = response.get("data", []) if isinstance(response, dict) else []
            if not isinstance(jobs, list):
                continue
            for item in jobs:
                if not isinstance(item, dict) or item.get("Publish") is False:
                    continue
                ident = str(item.get("id", "")).strip()
                title = str(item.get("Posting_Title") or item.get("Job_Opening_Name") or "").strip()
                if not ident or not title:
                    continue
                key = f"{url_host(site['url'])}:{ident}"
                if key in seen:
                    continue
                seen.add(key)
                location = ", ".join(
                    str(item.get(field, "")).strip()
                    for field in ("City", "State", "Province", "Country", "Country1")
                    if item.get(field)
                )
                if item.get("Remote_Job") and "remote" not in location.casefold():
                    location = f"{location} (Remote)".strip()
                url = str(item.get("$url") or site["url"])
                yield JobPosting(
                    platform=self.name,
                    external_id=key,
                    url=url,
                    apply_url=url,
                    title=title,
                    company=company,
                    location=location,
                    description=str(item.get("Job_Description") or "").strip(),
                    posted_at=str(item.get("Date_Opened") or "") or None,
                )

    def apply(self, page: "Page", job: sqlite3.Row, answerer: Answerer, dry_run: bool) -> ApplyResult:
        return ApplyResult("needs_attention", "Review and submit on Zoho Careers.")


def url_host(url: str) -> str:
    from urllib.parse import urlparse

    return urlparse(url).netloc.casefold()
