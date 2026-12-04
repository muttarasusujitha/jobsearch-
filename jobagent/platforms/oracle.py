"""Oracle Recruiting Candidate Experience career sites.

Oracle Candidate Experience exposes the same public job search REST resource
used by its career pages. Set each site's full Candidate Experience URL in
``[platforms.oracle]``; applications use the visible candidate form and pause for account or consent steps.
"""

from __future__ import annotations

import logging
import urllib.error
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterator
from urllib.parse import urlencode, urlparse

from ..answers import Answerer
from ..browser import apply_public_form
from ..http import get_json
from ..matching import clean_text
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)

API_PATH = "/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
PAGE_SIZE = 100


@dataclass
class OracleSite:
    host: str
    language: str
    site_number: str
    company: str

    @property
    def base_url(self) -> str:
        return f"https://{self.host}"


def parse_site(entry: Any) -> OracleSite:
    url = entry.get("url", "") if isinstance(entry, dict) else str(entry)
    parsed = urlparse(url.strip())
    parts = [part for part in parsed.path.split("/") if part]
    try:
        marker = parts.index("CandidateExperience")
        language, sites, site_number = parts[marker + 1 : marker + 4]
    except (ValueError, IndexError) as exc:
        raise ValueError(f"Oracle careers URL must contain /hcmUI/CandidateExperience/<language>/sites/<site>: {url!r}") from exc
    if sites != "sites" or not parsed.netloc:
        raise ValueError(f"Invalid Oracle Candidate Experience URL: {url!r}")
    if not parsed.netloc.endswith("oraclecloud.com"):
        raise ValueError(f"Oracle Candidate Experience host must be on oraclecloud.com: {url!r}")
    company = entry.get("company") if isinstance(entry, dict) else None
    return OracleSite(parsed.netloc, language, site_number, company or "Oracle career site")


class Oracle(Platform):
    name = "oracle"
    profile = "ats"
    discovery_uses_browser = False
    manual_apply = False

    def sites(self) -> list[OracleSite]:
        out = []
        for entry in self.config.get("sites", []):
            try:
                out.append(parse_site(entry))
            except ValueError as exc:
                log.warning("%s", exc)
        return out

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        roles = self.settings.preferences.get("roles", []) or [""]
        max_pages = max(1, int(self.config.get("max_pages", 3)))
        for site in self.sites():
            seen: set[str] = set()
            for role in roles:
                for page_no in range(max_pages):
                    finder = (
                        f"findReqs;siteNumber={site.site_number},limit={PAGE_SIZE},"
                        f"offset={page_no * PAGE_SIZE},sortBy=POSTING_DATES_DESC"
                    )
                    if role:
                        finder += f",keyword={role}"
                    url = f"{site.base_url}{API_PATH}?{urlencode({'onlyData': 'true', 'finder': finder})}"
                    try:
                        data = get_json(url)
                    except urllib.error.HTTPError as exc:
                        log.warning("Oracle %s: HTTP %s. Check the site URL.", site.company, exc.code)
                        break
                    except Exception as exc:
                        log.warning("Oracle %s search failed: %s", site.company, exc)
                        break

                    items = data.get("items") or []
                    if not items:
                        break
                    for item in items:
                        job_id = str(item.get("Id") or item.get("RequisitionId") or "")
                        title = str(item.get("Title") or item.get("OtherRequisitionTitle") or "").strip()
                        if not job_id or job_id in seen or not title:
                            continue
                        seen.add(job_id)
                        location = str(item.get("PrimaryLocation") or item.get("Location") or "").strip()
                        summary = item.get("ShortDescriptionStr") or item.get("ShortDescription") or item.get("ExternalDescription") or ""
                        url = f"{site.base_url}/hcmUI/CandidateExperience/{site.language}/sites/{site.site_number}/job/{job_id}"
                        yield JobPosting(
                            platform=self.name,
                            external_id=f"{site.host}:{site.site_number}:{job_id}",
                            url=url,
                            apply_url=url,
                            title=title,
                            company=site.company,
                            location=location,
                            description=clean_text(str(summary)),
                            posted_at=item.get("ExternalPostedStartDate") or item.get("PostingStartDate"),
                            application_deadline=item.get("ExternalPostedEndDate") or item.get("PostingEndDate"),
                        )

                    count = int(data.get("count") or len(items))
                    if not data.get("hasMore", count == PAGE_SIZE) or count < PAGE_SIZE:
                        break
            log.info("Oracle %s: %d postings seen", site.company, len(seen))

    def apply(self, page: "Page | None", job: dict, answerer: Answerer, dry_run: bool) -> ApplyResult:
        return apply_public_form(
            page, job, answerer, self.settings.resume_path,
            source="Oracle Candidate Experience", dry_run=dry_run, headless=self.headless,
            start_selectors=[
                "button[data-automation-id='applyButton']", "a[data-automation-id='applyButton']",
                "button:has-text('Apply')", "a:has-text('Apply')",
                "button:has-text('Apply Now')", "a:has-text('Apply Now')",
            ],
            submit_selectors=[
                "button[data-automation-id='submitBtn']", "button[type='submit']",
                "input[type='submit']", "button:has-text('Submit application')",
                "button:has-text('Submit')",
            ],
            closed_phrases=["job is no longer available", "position has been filled", "job not found"],
            login_phrases=["sign in to apply", "sign in to continue", "candidate account required", "create an account to apply"],
            success_phrases=["application submitted", "thank you for applying", "application received", "application complete"],
        )
