"""Public Google Careers search results, read from the rendered job cards."""

from __future__ import annotations

import logging
import sqlite3
from typing import TYPE_CHECKING, Iterator
from urllib.parse import urlencode, urljoin

from ..answers import Answerer
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)
SEARCH_URL = "https://www.google.com/about/careers/applications/jobs/results"


class GoogleCareers(Platform):
    name = "google"
    profile = "google"
    discovery_uses_browser = True
    manual_apply = True

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        if page is None:
            return
        prefs = self.settings.preferences
        queries = [str(x).strip() for x in prefs.get("must_have_keywords", []) if str(x).strip()]
        if not queries:
            queries = [str(x).strip() for x in prefs.get("roles", []) if str(x).strip()]
        queries = list(dict.fromkeys(queries)) or [""]
        raw_locations = [str(x).strip() for x in prefs.get("locations", []) if str(x).strip()]
        locations: list[str] = []
        for raw in raw_locations:
            low = raw.casefold()
            location = "Bengaluru, India" if low in {"bangalore", "bengaluru", "karnataka"} else raw
            if low == "remote":
                location = "India"
            if location.casefold() not in {x.casefold() for x in locations}:
                locations.append(location)
        if not locations:
            locations = ["India"]
        max_results = max(1, min(60, int(self.config.get("max_jobs_per_search", 30))))
        seen: set[str] = set()
        for query in queries:
            for location in locations:
                url = SEARCH_URL + "?" + urlencode({"q": query, "location": location})
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1000)
                    page.locator("h3.QJPWVe").first.wait_for(timeout=12000)
                    for _ in range(3):
                        if page.locator("h3.QJPWVe").count() >= max_results:
                            break
                        page.mouse.wheel(0, 1200)
                        page.wait_for_timeout(800)
                except Exception as exc:
                    log.warning("Google Careers search %r @ %r failed: %s", query, location, exc)
                    continue
                try:
                    cards = page.locator("h3.QJPWVe").evaluate_all(
                        """elements => elements.map(heading => {
                          let node = heading;
                          let card = null;
                          while (node && node !== document.body) {
                            const links = node.querySelectorAll('a[href*="jobs/results/"]');
                            if (links.length === 1) { card = node; break; }
                            node = node.parentElement;
                          }
                          if (!card) return null;
                          const link = card.querySelector('a[href*="jobs/results/"]');
                          const locations = Array.from(card.querySelectorAll('.r0wTof'))
                            .map(el => (el.innerText || '').trim()).filter(Boolean);
                          return {
                            title: (heading.innerText || '').trim(),
                            href: link.href,
                            text: (card.innerText || '').trim(),
                            location: locations[0] || ''
                          };
                        }).filter(Boolean)"""
                    )
                except Exception as exc:
                    log.warning("Google Careers result parsing failed: %s", exc)
                    continue
                for item in cards[:max_results]:
                    href = urljoin(page.url, str(item.get("href", "")))
                    ident = href.rstrip("/").split("/")[-1]
                    title = str(item.get("title", "")).strip()
                    if not ident or not title or ident in seen:
                        continue
                    seen.add(ident)
                    yield JobPosting(
                        platform=self.name,
                        external_id=ident,
                        url=href,
                        apply_url=href,
                        title=title,
                        company="Google",
                        location=str(item.get("location", "")).strip(),
                        description=str(item.get("text", ""))[:8000],
                        posted_at=None,
                    )

    def apply(self, page: "Page", job: sqlite3.Row, answerer: Answerer, dry_run: bool) -> ApplyResult:
        return ApplyResult("needs_attention", "Review and submit on Google Careers.")
