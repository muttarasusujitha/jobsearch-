"""TCS iBegin's public job search, routed through its own careers page."""

from __future__ import annotations

import logging
import sqlite3
from typing import TYPE_CHECKING, Iterator

from ..answers import Answerer
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)
ROOT = "https://ibegin.tcsapps.com/candidate/next"
LANDING = ROOT + "/en-IN/landing"
SEARCH_API = ROOT + "/api/en-IN/search/jobs"
JOB_URL = ROOT + "/en-IN/jobs/{}"


class TCS(Platform):
    name = "tcs"
    profile = "tcs"
    discovery_uses_browser = True
    manual_apply = True

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        if page is None:
            return
        preferences = self.settings.preferences
        terms = [str(x).strip().casefold() for x in preferences.get("must_have_keywords", []) if str(x).strip()]
        if not terms:
            terms = [str(x).strip().casefold() for x in preferences.get("roles", []) if str(x).strip()]
        if not terms:
            terms = [""]
        max_pages = max(1, min(10, int(self.config.get("max_pages", 3))))
        try:
            page.goto(LANDING, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1200)
            if "/jobs/search" not in page.url:
                page.get_by_role("button", name="Search Jobs").click(timeout=5000)
                page.wait_for_timeout(1000)
            token = next((c.get("value", "") for c in page.context.cookies() if c.get("name") == "XSRF-TOKEN"), "")
            if not token:
                log.warning("TCS iBegin did not provide its public search token")
                return
        except Exception as exc:
            log.warning("TCS iBegin careers page failed to initialize: %s", exc)
            return

        seen: set[str] = set()
        for term in terms:
            for page_no in range(max_pages):
                payload = {
                    "includeRegularJob": True,
                    "includeWalkIn": True,
                    "searchTerms": [term] if term else [],
                    "jobLocationFilters": [],
                    "jobDomainFilters": [],
                    "experienceLevelFilters": [],
                    "skillFilters": [],
                    "relevancySortOrder": "desc",
                    "recentSortOrder": None,
                    "lastDateToApplySortOrder": None,
                    "page": page_no + 1,
                    "resultsPerPage": 50,
                }
                try:
                    response = page.evaluate(
                        """async ({url, body, token}) => {
                          const response = await fetch(url, {
                            method: 'POST',
                            headers: {
                              'content-type': 'application/json',
                              'accept': 'application/json, text/plain, */*',
                              'next-xsrf-token': token
                            },
                            body: JSON.stringify(body)
                          });
                          return {status: response.status, data: await response.json()};
                        }""",
                        {"url": SEARCH_API, "body": payload, "token": token},
                    )
                except Exception as exc:
                    log.warning("TCS iBegin search %r failed: %s", term, exc)
                    break
                if not isinstance(response, dict) or response.get("status") != 200:
                    log.warning("TCS iBegin search %r returned HTTP %s", term, response.get("status") if isinstance(response, dict) else "unknown")
                    break
                data = response.get("data", {}).get("payload", {})
                rows = data.get("content", []) if isinstance(data, dict) else []
                if not isinstance(rows, list) or not rows:
                    break
                for item in rows:
                    if not isinstance(item, dict):
                        continue
                    ident = str(item.get("id", "")).strip()
                    title = str(item.get("title", "")).strip()
                    if not ident or not title or ident in seen:
                        continue
                    seen.add(ident)
                    exp = ""
                    if item.get("minimumExperienceInYears") is not None or item.get("maximumExperienceInYears") is not None:
                        exp = f"Experience: {item.get('minimumExperienceInYears', '?')}-{item.get('maximumExperienceInYears', '?')} years"
                    skills = item.get("skills") or []
                    description = " | ".join(
                        x for x in (
                            str(item.get("domain", "")).strip(),
                            ("Skills: " + ", ".join(str(s) for s in skills)) if skills else "",
                            exp,
                        ) if x
                    )
                    url = JOB_URL.format(ident)
                    yield JobPosting(
                        platform=self.name,
                        external_id=ident,
                        url=url,
                        apply_url=url,
                        title=title,
                        company="TCS",
                        location=str(item.get("location", "")).strip(),
                        description=description,
                        posted_at=None,
                    )
                total = int(data.get("totalPages", 0) or 0)
                if data.get("last") or (total and page_no + 1 >= total):
                    break

    def apply(self, page: "Page", job: sqlite3.Row, answerer: Answerer, dry_run: bool) -> ApplyResult:
        return ApplyResult("needs_attention", "Sign in and review this opening on TCS iBegin before applying.")
