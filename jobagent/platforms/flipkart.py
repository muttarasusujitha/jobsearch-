"""Flipkart's public TurboHire career page listings."""

from __future__ import annotations

import html
import json
import logging
import re
import sqlite3
from typing import TYPE_CHECKING, Any, Iterator
from urllib.parse import urlencode

from ..answers import Answerer
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)
CAREERS = "https://flipkart.turbohire.co/dashboardv2"
TAG_RE = re.compile(r"<[^>]+>")


def _clean(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return html.unescape(re.sub(r"\s+", " ", TAG_RE.sub(" ", value))).strip()


class Flipkart(Platform):
    name = "flipkart"
    profile = "flipkart"
    discovery_uses_browser = True
    manual_apply = True

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        for site in self.config.get("sites", []):
            if not isinstance(site, dict) or not site.get("org_id"):
                continue
            org_id = str(site["org_id"])
            company = str(site.get("company", "Flipkart"))
            if page is None:
                continue
            board_url = CAREERS + "?" + urlencode({"orgId": org_id, "type": 0})
            captured: dict[str, Any] = {}

            def capture(response: Any) -> None:
                if "/careerpagev2/filteredjobs" in response.url:
                    try:
                        captured["data"] = response.json()
                    except Exception:
                        return

            try:
                page.on("response", capture)
                page.goto(board_url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(2500)
            except Exception as exc:
                log.warning("Flipkart career board %s failed: %s", company, exc)
                continue
            finally:
                try:
                    page.remove_listener("response", capture)
                except Exception:
                    pass
            response = captured.get("data")
            if not isinstance(response, dict):
                log.warning("Flipkart career board %s returned no public job list", company)
                continue
            jobs = response.get("Result", []) if isinstance(response, dict) else []
            if not isinstance(jobs, list):
                continue
            for item in jobs:
                if not isinstance(item, dict):
                    continue
                ident = str(item.get("JobId") or item.get("JobCode") or "").strip()
                title = str(item.get("JobTitle") or "").strip()
                if not ident or not title:
                    continue
                locations = item.get("Location") or ""
                if isinstance(locations, str):
                    try:
                        locations = json.loads(locations)
                    except json.JSONDecodeError:
                        locations = [locations]
                location = "; ".join(
                    str(loc.get("Address", "")).strip()
                    for loc in locations if isinstance(loc, dict) and loc.get("Address")
                ) if isinstance(locations, list) else str(locations)
                skills = item.get("Skills") or []
                description = _clean(str(item.get("JobDescV2") or item.get("JobDesc") or ""))
                if skills:
                    description = (description + "\nSkills: " + ", ".join(str(x) for x in skills)).strip()
                url = CAREERS + "?" + urlencode({"orgId": org_id, "jobId": item.get("JobIdObfuscated") or ident, "type": 0})
                yield JobPosting(
                    platform=self.name,
                    external_id=f"{org_id}:{ident}",
                    url=url,
                    apply_url=url,
                    title=title,
                    company=str(item.get("ClientName") or company),
                    location=location,
                    description=description,
                    posted_at=str(item.get("PublishedDate") or item.get("UpdatedDate") or "") or None,
                )

    def apply(self, page: "Page", job: sqlite3.Row, answerer: Answerer, dry_run: bool) -> ApplyResult:
        return ApplyResult("needs_attention", "Review and submit on Flipkart's official TurboHire career page.")
