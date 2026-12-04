"""Naukri.com.

Log in once with `python -m jobagent login naukri`. Naukri's "Apply" either applies
instantly, opens a chatbot with screening questions, or sends you to the company site.
The chatbot questions are answered with the same rules as other forms.
Selectors are at the top of the file for easy updates.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Iterator
from urllib.parse import urljoin, urlparse

from ..answers import Answerer, Question
from ..browser import body_contains, captcha_present, click_first, page_text, wait_for_human
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

log = logging.getLogger(__name__)

SEL = {
    "card": ".srp-jobtuple-wrapper, article.jobTuple, div.cust-job-tuple",
    "card_title": "a.title, a[href*='/job-listings-']",
    "card_company": "a.comp-name, .comp-name",
    "card_location": ".locWdth, .loc-wrap, .location",
    "card_exp": ".expwdth, .exp-wrap, .experience",
    "description": ".styles_JDC__dang-inner-html__h0K4t, section[class*='job-desc'], .job-desc, .dang-inner-html",
    "apply": ["button#apply-button", "button:has-text('Apply'):not(:has-text('company site'))"],
    "company_site": "button:has-text('Apply on company site'), #company-site-button",
    "chatbot": ".chatbot_DrawerContentWrapper, [class*='chatbot_Drawer'], [class*='chatbot']",
    "bot_msg": ".botMsg, [class*='botItem'], li.botItem",
    "text_input": "div.textArea[contenteditable='true'], [contenteditable='true'], input[type='text']",
    "radio": ".ssrc__radio-btn-container, [class*='radio-btn-container'], label:has(input[type='radio'])",
    "chips": ".chatbot_Chip, [class*='chip']",
    "send": [".sendMsg", "div.send", "button:has-text('Save')", "button:has-text('Send')", "button[type='submit']", "[class*='sendMsg']"],
}
SUCCESS_TEXT = ["successfully applied", "you have applied", "applied successfully", "application sent"]
# Optional chatbot questions offer a "Skip" chip; using it is safer than guessing an answer.
SKIP_RE = re.compile(r"^\s*skip\b", re.I)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class Naukri(Platform):
    name = "naukri"
    # The previous persistent Chrome profile remains locked, so use a clean
    # profile for the connection flow rather than disturbing that session.
    profile = "naukri_jobagent_v4"
    login_url = "https://www.naukri.com/nlogin/login"

    def is_logged_in(self, page: "Page") -> bool:
        response = page.goto("https://www.naukri.com/mnjuser/homepage", wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        if response and response.status >= 400:
            raise RuntimeError(f"Naukri returned HTTP {response.status} while checking sign-in.")
        if captcha_present(page):
            raise RuntimeError("Naukri requires a security check in the browser before sign-in can be verified.")
        current = urlparse(page.url)
        return (
            current.hostname in ("naukri.com", "www.naukri.com")
            and current.path.startswith("/mnjuser/")
            and page.locator("a[href*='/mnjuser/profile'], a[href*='logout'], button:has-text('Logout')").count() > 0
        )

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        assert page is not None
        if not self.is_logged_in(page):
            raise RuntimeError("Not logged in to Naukri. Run: python -m jobagent login naukri")
        prefs = self.settings.preferences
        # For a fresher target, Naukri's experience facet should search the
        # zero-year candidate band; the matcher enforces the 0-1 year ceiling.
        max_requested = prefs.get("max_required_experience_years")
        exp = max(0, int(max_requested) - 1) if max_requested is not None else prefs.get("experience_years")
        age = self.config.get("job_age_days", 7)
        seen: set[str] = set()
        for role in prefs.get("roles", []):
            for loc in prefs.get("locations", []) or [""]:
                base = f"https://www.naukri.com/{_slug(role)}-jobs"
                query = [f"jobAge={age}"]
                if exp is not None:
                    query.append(f"experience={exp}")
                if loc.lower() == "remote":
                    query.append("wfhType=2")
                elif loc:
                    base += f"-in-{_slug(loc)}"
                for page_no in range(1, int(self.config.get("max_pages", 2)) + 1):
                    url = (base if page_no == 1 else f"{base}-{page_no}") + "?" + "&".join(query)
                    response = page.goto(url, wait_until="domcontentloaded")
                    if response and response.status >= 400:
                        raise RuntimeError(f"Naukri search returned HTTP {response.status}.")
                    page.wait_for_timeout(3000)
                    if "/nlogin" in page.url or "/login" in page.url:
                        raise RuntimeError("Not logged in to Naukri. Reconnect Naukri before searching.")
                    if captcha_present(page):
                        if not wait_for_human(page, "Naukri security check", lambda: not captcha_present(page), self.headless):
                            raise RuntimeError("Naukri security check was not completed.")
                    try:
                        page.locator(SEL["card"]).first.wait_for(state="attached", timeout=15000)
                    except Exception:
                        if body_contains(page, ["no jobs found", "no results found", "no matching jobs"]):
                            log.info("Naukri %s @ %s: explicitly reported no results", role, loc)
                            break
                        raise RuntimeError("Naukri search did not expose job cards. The page may be blocked or its layout has changed.")
                    cards = page.locator(SEL["card"])
                    count = cards.count()
                    log.info("Naukri %s @ %s page %d: %d jobs", role, loc, page_no, count)
                    parsed = 0
                    for i in range(count):
                        job = self._parse_card(cards.nth(i))
                        if job:
                            parsed += 1
                            if job.external_id not in seen:
                                seen.add(job.external_id)
                                yield job
                    if not parsed:
                        raise RuntimeError("Naukri showed job cards, but no valid listings could be extracted.")

    def _parse_card(self, card: "Locator") -> JobPosting | None:
        try:
            link = card.locator(SEL["card_title"]).first
            href = link.get_attribute("href") or ""
            if not href:
                return None
            href = urljoin("https://www.naukri.com", href)
            title = (link.get_attribute("title") or link.inner_text(timeout=1000)).strip()
            job_id = card.get_attribute("data-job-id")
            if not job_id:
                m = re.search(r"-(\d{9,})(?:[/?#]|$)", href)
                job_id = m.group(1) if m else href
            if not href or not title:
                return None

            def txt(sel: str) -> str:
                loc = card.locator(sel).first
                return loc.inner_text(timeout=800).strip() if loc.count() else ""

            exp = txt(SEL["card_exp"])
            return JobPosting(
                platform=self.name,
                external_id=job_id,
                url=href.split("?")[0],
                title=title,
                company=txt(SEL["card_company"]),
                location=txt(SEL["card_location"]),
                # Card experience ("2-5 Yrs") helps the matcher before the full description is fetched.
                description=f"Experience: {exp}" if exp else "",
            )
        except Exception as exc:
            log.debug("card parse failed: %s", exc)
            return None

    def fetch_description(self, page: "Page", job: dict) -> str | None:
        page.goto(job["url"], wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        try:
            return page.locator(SEL["description"]).first.inner_text(timeout=5000)
        except Exception:
            return None

    def apply(self, page: "Page", job: dict, answerer: Answerer, dry_run: bool) -> ApplyResult:
        if job["url"] not in page.url:
            page.goto(job["url"], wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
        if page.locator("button:has-text('Applied')").count() or body_contains(page, ["already applied"]):
            return ApplyResult("applied", "Already applied earlier")
        if page.locator(SEL["company_site"]).count():
            return ApplyResult("needs_attention", "Apply on company site (external)")
        if dry_run:
            return ApplyResult("dry_run", "Apply button found, not clicked")
        if not click_first(page, SEL["apply"], timeout=4000):
            return ApplyResult("needs_attention", "Apply button not found")
        page.wait_for_timeout(3000)

        if body_contains(page, SUCCESS_TEXT):
            return ApplyResult("applied")
        if page.locator(SEL["chatbot"]).count():
            return self._chatbot(page, answerer)
        if captcha_present(page):
            if wait_for_human(page, "Naukri security check", lambda: body_contains(page, SUCCESS_TEXT), self.headless):
                return ApplyResult("applied")
            return ApplyResult("needs_attention", "CAPTCHA required")
        return ApplyResult("needs_attention", "No confirmation after clicking Apply")

    def _skip(self, bot: "Locator") -> bool:
        """Click the "Skip" chip if this question is optional. Returns True if clicked."""
        chips = bot.locator(SEL["chips"])
        for i in range(chips.count()):
            chip = chips.nth(i)
            if SKIP_RE.match(chip.inner_text(timeout=1000) or ""):
                chip.click()
                log.info("  skipped optional chatbot question")
                return True
        return False

    def _chatbot(self, page: "Page", answerer: Answerer) -> ApplyResult:
        bot = page.locator(SEL["chatbot"]).first
        last_question = ""
        repeated_question = 0
        for _ in range(20):
            page.wait_for_timeout(2200)
            if body_contains(page, SUCCESS_TEXT):
                return ApplyResult("applied", "Answered screening questions")
            msgs = [m.strip() for m in bot.locator(SEL["bot_msg"]).all_inner_texts() if m.strip()]
            if not msgs:
                return ApplyResult("needs_attention", "Chatbot opened but no question found")
            question = msgs[-1]
            if question == last_question:
                repeated_question += 1
                if repeated_question >= 3:
                    return ApplyResult("needs_attention", f"Stuck on question: {question[:120]}")
                page.wait_for_timeout(1800)
                continue
            last_question = question
            repeated_question = 0

            radios = bot.locator(SEL["radio"])
            chips = bot.locator(SEL["chips"])
            clicked_choice = False
            if radios.count():
                options = [t.strip() for t in radios.all_inner_texts()]
                ans = answerer.answer(Question(question, "radio", options, True))
                if ans is None:
                    if self._skip(bot):
                        continue
                    return ApplyResult("needs_attention", f"Unanswered: {question[:120]}")
                radios.nth(options.index(ans)).click()
                clicked_choice = True
            elif chips.count():
                options = [t.strip() for t in chips.all_inner_texts()]
                answerable = [o for o in options if not SKIP_RE.match(o)]
                ans = answerer.answer(Question(question, "select", answerable, True))
                if ans is None:
                    if self._skip(bot):
                        continue
                    return ApplyResult("needs_attention", f"Unanswered: {question[:120]}")
                chips.nth(options.index(ans)).click()
                clicked_choice = True
            else:
                ans = answerer.answer(Question(question, "text", None, True))
                if ans is None:
                    if self._skip(bot):
                        continue
                    return ApplyResult("needs_attention", f"Unanswered: {question[:120]}")
                # Naukri uses several button/chip implementations. Click an exact
                # visible answer before treating the prompt as a free-text question.
                choice = bot.get_by_text(ans, exact=True).last
                try:
                    if choice.is_visible(timeout=1000):
                        choice.click()
                        clicked_choice = True
                except Exception:
                    pass
                if not clicked_choice:
                    box = bot.locator(SEL["text_input"]).last
                    box.click()
                    if box.evaluate("e => e.tagName") == "INPUT":
                        box.fill(ans)
                        box.press("Enter")
                    else:  # contenteditable div
                        page.keyboard.type(ans, delay=30)
                        page.keyboard.press("Enter")
            # Most choice controls submit immediately. Some current Naukri chatbot
            # variants leave the chosen answer pending until their visible Send/Save
            # control is pressed, so try it after a choice as well. If it already
            # advanced, the control is absent and this is a harmless no-op.
            if clicked_choice:
                page.wait_for_timeout(400)
                click_first(bot, SEL["send"], timeout=1000)
            else:
                page.wait_for_timeout(400)
                click_first(bot, SEL["send"], timeout=1000)
        text = page_text(page, 2000)
        return ApplyResult("needs_attention", "Chatbot did not finish. Last screen: " + text[:150])
