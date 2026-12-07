"""IBM Careers' public job search feed.

IBM's careers page retrieves listings from its own public search service. The
adapter reads the same job records and sends candidates to IBM's job detail page
for manual review and application.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import TYPE_CHECKING, Any, Iterator

from ..answers import Answerer
from ..http import post_json
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)
SEARCH_URL = "https://www-api.ibm.com/search/api/v2"
CAREER_URL = "https://www.ibm.com/careers/search"
JOB_URL = "https://careers.ibm.com/careers/JobDetail?jobId={}"
PAGE_SIZE = 100


class IBM(Platform):
    name = "ibm"
    profile = "ats"
    discovery_uses_browser = False
    manual_apply = True

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        max_pages = max(1, min(5, int(self.config.get("max_pages", 1))))
        preferences = self.settings.preferences
        roles = [str(role).strip() for role in preferences.get("roles", []) if str(role).strip()]
        keywords = [str(word).strip() for word in preferences.get("must_have_keywords", []) if str(word).strip()]
        searches = list(dict.fromkeys(" ".join([role, *keywords]).strip() for role in roles)) or [" ".join(keywords)]
        seen: set[str] = set()
        for terms in searches:
            if not terms:
                continue
            for page_no in range(max_pages):
                payload = {
                    "appId": "careers",
                    "scopes": ["careers2"],
                    "query": {"bool": {"must": [{"multi_match": {
                        "query": terms,
                        "fields": ["title^4", "description", "field_keyword_08", "field_keyword_19"],
                    }}]}},
                    "size": PAGE_SIZE,
                    "from": page_no * PAGE_SIZE,
                    "sort": [{"_score": "desc"}, {"pageviews": "desc"}],
                    "lang": "zz",
                    "localeSelector": {},
                    "sm": {"query": "", "lang": "zz"},
                    "_source": [
                        "_id", "title", "url", "description", "field_keyword_08",
                        "field_keyword_17", "field_keyword_18", "field_keyword_19",
                    ],
                }
                try:
                    response: Any = post_json(SEARCH_URL, payload)
                except Exception as exc:
                    log.warning("IBM Careers search %r failed: %s", terms, exc)
                    break
                hits = response.get("hits", {}) if isinstance(response, dict) else {}
                rows = hits.get("hits", []) if isinstance(hits, dict) else []
                if not isinstance(rows, list) or not rows:
                    break
                for hit in rows:
                    source = hit.get("_source", {}) if isinstance(hit, dict) else {}
                    if not isinstance(source, dict):
                        continue
                    url = str(source.get("url", ""))
                    job_id = url.rsplit("jobId=", 1)[-1]
                    title = str(source.get("title", "")).strip()
                    if not job_id or not title or job_id in seen:
                        continue
                    seen.add(job_id)
                    url = url or JOB_URL.format(job_id)
                    yield JobPosting(
                        platform=self.name,
                        external_id=job_id,
                        url=url,
                        apply_url=url,
                        title=title,
                        company="IBM",
                        location=str(source.get("field_keyword_19", "")).strip(),
                        description=str(source.get("description", "")).strip(),
                        posted_at=None,
                    )
                total = hits.get("total", {})
                total = total.get("value", 0) if isinstance(total, dict) else total
                if len(rows) < PAGE_SIZE or (total and (page_no + 1) * PAGE_SIZE >= int(total)):
                    break

    def apply(self, page: "Page", job: sqlite3.Row, answerer: Answerer, dry_run: bool) -> ApplyResult:
        return ApplyResult("needs_attention", "Review and submit on IBM's official careers page.")
