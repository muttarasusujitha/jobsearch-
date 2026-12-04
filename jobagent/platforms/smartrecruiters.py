"""Public job postings from SmartRecruiters career sites.

Configure identifiers from careers.smartrecruiters.com URLs. Discovery uses the
public Posting API; applications are completed through the employer's public form; bot checks and unanswered fields pause for review.
"""

from __future__ import annotations

import logging
import urllib.error
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterator
from urllib.parse import urlencode

from ..answers import Answerer
from ..browser import body_contains, captcha_present, click_first, fill_form, wait_for_human
from ..http import get_json
from ..matching import clean_text, title_similarity
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)

API = "https://api.smartrecruiters.com/v1/companies/{identifier}/postings"
PAGE_SIZE = 100


@dataclass
class SmartRecruitersCompany:
    identifier: str
    name: str


def parse_company(entry: Any) -> SmartRecruitersCompany:
    if isinstance(entry, dict):
        identifier = str(entry.get("identifier") or entry.get("id") or "").strip()
        name = str(entry.get("company") or entry.get("name") or identifier).strip()
    else:
        identifier = str(entry).strip()
        name = identifier
    if not identifier:
        raise ValueError("SmartRecruiters company needs an identifier")
    return SmartRecruitersCompany(identifier=identifier, name=name)


class SmartRecruiters(Platform):
    name = "smartrecruiters"
    profile = "ats"
    discovery_uses_browser = False
    manual_apply = False

    def companies(self) -> list[SmartRecruitersCompany]:
        out = []
        for entry in self.config.get("companies", []):
            try:
                out.append(parse_company(entry))
            except ValueError as exc:
                log.warning("%s", exc)
        return out

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        roles = self.settings.preferences.get("roles", []) or [""]
        max_pages = max(1, int(self.config.get("max_pages", 2)))
        max_details = max(0, int(self.config.get("max_details_per_company", 40)))
        for company in self.companies():
            seen: set[str] = set()
            details_fetched = 0
            for role in roles:
                for page_no in range(max_pages):
                    params = {"limit": PAGE_SIZE, "offset": page_no * PAGE_SIZE}
                    if role:
                        params["q"] = role
                    url = f"{API.format(identifier=company.identifier)}?{urlencode(params)}"
                    try:
                        data = get_json(url)
                    except urllib.error.HTTPError as exc:
                        log.warning("SmartRecruiters %s: HTTP %s. Check the public board identifier.", company.name, exc.code)
                        break
                    except Exception as exc:
                        log.warning("SmartRecruiters %s search failed: %s", company.name, exc)
                        break

                    postings = data.get("content") or []
                    if not postings:
                        break
                    for posting in postings:
                        job_id = str(posting.get("id") or posting.get("uuid") or "")
                        title = str(posting.get("name") or "").strip()
                        if not job_id or job_id in seen or not title:
                            continue
                        seen.add(job_id)
                        if roles and max(title_similarity(title, item) for item in roles) < 0.35:
                            continue

                        detail: dict[str, Any] = {}
                        if details_fetched < max_details:
                            details_fetched += 1
                            try:
                                detail = get_json(f"{API.format(identifier=company.identifier)}/{job_id}")
                            except Exception as exc:
                                log.debug("SmartRecruiters detail %s failed: %s", job_id, exc)

                        detail_company = detail.get("company") or {}
                        location = _location(posting.get("location") or detail.get("location") or {})
                        sections = ((detail.get("jobAd") or {}).get("sections") or {})
                        description = "\n\n".join(
                            clean_text(str((sections.get(key) or {}).get("text") or ""))
                            for key in ("jobDescription", "qualifications", "additionalInformation")
                            if (sections.get(key) or {}).get("text")
                        )
                        url = str(detail.get("postingUrl") or "").strip()
                        apply_url = str(detail.get("applyUrl") or "").strip()
                        if not url:
                            url = f"https://jobs.smartrecruiters.com/{company.identifier}/{job_id}"
                        yield JobPosting(
                            platform=self.name,
                            external_id=f"{company.identifier}:{job_id}",
                            url=url,
                            apply_url=apply_url or url,
                            title=title,
                            company=str(detail_company.get("name") or company.name),
                            location=location,
                            description=description,
                            posted_at=posting.get("releasedDate") or detail.get("releasedDate"),
                            application_deadline=posting.get("expirationDate") or detail.get("expirationDate"),
                        )

                    total = int(data.get("totalFound") or 0)
                    if len(postings) < PAGE_SIZE or (total and (page_no + 1) * PAGE_SIZE >= total):
                        break
            log.info("SmartRecruiters %s: %d postings seen", company.name, len(seen))

    def apply(self, page: "Page | None", job: dict, answerer: Answerer, dry_run: bool) -> ApplyResult:
        if page is None:
            return ApplyResult("needs_attention", "Browser page unavailable")

        target = job.get("apply_url") or job["url"]
        page.goto(target, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        if body_contains(page, ["job is no longer available", "posting is closed", "position has been filled"]):
            return ApplyResult("failed", "Job is closed")

        visible_fields = page.locator("input:not([type='hidden']), textarea, select").count()
        if not visible_fields:
            click_first(page, [
                "button:has-text('Apply now')", "a:has-text('Apply now')",
                "button:has-text('Apply')", "a:has-text('Apply')",
            ], timeout=2000)
            page.wait_for_timeout(1500)

        if body_contains(page, ["sign in to apply", "log in to apply", "create an account to apply"]):
            return ApplyResult("needs_attention", "Sign in or create the employer account in the browser, then retry")

        unanswered = fill_form(page, page, answerer, self.settings.resume_path)
        if unanswered:
            return ApplyResult("needs_attention", "Unanswered: " + "; ".join(unanswered[:8]))
        if dry_run:
            return ApplyResult("dry_run", "Application form filled, not submitted")
        if captcha_present(page):
            return ApplyResult("needs_attention", "CAPTCHA or bot verification required before submission")

        submit = [
            "button[type='submit']", "input[type='submit']",
            "button:has-text('Submit application')", "button:has-text('Submit')",
            "button:has-text('Apply now')", "button:has-text('Apply')",
        ]
        if not click_first(page, submit, timeout=2500):
            return ApplyResult("needs_attention", "Application submit button not found")
        page.wait_for_timeout(4000)

        def done() -> bool:
            return body_contains(page, [
                "application submitted", "thank you for applying", "thank you for your application",
                "your application has been submitted", "we have received your application",
            ]) or "confirmation" in page.url.lower()

        if done():
            return ApplyResult("applied", "SmartRecruiters confirmed the application")
        if captcha_present(page):
            if wait_for_human(page, "SmartRecruiters requires verification. Complete it in the browser window.", done, self.headless):
                return ApplyResult("applied", "Completed after manual verification")
            return ApplyResult("needs_attention", "CAPTCHA or bot verification required")
        errors = page.locator("[class*='error' i]:visible, [aria-invalid='true']").all_inner_texts()[:5]
        return ApplyResult("needs_attention", "Submission not confirmed. " + "; ".join(e.strip() for e in errors if e.strip()))


def _location(value: Any) -> str:
    if isinstance(value, str):
        return value
    parts = [str(value.get(key) or "").strip() for key in ("city", "region", "country")]
    location = ", ".join(part for part in parts if part)
    if value.get("remote") and "remote" not in location.lower():
        location = f"{location} (Remote)".strip()
    return location
