"""Read public job listings from company career pages without a known ATS API.

The scanner uses structured JobPosting JSON-LD when available. Otherwise it
follows a small number of visible job-detail links and extracts conservative
title/location/description fields. Applying is always manual for these sources.
"""

from __future__ import annotations

import html
import json
import logging
import re
import sqlite3
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Any, Iterator
from urllib.parse import parse_qsl, urldefrag, urlencode, urljoin, urlparse, urlunparse

from ..answers import Answerer
from ..models import ApplyResult, JobPosting
from .base import Platform

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)
DETAIL_LINK_RE = re.compile(
    r"(?:/jobdetails?\.aspx|/jobdetail/|/(?:job|jobs)/[^?#]*(?:\d{4,}|job|position|engineer|developer)|"
    r"/company/careers/[^?#]*-\d{6,}(?:/|$)|"
    r"/company-job/description/reqid/[A-Z0-9]+|"
    r"/applications/jobs/results/[^?#]+|/sites/[^/]+/job/[^/?]+|/jobsearch/jobs/[^/?]+|"
    r"/(?:candidate/next/[^?#]+/jobs|jobs/results)/[^?#]+|"
    r"[?&](?:jobcode|jobid|job-id|requisitionid|reqid)=)",
    re.I,
)
LISTING_LINK_RE = re.compile(r"(?:open[-_/]positions|jobslist|job[-_/ ]?search|jobsearch|explore[-_/]jobs|currentopportunit|vacancies)", re.I)
TAG_RE = re.compile(r"<[^>]+>")


def _plain(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return html.unescape(re.sub(r"\s+", " ", TAG_RE.sub(" ", value))).strip()


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.jsonld: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.headings: list[str] = []
        self.meta: dict[str, str] = {}
        self._script: list[str] | None = None
        self._anchor: tuple[str, list[str]] | None = None
        self._heading: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "script" and "ld+json" in (a.get("type") or "").lower():
            self._script = []
        elif tag == "a" and a.get("href"):
            self._anchor = (str(a["href"]), [])
        elif tag in ("h1", "h2"):
            self._heading = []
        elif tag == "meta":
            key = (a.get("name") or a.get("property") or "").lower()
            value = a.get("content") or ""
            if key and value:
                self.meta[key] = value

    def handle_data(self, data: str) -> None:
        if self._script is not None:
            self._script.append(data)
        if self._anchor is not None:
            self._anchor[1].append(data)
        if self._heading is not None:
            self._heading.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._script is not None:
            self.jsonld.append("".join(self._script))
            self._script = None
        elif tag == "a" and self._anchor is not None:
            href, text = self._anchor
            self.links.append((href, _plain(" ".join(text))))
            self._anchor = None
        elif tag in ("h1", "h2") and self._heading is not None:
            heading = _plain(" ".join(self._heading))
            if heading:
                self.headings.append(heading)
            self._heading = None


def _posting_nodes(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, list):
        for item in value:
            yield from _posting_nodes(item)
    elif isinstance(value, dict):
        types = value.get("@type", [])
        types = [types] if isinstance(types, str) else types
        if any(str(t).lower() == "jobposting" for t in types):
            yield value
        for item in value.values():
            if isinstance(item, (dict, list)):
                yield from _posting_nodes(item)


def _structured(parser: _PageParser) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for raw in parser.jsonld:
        try:
            out.extend(_posting_nodes(json.loads(raw)))
        except (json.JSONDecodeError, TypeError):
            continue
    return out


def _location(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(x for x in (_location(v) for v in value) if x)
    if isinstance(value, dict):
        if "address" in value:
            return _location(value["address"])
        parts = [value.get(k) for k in ("addressLocality", "addressRegion", "addressCountry", "name")]
        return ", ".join(_plain(str(p)) for p in parts if p)
    return _plain(str(value)) if value else ""


def _techmahindra_postings(body: str, source_url: str, company: str) -> list[JobPosting]:
    """Tech Mahindra's public portal renders job summaries as repeating text cards."""
    out: list[JobPosting] = []
    # The portal's text contains dropdown controls before its job cards. Some
    # responses include full card fields; others expose only `IT title | CITY |`.
    cards = re.finditer(
        r"\b(?:IT|BPS)\s+(.+?)(?:\s+Skill\s+Set\s*:|\s*\|\s*([A-Z][A-Z ,/-]{2,})\s*\|)",
        body,
        re.I | re.S,
    )
    for match in cards:
        title = _plain(match.group(1)).strip(" :-|")
        location = _plain(match.group(2) or "")
        if not title or len(title) > 180 or title.casefold() in {"it", "bps", "jobs"}:
            continue
        start = match.end()
        next_card = re.search(r"\b(?:IT|BPS)\s+", body[start:], re.I)
        end = start + next_card.start() if next_card else len(body)
        block = body[max(0, match.start() - 3):end]
        exp_match = re.search(r"Experience\s*:\s*([^\n|\[]+)", block, re.I)
        if not location:
            location_match = re.search(r"Location\s*:\s*([^\n|\[]+)", block, re.I)
            location = _plain(location_match.group(1)) if location_match else ""
        experience = _plain(exp_match.group(1)) if exp_match else ""
        description = _plain(block[:1600])
        if experience and "Experience:" not in description:
            description = f"{description} | Experience: {experience}"
        out.append(JobPosting(
            platform="career_sites",
            external_id=f"techmahindra:{title.casefold()}:{location.casefold()}",
            url=source_url,
            apply_url=source_url,
            title=title,
            company=company,
            location=location,
            description=description,
        ))
    return out


def _jobpostings(markup: str, base_url: str, company: str, fallback_title: str = "") -> list[JobPosting]:
    parser = _PageParser()
    parser.feed(markup)
    jobs: list[JobPosting] = []
    for node in _structured(parser):
        title = _plain(node.get("title") or fallback_title)
        if not title:
            continue
        identifier = node.get("identifier")
        if isinstance(identifier, dict):
            identifier = identifier.get("value") or identifier.get("name")
        url = urljoin(base_url, str(node.get("url") or node.get("sameAs") or base_url))
        description = _plain(node.get("description") or "")
        if not description:
            description = _plain(parser.meta.get("description", ""))
        jobs.append(JobPosting(
            platform="career_sites",
            external_id=f"{company}:{identifier or url}",
            url=url,
            apply_url=url,
            title=title,
            company=company,
            location=_location(node.get("jobLocation") or node.get("applicantLocationRequirements")),
            description=description,
            posted_at=node.get("datePosted"),
        ))
    return jobs


def _candidate_links(parser: _PageParser, source_url: str, company: str) -> list[tuple[str, str]]:
    root = urlparse(source_url)
    out: list[tuple[str, str]] = []
    seen: set[str] = {urldefrag(source_url)[0]}
    for href, label in parser.links:
        candidate = urldefrag(urljoin(source_url, href))[0]
        parsed = urlparse(candidate)
        if parsed.scheme not in ("http", "https") or parsed.netloc != root.netloc:
            continue
        if candidate in seen or not DETAIL_LINK_RE.search(href):
            continue
        if len(label) > 360:
            continue
        seen.add(candidate)
        out.append((candidate, label))
    return out


def _listing_links(parser: _PageParser, source_url: str) -> list[str]:
    root = urlparse(source_url)
    out: list[str] = []
    seen = {urldefrag(source_url)[0]}
    for href, label in parser.links:
        candidate = urldefrag(urljoin(source_url, href))[0]
        parsed = urlparse(candidate)
        if parsed.scheme not in ("http", "https") or parsed.netloc != root.netloc:
            continue
        if candidate in seen or not LISTING_LINK_RE.search(href + " " + label):
            continue
        seen.add(candidate)
        out.append(candidate)
    return out


class CareerSites(Platform):
    name = "career_sites"
    profile = "career_sites"
    discovery_uses_browser = True
    manual_apply = True

    def discover(self, page: "Page | None") -> Iterator[JobPosting]:
        if page is None:
            return
        default_max_per_site = max(1, int(self.config.get("max_jobs_per_site", 8)))
        timeout = max(5000, int(self.config.get("navigation_timeout_ms", 25000)))
        for site in self.config.get("sites", []):
            if not isinstance(site, dict) or not site.get("url"):
                continue
            company = str(site.get("company", "Career site"))
            source_url = str(site["url"])
            max_per_site = max(1, min(60, int(site.get("max_jobs", default_max_per_site))))
            keyword_param = str(site.get("keyword_param", "")).strip()
            if keyword_param:
                preferences = self.settings.preferences
                search_terms = preferences.get("must_have_keywords") or preferences.get("roles") or []
                query_parts = [str(term).strip() for term in search_terms if str(term).strip()]
                parsed_source = urlparse(source_url)
                query = dict(parse_qsl(parsed_source.query, keep_blank_values=True))
                if query_parts:
                    query[keyword_param] = " ".join(query_parts)
                source_url = urlunparse(parsed_source._replace(query=urlencode(query)))
            seen: set[str] = set()
            try:
                page.goto(source_url, wait_until="domcontentloaded", timeout=timeout)
                page.wait_for_timeout(max(250, min(5000, int(site.get("wait_ms", 800)))))
                markup = page.content()
            except Exception as exc:
                log.warning("Career page %s failed to load: %s", company, exc)
                continue
            if "careers.techmahindra.com" in urlparse(source_url).netloc and "currentopportunity" in source_url.lower():
                try:
                    body_text = page.locator("body").inner_text(timeout=3000)
                    tech_jobs = _techmahindra_postings(body_text, page.url or source_url, company)
                    if tech_jobs:
                        for job in tech_jobs[:max_per_site]:
                            yield job
                        continue
                except Exception as exc:
                    log.debug("Tech Mahindra job-card parsing failed: %s", exc)
            parser = _PageParser()
            parser.feed(markup)
            for job in _jobpostings(markup, page.url or source_url, company):
                if job.external_id not in seen:
                    seen.add(job.external_id)
                    yield job
                    if len(seen) >= max_per_site:
                        break
            if len(seen) >= max_per_site:
                continue
            detail_links = _candidate_links(parser, page.url or source_url, company)
            databricks_cards: dict[str, tuple[str, str]] = {}
            if "databricks.com" in urlparse(page.url or source_url).netloc:
                try:
                    card_rows = page.locator("#jobWrap a[href]").evaluate_all(
                        """anchors => anchors.map(a => {
                          const path = new URL(a.href).pathname;
                          const match = path.match(/\\/company\\/careers\\/.+-\\d{6,}$/);
                          if (!match) return null;
                          const spans = Array.from(a.querySelectorAll('span'))
                            .map(s => (s.innerText || '').trim()).filter(Boolean);
                          return {href: a.href, title: spans[0] || '', location: spans[1] || ''};
                        }).filter(Boolean)"""
                    )
                    databricks_cards = {
                        urldefrag(str(item["href"]))[0]: (str(item["title"]), str(item["location"]))
                        for item in card_rows if item.get("href") and item.get("title")
                    }
                except Exception as exc:
                    log.debug("Databricks job-card extraction failed: %s", exc)
            # Some corporate career homepages link to a separate job-results page.
            # Follow at most two same-site listing links, then inspect detail links.
            for listing_url in _listing_links(parser, page.url or source_url)[:2]:
                if detail_links or len(seen) >= max_per_site:
                    break
                try:
                    page.goto(listing_url, wait_until="domcontentloaded", timeout=timeout)
                    page.wait_for_timeout(500)
                    listing_markup = page.content()
                    listing_parser = _PageParser()
                    listing_parser.feed(listing_markup)
                    for job in _jobpostings(listing_markup, page.url or listing_url, company):
                        if job.external_id not in seen:
                            seen.add(job.external_id)
                            yield job
                    detail_links = _candidate_links(listing_parser, page.url or listing_url, company)
                except Exception as exc:
                    log.debug("Career page listing %s failed: %s", listing_url, exc)
            for detail_url, link_label in detail_links[:max_per_site]:
                if len(seen) >= max_per_site:
                    break
                try:
                    page.goto(detail_url, wait_until="domcontentloaded", timeout=timeout)
                    page.wait_for_timeout(250)
                    detail_markup = page.content()
                    structured = _jobpostings(detail_markup, page.url or detail_url, company)
                    if structured:
                        for job in structured:
                            if job.external_id not in seen:
                                seen.add(job.external_id)
                                yield job
                        continue
                    detail_parser = _PageParser()
                    detail_parser.feed(detail_markup)
                    title = next(iter(detail_parser.headings), "")
                    title = re.sub(r"\s*\|?\s*Show more options\s*$", "", title, flags=re.I).strip(" |-")
                    card_title, card_location = databricks_cards.get(detail_url, ("", ""))
                    if card_title:
                        title = card_title
                    body = page.locator("body").inner_text(timeout=3000)
                    # Avoid turning category/search pages into false job records.
                    if not title or len(title) > 180 or not DETAIL_LINK_RE.search(detail_url):
                        continue
                    label_parts = [
                        _plain(part.replace("Show more options", ""))
                        for part in re.split(r"\s*\|\s*", link_label)
                        if _plain(part.replace("Show more options", ""))
                    ]
                    if label_parts:
                        first = re.sub(r"^Job Title\s*:\s*", "", label_parts[0], flags=re.I).strip()
                        second = label_parts[1] if len(label_parts) > 1 else ""
                        if first and first.casefold() not in {company.casefold(), "jobs", "job details"}:
                            title = (first + (f" - {second}" if second else "")).strip(" -")
                    if any(token in title.casefold() for token in ("privacy preference", "cookie policy", "show more options", "search jobs", "current job openings", "click here", "view the jobs")):
                        continue
                    match = re.search(r"(?:^|\n)\s*(?:Location|Job Location)\s*:\s*([^\n|]{2,100})", body, re.I)
                    loc = _plain(match.group(1)) if match else ""
                    if any(token in loc.casefold() for token in ("show more", "search jobs", "click here")):
                        loc = ""
                    if card_location:
                        loc = card_location
                    if title.casefold() in {company.casefold(), "careers", "search jobs", "job search"}:
                        continue
                    key = detail_url
                    if key in seen:
                        continue
                    seen.add(key)
                    description = _plain(detail_parser.meta.get("description", "")) or _plain(body[:2500])
                    yield JobPosting(
                        platform=self.name,
                        external_id=f"{company}:{key}",
                        url=key,
                        apply_url=key,
                        title=title,
                        company=company,
                        location=loc,
                        description=description,
                        posted_at=None,
                    )
                except Exception as exc:
                    log.debug("Career page detail %s failed: %s", detail_url, exc)
            if not seen:
                log.info("Career page %s loaded but no public job records were found", company)

    def apply(self, page: "Page", job: sqlite3.Row, answerer: Answerer, dry_run: bool) -> ApplyResult:
        return ApplyResult("needs_attention", "Review and submit on the employer's official career page.")
