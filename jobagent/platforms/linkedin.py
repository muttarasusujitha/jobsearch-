"""LinkedIn Easy Apply.

Log in once with `python -m jobagent login linkedin`. LinkedIn's terms forbid automated
applying and it can restrict accounts that do it, so keep daily limits low.

LinkedIn changes its HTML often. All selectors are at the top of this file so they're
easy to update when something stops working.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Iterator
from urllib.parse import urlencode

from ..answers import Answerer
from ..browser import (
    body_contains,
    captcha_present,
    click_first,
    fill_form,
    page_text,
    scroll_element,
    wait_for_human,
)
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

log = logging.getLogger(__name__)

SEARCH_URL = "https://www.linkedin.com/jobs/search/?"
VIEW_URL = "https://www.linkedin.com/jobs/view/{job_id}/"

SEL = {
    "card": "[data-occludable-job-id], [data-job-id], li:has(a[href*='/jobs/view/'])",
    "card_title": "a.job-card-list__title--link, a.job-card-container__link, a[href*='/jobs/view/']",
    "card_company": ".artdeco-entity-lockup__subtitle, .job-card-container__primary-description",
    "card_location": ".artdeco-entity-lockup__caption, .job-card-container__metadata-item",
    "list_scroller": ".jobs-search-results-list, .scaffold-layout__list > div, .scaffold-layout__list",
    "description": "#job-details, .jobs-description__content, .jobs-box__html-content, .jobs-description-content__text",
    "easy_apply": [
        "button.jobs-apply-button:has-text('Easy Apply')",
        "button:has-text('Easy Apply')",
        "a:has-text('Easy Apply')",
    ],
    "modal": "div.jobs-easy-apply-modal, div[data-test-modal][role='dialog'], div[role='dialog']",
    "submit": ["button[data-easy-apply-submit-button]", "[role='button'][aria-label*='Submit' i]", "button[aria-label*='Submit application' i]", "button:has-text('Submit application')", "button:has-text('Submit')"],
    "review": ["button[data-easy-apply-review-button]", "[role='button'][aria-label*='Review' i]", "button[aria-label*='Review your application' i]", "button:has-text('Review application')", "button:has-text('Review')"],
    "next": ["button[data-easy-apply-next-button]", "[role='button'][aria-label*='Next' i]", "[role='button'][aria-label*='Continue' i]", "button[aria-label*='next step' i]", "button:has-text('Next')", "[role='button']:has-text('Next')", "button:has-text('Continue')", "[role='button']:has-text('Continue')"],
    "follow": "label[for='follow-company-checkbox'], input#follow-company-checkbox",
    "errors": ".artdeco-inline-feedback--error, [data-test-form-element-error-messages]",
    "dismiss": ["button[aria-label='Dismiss']", "button[aria-label='Close']"],
    "discard": ["button[data-control-name='discard_application_confirm_btn']", "button:has-text('Discard')"],
}
SENT_TEXT = ["application was sent", "application sent", "your application was sent"]


class LinkedIn(Platform):
    name = "linkedin"
    # Earlier login attempts left the previous automation profiles in use.
    # Keep this session separate from those profiles and the user's normal Chrome.
    profile = "linkedin_jobagent_v2"
    login_url = "https://www.linkedin.com/login"

    def is_logged_in(self, page: "Page") -> bool:
        for attempt in range(2):
            try:
                page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=45000)
                break
            except Exception:
                if attempt:
                    raise
                page.wait_for_timeout(1500)
        page.wait_for_timeout(2000)
        return "/feed" in page.url and "login" not in page.url

    def _search_urls(self) -> Iterator[tuple[str, str]]:
        prefs = self.settings.preferences
        for role in prefs.get("roles", []):
            for loc in prefs.get("locations", []) or [""]:
                params = {
                    "keywords": role,
                    "f_TPR": self.config.get("posted_within", "r604800"),
                    "sortBy": "DD",
                }
                if self.config.get("easy_apply_only", True):
                    params["f_AL"] = "true"
                if loc.lower() == "remote":
                    params["f_WT"] = "2"
                    params["location"] = self.config.get("remote_country", "India")
                elif loc:
                    params["location"] = loc
                yield f"{role} @ {loc}", SEARCH_URL + urlencode(params)

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        assert page is not None
        if not self.is_logged_in(page):
            raise RuntimeError("Not logged in to LinkedIn. Run: python -m jobagent login linkedin")
        # Content-post search is a separate LinkedIn surface that is often
        # unavailable even when Jobs search works, so keep it opt-in.
        sources = [("job listings", self._discover_listings)]
        if self.config.get("include_hiring_posts", False):
            sources.append(("hiring posts", self._discover_posts))
        errors = []
        completed = 0
        for label, collect in sources:
            try:
                for posting in collect(page):
                    yield posting
                completed += 1
            except Exception as exc:
                errors.append(f"{label}: {exc}")
                log.error("LinkedIn %s failed: %s", label, exc)
        if errors and not completed:
            raise RuntimeError("; ".join(errors))
        if errors:
            log.warning("LinkedIn continuing without: %s", "; ".join(errors))

    def _discover_posts(self, page: "Page") -> Iterator[JobPosting]:
        from .linkedin_posts import parse_hiring_post

        seen: set[str] = set()
        roles = self.settings.preferences.get("roles", [])
        locations = self.settings.preferences.get("locations", [])
        for role in roles:
            query = urlencode({"keywords": f'"{role}" ("we are hiring" OR "hiring freshers" OR "we’re hiring")', "sortBy": "date_posted"})
            response = page.goto("https://www.linkedin.com/search/results/content/?" + query, wait_until="domcontentloaded")
            if response and response.status >= 400:
                raise RuntimeError(f"Content search returned HTTP {response.status}")
            if any(part in page.url.lower() for part in ("/login", "/checkpoint", "/authwall")) or captcha_present(page):
                raise RuntimeError("LinkedIn requires sign-in or a security check before searching posts.")
            selector = "[data-urn*='urn:li:activity:'], [data-id*='urn:li:activity:']"
            try:
                page.locator(selector).first.wait_for(state="attached", timeout=15000)
            except Exception:
                if body_contains(page, ["no results found", "no results for"]):
                    continue
                raise RuntimeError("Hiring post search did not expose readable posts; layout or access needs checking.")
            for _ in range(3):
                cards = page.locator(selector)
                for i in range(cards.count()):
                    card = cards.nth(i)
                    urn = card.get_attribute("data-urn") or card.get_attribute("data-id") or ""
                    content = card.locator(".update-components-text, .feed-shared-update-v2__description").first
                    if not content.count():
                        continue
                    posting = parse_hiring_post(urn, content.inner_text(), roles, locations)
                    if posting and posting.external_id not in seen:
                        seen.add(posting.external_id)
                        yield posting
                page.mouse.wheel(0, 900)
                page.wait_for_timeout(1200)

    def _discover_listings(self, page: "Page") -> Iterator[JobPosting]:
        seen: set[str] = set()
        for label, url in self._search_urls():
            for page_no in range(int(self.config.get("max_pages", 2))):
                page.goto(f"{url}&start={25 * page_no}", wait_until="domcontentloaded")
                page.wait_for_timeout(3000)
                if any(part in page.url.lower() for part in ("/login", "/checkpoint", "/authwall", "/passwordreset")):
                    raise RuntimeError("Not logged in to LinkedIn or a security check is required. Reconnect LinkedIn.")
                if captcha_present(page):
                    if not wait_for_human(page, "LinkedIn security check", lambda: not captcha_present(page), self.headless):
                        raise RuntimeError("LinkedIn security check was not completed. Try again after completing it in the browser.")
                try:
                    page.locator("a[href*='/jobs/view/']").first.wait_for(state="attached", timeout=15000)
                except Exception:
                    if body_contains(page, ["no matching jobs found", "no results found", "no jobs found"]):
                        log.info("LinkedIn %s: explicitly reported no results", label)
                        break
                    raise RuntimeError("LinkedIn search did not expose job listings. The page may be blocked, still loading, or its layout has changed.")
                scroll_element(page, SEL["list_scroller"], steps=10)
                cards = page.locator(SEL["card"])
                count = cards.count()
                if count == 0:
                    # Some layouts expose listing links without the old card wrappers.
                    cards = page.locator("a[href*='/jobs/view/']")
                    count = cards.count()
                log.info("LinkedIn %s page %d: %d cards", label, page_no + 1, count)
                parsed = 0
                for i in range(count):
                    job = self._parse_card(cards.nth(i))
                    if job:
                        parsed += 1
                        if job.external_id not in seen:
                            seen.add(job.external_id)
                            yield job
                if not parsed:
                    raise RuntimeError("LinkedIn displayed job links, but no valid listings could be extracted. The listing layout needs updating.")
                page.wait_for_timeout(1500)

    def _parse_card(self, card: "Locator") -> JobPosting | None:
        try:
            job_id = card.get_attribute("data-occludable-job-id") or card.get_attribute("data-job-id")
            link = card if card.get_attribute("href") else card.locator(SEL["card_title"]).first
            title = (link.get_attribute("aria-label") or link.inner_text(timeout=1000)).strip()
            title = title.split("\n")[0].replace(" with verification", "").strip()
            if not job_id:
                href = link.get_attribute("href") or ""
                m = re.search(r"/jobs/view/(?:[^/?]*-)?(\d+)(?:[/?#]|$)", href)
                job_id = m.group(1) if m else None
            if not job_id or not title:
                return None
            company = _first_text(card, SEL["card_company"])
            location = _first_text(card, SEL["card_location"])
            return JobPosting(
                platform=self.name,
                external_id=job_id,
                url=VIEW_URL.format(job_id=job_id),
                title=title,
                company=company,
                location=location,
            )
        except Exception as exc:
            log.debug("card parse failed: %s", exc)
            return None

    def fetch_description(self, page: "Page", job: dict) -> str | None:
        page.goto(job["url"], wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        click_first(page, ["button[aria-label*='see more' i]", "button:has-text('See more')"], timeout=1000)
        try:
            return page.locator(SEL["description"]).first.inner_text(timeout=5000)
        except Exception:
            return None

    def apply(self, page: "Page", job: dict, answerer: Answerer, dry_run: bool) -> ApplyResult:
        if job.get("source_kind") == "hiring_post":
            return ApplyResult("needs_attention", "Review the original hiring post and contact the recruiter manually.")
        if job["url"] not in page.url:
            page.goto(job["url"], wait_until="domcontentloaded")
            page.wait_for_timeout(2500)

        if body_contains(page, ["no longer accepting applications"]):
            return ApplyResult("failed", "No longer accepting applications")
        top = page_text(page, 3000).lower()
        if re.search(r"applied \d+ (minute|hour|day|week|month)s? ago", top):
            return ApplyResult("applied", "Already applied earlier")
        if not click_first(page, SEL["easy_apply"], timeout=4000):
            return ApplyResult("needs_attention", "No Easy Apply button (external application)")

        page.wait_for_timeout(1500)
        # LinkedIn's current Easy Apply experiment renders its form in the
        # document and leaves role=dialog wrappers empty. In that layout the
        # visible Next control is page-level, so it must be the form scope.
        page_level_form = (
            body_contains(page, ["apply to"]) and
            (page.get_by_text("Next", exact=True).count() or page.get_by_text("Continue", exact=True).count())
        )
        modal = page if page_level_form else _easy_apply_modal(page)
        if modal is None:
            return ApplyResult("needs_attention", "Easy Apply dialog did not open")

        last_text = ""
        for step in range(15):
            unanswered = fill_form(page, modal, answerer, self.settings.resume_path)
            if not unanswered:
                self._upload_resume(page)
            if unanswered:
                self._discard(page)
                return ApplyResult("needs_attention", "Unanswered: " + "; ".join(unanswered[:8]))

            submit_visible = any(
                modal.locator(selector).count() and modal.locator(selector).first.is_visible()
                for selector in SEL["submit"]
            )
            if submit_visible:
                if dry_run:
                    self._discard(page)
                    return ApplyResult("dry_run", f"Reached submit after {step + 1} steps")
                # Don't auto-follow every company you apply to.
                try:
                    box = page.locator("input#follow-company-checkbox")
                    if box.count() and box.is_checked():
                        page.locator("label[for='follow-company-checkbox']").click()
                except Exception:
                    pass
                click_first(modal, SEL["submit"])
                page.wait_for_timeout(3500)
                if body_contains(page, SENT_TEXT) or not page.locator(SEL["modal"]).count():
                    click_first(page, SEL["dismiss"], timeout=1500)
                    return ApplyResult("applied")
                return ApplyResult("needs_attention", "Submitted but no confirmation seen")

            if not (click_first(modal, SEL["review"], 1000) or click_first(modal, SEL["next"], 1000)):
                self._discard(page)
                return ApplyResult("needs_attention", "No Next/Review/Submit button in dialog")
            page.wait_for_timeout(1500)

            errors = [e.strip() for e in modal.locator(SEL["errors"]).all_inner_texts() if e.strip()]
            text = _application_state(page)
            if errors or text == last_text:
                self._discard(page)
                return ApplyResult("needs_attention", "Form error: " + "; ".join(errors[:5] or ["stuck on same step"]))
            last_text = text

        self._discard(page)
        return ApplyResult("needs_attention", "Too many steps")

    def _upload_resume(self, page: "Page") -> None:
        """Attach the configured resume in LinkedIn's upload-button layout."""
        resume = self.settings.resume_path
        if not resume or not resume.exists() or not body_contains(page, ["select or upload a resume"]):
            return
        upload = page.get_by_text("Upload resume", exact=True)
        if not upload.count():
            return
        try:
            with page.expect_file_chooser(timeout=3000) as chooser_info:
                upload.first.click()
            chooser_info.value.set_files(str(resume))
            page.wait_for_timeout(3000)
        except Exception as exc:
            log.debug("LinkedIn resume upload skipped: %s", exc)

    def _discard(self, page: "Page") -> None:
        if click_first(page, SEL["dismiss"], timeout=1500):
            page.wait_for_timeout(800)
            click_first(page, SEL["discard"], timeout=2000)


def _first_text(scope: "Locator", selector: str) -> str:
    try:
        loc = scope.locator(selector).first
        if loc.count():
            return loc.inner_text(timeout=1000).split("\n")[0].strip()
    except Exception:
        pass
    return ""


def _easy_apply_modal(page: "Page") -> "Locator | None":
    """Return the visible dialog that contains application controls.

    LinkedIn can show unrelated messaging and recommendation dialogs alongside
    Easy Apply, so selecting the first role=dialog is not reliable.
    """
    dialogs = page.locator(SEL["modal"])
    deadline = 8000
    for _ in range(4):
        for i in range(dialogs.count()):
            dialog = dialogs.nth(i)
            try:
                if not dialog.is_visible(timeout=500):
                    continue
                controls = dialog.locator(
                    "input, textarea, select, [contenteditable='true'], "
                    "button[data-easy-apply-next-button], button[data-easy-apply-review-button], "
                    "button[data-easy-apply-submit-button]"
                )
                for j in range(controls.count()):
                    if controls.nth(j).is_visible(timeout=300):
                        return dialog
            except Exception:
                continue
        page.wait_for_timeout(deadline // 4)
    return None


def _application_state(page: "Page") -> str:
    """Return the changing Easy Apply section, not the surrounding job page.

    The current LinkedIn layout renders the form in the page document. The
    job description stays unchanged across steps, so comparing the whole page
    falsely reports that the form is stuck even after it moves to page 2/4.
    """
    try:
        text = page.locator("body").inner_text(timeout=2000)
    except Exception:
        return ""
    match = re.search(r"Apply to .{0,300}?\n\s*\d+\s*/\s*\d+\s*pages", text, re.I | re.S)
    if match:
        return match.group(0)
    return text[:800]
