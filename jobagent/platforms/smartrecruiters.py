"""SmartRecruiters public job boards.

Discovery uses SmartRecruiters' public Posting API. Applying stays on the
company's hosted career page so candidates can complete any required account,
screening, or verification steps themselves.
"""

from __future__ import annotations

import logging
import sqlite3
import urllib.error
from typing import TYPE_CHECKING, Any, Iterator
from urllib.parse import urlencode

from ..answers import Answerer
from ..http import get_json
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)
API = "https://api.smartrecruiters.com/v1/companies/{company}/postings"
CAREERS = "https://careers.smartrecruiters.com/{company}/{posting}"


class SmartRecruiters(Platform):
    name = "smartrecruiters"
    profile = "ats"
    discovery_uses_browser = False
    manual_apply = True

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        max_pages = max(1, int(self.config.get("max_pages", 5)))
        page_size = min(100, max(1, int(self.config.get("page_size", 100))))
        max_details = max(0, int(self.config.get("max_details_per_company", 40)))

        for entry in self.config.get("companies", []):
            if isinstance(entry, dict):
                slug = str(entry.get("slug", "")).strip()
                display_name = str(entry.get("company", slug)).strip()
            else:
                slug = str(entry).strip()
                display_name = slug
            if not slug:
                continue

            offset = 0
            seen: set[str] = set()
            detail_count = 0
            for _ in range(max_pages):
                url = API.format(company=slug) + "?" + urlencode({"limit": page_size, "offset": offset})
                try:
                    response = get_json(url)
                except urllib.error.HTTPError as exc:
                    log.warning("SmartRecruiters board %r not found (%s). Check the company identifier.", slug, exc.code)
                    break
                except Exception as exc:
                    log.warning("SmartRecruiters board %r failed: %s", slug, exc)
                    break

                postings = response.get("content", []) if isinstance(response, dict) else []
                if not postings:
                    break
                for item in postings:
                    posting_id = str(item.get("id", ""))
                    if not posting_id or posting_id in seen:
                        continue
                    seen.add(posting_id)
                    detail: dict[str, Any] = {}
                    if detail_count < max_details:
                        try:
                            detail = get_json(API.format(company=slug) + "/" + posting_id)
                            detail_count += 1
                        except Exception as exc:
                            log.debug("SmartRecruiters detail %s/%s failed: %s", slug, posting_id, exc)
                    location_data = item.get("location") or {}
                    location = ", ".join(
                        str(location_data.get(key, "")).strip()
                        for key in ("city", "region", "country")
                        if location_data.get(key)
                    )
                    if location_data.get("remote") and "remote" not in location.lower():
                        location = f"{location} (Remote)".strip()
                    sections = (detail.get("jobAd") or {}).get("sections") or {}
                    description = "\n\n".join(
                        str(section.get("text", ""))
                        for section in sections.values()
                        if isinstance(section, dict) and section.get("text")
                    )
                    company_data = item.get("company") or {}
                    company_name = company_data.get("name") or display_name
                    yield JobPosting(
                        platform=self.name,
                        external_id=f"{slug}:{posting_id}",
                        url=CAREERS.format(company=slug, posting=posting_id),
                        apply_url=CAREERS.format(company=slug, posting=posting_id),
                        title=item.get("name", ""),
                        company=company_name,
                        location=location,
                        description=description,
                        posted_at=item.get("releasedDate"),
                    )

                total = int(response.get("totalFound", 0) or 0)
                offset += len(postings)
                if len(postings) < page_size or (total and offset >= total):
                    break

    def apply(self, page: "Page", job: sqlite3.Row, answerer: Answerer, dry_run: bool) -> ApplyResult:
        return ApplyResult(
            "needs_attention",
            "Open the company's SmartRecruiters page to review and submit the application.",
        )
