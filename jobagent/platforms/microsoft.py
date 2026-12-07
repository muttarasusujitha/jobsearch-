"""Microsoft Careers' public job search endpoint."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Iterator
from urllib.parse import urlencode

from ..answers import Answerer
from ..http import get_json
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)
SEARCH_URL = "https://apply.careers.microsoft.com/api/pcsx/search"
CAREERS_URL = "https://apply.careers.microsoft.com"
PAGE_SIZE = 10


class Microsoft(Platform):
    name = "microsoft"
    profile = "ats"
    discovery_uses_browser = False
    manual_apply = True

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        preferences = self.settings.preferences
        roles = [str(x).strip() for x in preferences.get("roles", []) if str(x).strip()]
        required = [str(x).strip() for x in preferences.get("must_have_keywords", []) if str(x).strip()]
        queries = list(dict.fromkeys(" ".join([role, *required]).strip() for role in roles))
        raw_locations = [str(x).strip() for x in preferences.get("locations", []) if str(x).strip()]
        locations: list[str] = []
        for location in raw_locations:
            low = location.casefold()
            value = "Bangalore" if low in {"bengaluru", "karnataka"} else location
            if value.casefold() not in {x.casefold() for x in locations}:
                locations.append(value)
        if not locations:
            locations = ["India"]
        max_pages = max(1, min(5, int(self.config.get("max_pages", 2))))
        seen: set[str] = set()
        for query in queries or required or [""]:
            for location in locations:
                for page_no in range(max_pages):
                    url = SEARCH_URL + "?" + urlencode({
                        "domain": "microsoft.com",
                        "query": query,
                        "location": location,
                        "start": page_no * PAGE_SIZE,
                    })
                    try:
                        response = get_json(url)
                    except Exception as exc:
                        log.warning("Microsoft Careers search %r @ %r failed: %s", query, location, exc)
                        break
                    data = response.get("data", {}) if isinstance(response, dict) else {}
                    positions = data.get("positions", []) if isinstance(data, dict) else []
                    if not isinstance(positions, list) or not positions:
                        break
                    for item in positions:
                        if not isinstance(item, dict):
                            continue
                        ident = str(item.get("id") or item.get("displayJobId") or "")
                        title = str(item.get("name") or "").strip()
                        if not ident or not title or ident in seen:
                            continue
                        seen.add(ident)
                        job_url = CAREERS_URL + str(item.get("positionUrl") or f"/careers/job/{ident}")
                        posted_ts = item.get("postedTs")
                        posted_at = None
                        if isinstance(posted_ts, (int, float)):
                            posted_at = datetime.fromtimestamp(posted_ts, timezone.utc).isoformat()
                        locations_text = item.get("locations") or item.get("standardizedLocations") or []
                        if isinstance(locations_text, str):
                            locations_text = [locations_text]
                        yield JobPosting(
                            platform=self.name,
                            external_id=ident,
                            url=job_url,
                            apply_url=job_url,
                            title=title,
                            company="Microsoft",
                            location="; ".join(str(x) for x in locations_text if x),
                            description=str(item.get("department") or ""),
                            posted_at=posted_at,
                        )
                    total = int(data.get("count", 0) or 0)
                    if len(positions) < PAGE_SIZE or (total and (page_no + 1) * PAGE_SIZE >= total):
                        break

    def apply(self, page: "Page", job: sqlite3.Row, answerer: Answerer, dry_run: bool) -> ApplyResult:
        return ApplyResult("needs_attention", "Review and submit on Microsoft Careers.")
