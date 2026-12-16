"""Adapter for SAP SuccessFactors Career Site Builder (CSB) sites, sitemap mode.

On newer CSB sites the search results are loaded through `/services/...`, which robots.txt
disallows. The sitemap is allowed and lists every job URL with a `lastmod` date, so we:

1. read `/sitemap.xml`;
2. pre-filter by the country code CSB puts in each job URL slug
   (`/job/Chennai-Solution-Architect-IND-600119/1336886855/`). URLs without a recognisable
   code are kept, and the engine decides from the job page;
3. download job pages only for new jobs, or jobs whose `lastmod` is newer than what we have,
   within the per-run detail budget;
4. read the page's labelled fields (`.joblayouttoken`) and `itemprop` markup.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import ClassVar, Iterator

from bs4 import BeautifulSoup

from companies.adapters.parsing import clean, html_to_text, parse_date
from companies.base_scraper import BaseScraper, RawJob
from core.exceptions import AccessBlockedError, FetchError, ParseError
from engine.india_locations import mentions_india

_JOB_URL_RE = re.compile(r"/job/(?P<slug>[^/]+)/(?P<id>\d+)/?$")
# Country code followed by a postal code containing a digit, at the end of the slug.
_SLUG_COUNTRY_RE = re.compile(r"-(?P<cc>[A-Z]{3})-(?P<zip>[0-9][0-9A-Za-z%]*)$")


@dataclass
class SitemapEntry:
    url: str
    job_id: str
    slug: str
    lastmod: datetime | None
    slug_country: str | None


def parse_sitemap(content: bytes) -> list[SitemapEntry]:
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ParseError(f"sitemap is not valid XML ({exc})") from exc
    entries: list[SitemapEntry] = []
    for node in root.iter():
        if not node.tag.endswith("url"):
            continue
        loc = lastmod = None
        for child in node:
            if child.tag.endswith("loc"):
                loc = (child.text or "").strip()
            elif child.tag.endswith("lastmod"):
                lastmod = (child.text or "").strip()
        match = _JOB_URL_RE.search(loc or "")
        if not match:
            continue
        country = _SLUG_COUNTRY_RE.search(match.group("slug"))
        parsed_lastmod = parse_date(lastmod, ("%Y-%m-%d",))
        entries.append(
            SitemapEntry(
                url=loc,
                job_id=match.group("id"),
                slug=match.group("slug"),
                lastmod=datetime(parsed_lastmod.year, parsed_lastmod.month, parsed_lastmod.day, tzinfo=timezone.utc)
                if parsed_lastmod
                else None,
                slug_country=country.group("cc") if country else None,
            )
        )
    return entries


def parse_job_page(html: str) -> dict:
    """Extract the labelled fields, title and description blocks from a CSB job page."""
    soup = BeautifulSoup(html, "lxml")
    fields: dict[str, str] = {}
    for token in soup.select(".joblayouttoken"):
        label = token.select_one(".joblayouttoken-label")
        value = token.select_one(".rtltextaligneligible")
        if label and value:
            key = label.get_text(" ", strip=True).rstrip(":").strip()
            text = value.get_text(" ", strip=True)
            if key and text and key not in fields:
                fields[key] = text
    title_node = soup.select_one('[itemprop="title"]')
    descriptions = soup.select('[itemprop="description"]')
    meta = {}
    for name in ("streetAddress", "datePosted", "validThrough"):
        node = soup.select_one(f'meta[itemprop="{name}"]')
        if node and node.get("content", "").strip():
            meta[name] = node["content"].strip()
    return {
        "title": title_node.get_text(" ", strip=True) if title_node else fields.get("Job Title"),
        "fields": fields,
        "meta": meta,  # schema.org values: streetAddress "Kolkata, IN, 700016", datePosted "Wed Nov 18 00:00:00 UTC 2026"
        "description_html": "\n".join(str(node) for node in descriptions) or None,
    }


def parse_meta_date(value: str | None) -> date | None:
    """CSB schema.org dates look like 'Wed Nov 18 00:00:00 UTC 2026'."""
    if not value:
        return None
    try:
        return datetime.strptime(value.replace("UTC ", ""), "%a %b %d %H:%M:%S %Y").date()
    except ValueError:
        return None


@dataclass(frozen=True)
class SearchRow:
    job_id: str
    url: str
    title: str
    location: str | None
    date_text: str | None


_PAGINATION_RE = re.compile(r"of\s+([\d,]+)")


def parse_search_page(html: str, base_url: str) -> tuple[list[SearchRow], int | None]:
    """Rows of a CSB search results table and the total result count."""
    soup = BeautifulSoup(html, "lxml")
    rows: list[SearchRow] = []
    for row in soup.select("tr.data-row"):
        link = row.select_one("a.jobTitle-link")
        if link is None or not link.get("href"):
            continue
        href = link["href"]
        match = re.search(r"/(\d+)/?$", href.split("?")[0])
        if not match:
            continue
        location = row.select_one(".colLocation .jobLocation") or row.select_one(".jobLocation")
        posted = row.select_one(".colDate .jobDate") or row.select_one(".jobDate")
        rows.append(
            SearchRow(
                job_id=match.group(1),
                url=href if href.startswith("http") else base_url + href,
                title=link.get_text(" ", strip=True),
                location=location.get_text(" ", strip=True) if location else None,
                date_text=posted.get_text(" ", strip=True) if posted else None,
            )
        )
    label = soup.select_one(".paginationLabel")
    match = _PAGINATION_RE.search(label.get_text(" ", strip=True)) if label else None
    return rows, int(match.group(1).replace(",", "")) if match else None


def split_csb_location(text: str | None) -> tuple[str | None, str | None, str | None]:
    """'Chennai, TN, IN, 600113' -> ('Chennai', 'TN', 'India'); country codes other than IN are kept as-is."""
    parts = [p.strip() for p in (text or "").split(",") if p.strip() and not p.strip()[:1].isdigit()]
    if not parts:
        return None, None, None
    country = parts[-1] if len(parts) >= 2 and len(parts[-1]) == 2 and parts[-1].isupper() else None
    if country:
        parts = parts[:-1]
    city = parts[0] if parts else None
    state = parts[1] if len(parts) >= 2 else None
    return city, state, ("India" if country == "IN" else country)


class SuccessFactorsSitemapScraper(BaseScraper):
    """Subclass and set `base_url` (e.g. "https://careers.wipro.com")."""

    platform = "SAP SuccessFactors CSB"
    base_url: ClassVar[str]
    sitemap_path: ClassVar[str] = "/sitemap.xml"
    country_codes: ClassVar[tuple[str, ...]] = ("IND",)
    # Date format of "Posting Start Date" on this site (CSB renders it in the site's locale).
    date_formats: ClassVar[tuple[str, ...]] = ("%m/%d/%y", "%m/%d/%Y", "%b %d, %Y", "%d %b %Y", "%Y-%m-%d")

    def wanted(self, entry: SitemapEntry) -> bool:
        return entry.slug_country is None or entry.slug_country in self.country_codes

    def to_raw_job(self, entry: SitemapEntry, page: dict) -> RawJob:
        fields = page["fields"]
        description_html = page["description_html"]
        country = fields.get("Country") or fields.get("Country/Region")
        if not country and entry.slug_country == "IND":
            country = "India"  # taken from the source's own job URL
        city = fields.get("City")
        state = fields.get("State/Province") or fields.get("State")
        job = RawJob(
            company=self.name,
            title=clean(page["title"]) or "",
            job_id=entry.job_id,
            location=", ".join(p for p in (city, state, country) if p) or None,
            city=city,
            state=state,
            country=country,
            description=description_html,
            date_posted=parse_date(fields.get("Posting Start Date") or fields.get("Date"), self.date_formats),
            apply_url=entry.url,
            source_url=entry.url,
            last_updated=entry.lastmod,
            extra={"fields": fields, "description_text": html_to_text(description_html)},
        )
        return self.enrich(job)

    def enrich(self, job: RawJob) -> RawJob:
        """Hook for company-specific structured fields the site prints in a fixed format."""
        return job

    def fetch_jobs(self) -> Iterator[RawJob]:
        sitemap = self.http.get(self.base_url + self.sitemap_path, headers={"Accept": "application/xml"})
        entries = [e for e in parse_sitemap(sitemap.content) if self.wanted(e)]
        if not entries:
            raise ParseError(f"{self.key}: sitemap lists no job URLs for {self.country_codes}")
        for entry in entries:
            self.mark_listed(entry.job_id)
        self.listing_complete = True

        for entry in entries:
            if self.is_known_unchanged(entry.job_id, entry.lastmod):
                continue
            if not self.take_detail_budget():
                self.degrade("detail download budget used up; remaining jobs are fetched next run")
                return
            try:
                response = self.http.get(entry.url, headers={"Accept": "text/html"})
            except AccessBlockedError:
                raise
            except FetchError as exc:
                if exc.status_code in (404, 410):
                    continue  # job removed between sitemap generation and now
                self.degrade(f"some job pages could not be downloaded ({exc})")
                continue
            page = parse_job_page(response.text)
            if not page["title"]:
                raise ParseError(f"{self.key}: job page has no title ({entry.url})")
            yield self.to_raw_job(entry, page)


class SuccessFactorsSearchScraper(BaseScraper):
    """For CSB sites whose server-rendered search page can filter by location.

    Subclass and set `base_url` and, if needed, `search_path` / `location_query`.
    """

    platform = "SAP SuccessFactors CSB"
    base_url: ClassVar[str]
    search_path: ClassVar[str] = "/search/"
    location_query: ClassVar[str | None] = "India"  # None: list everything and filter rows by country
    page_size: ClassVar[int] = 25
    row_date_formats: ClassVar[tuple[str, ...]] = ("%b %d, %Y", "%d %b %Y", "%m/%d/%y", "%d/%m/%Y")

    def row_is_india(self, row: SearchRow) -> bool:
        _, _, country = split_csb_location(row.location)
        return country == "India" or (country is None and mentions_india(row.location or ""))

    def _search(self, startrow: int) -> tuple[list[SearchRow], int | None]:
        params = {"q": "", "startrow": startrow}
        if self.location_query:
            params["locationsearch"] = self.location_query
        response = self.http.get(self.base_url + self.search_path, params=params, headers={"Accept": "text/html"})
        return parse_search_page(response.text, self.base_url)

    def to_raw_job(self, row: SearchRow, page: dict | None) -> RawJob:
        fields = (page or {}).get("fields") or {}
        meta = (page or {}).get("meta") or {}
        description_html = (page or {}).get("description_html")
        location = meta.get("streetAddress") or row.location
        city, state, country = split_csb_location(location)
        extra = {"fields": fields, "detail_fetched": page is not None}
        if description_html:
            extra["description_text"] = html_to_text(description_html)
        job = RawJob(
            company=self.name,
            title=clean((page or {}).get("title")) or row.title,
            job_id=row.job_id,
            location=location,
            city=city,
            state=state,
            country=country,
            description=description_html,
            date_posted=parse_meta_date(meta.get("datePosted")) or parse_date(row.date_text, self.row_date_formats),
            application_deadline=parse_meta_date(meta.get("validThrough")),
            apply_url=row.url,
            source_url=row.url,
            extra=extra,
        )
        return self.enrich(job)

    def enrich(self, job: RawJob) -> RawJob:
        return job

    def fetch_jobs(self) -> Iterator[RawJob]:
        rows: dict[str, SearchRow] = {}
        startrow, total = 0, None
        while total is None or startrow < total:
            page_rows, page_total = self._search(startrow)
            if total is None:
                if page_total is None:
                    if not page_rows:
                        raise ParseError(f"{self.key}: search page has no results table")
                    page_total = len(page_rows)
                total = page_total
            if not page_rows:
                break
            for row in page_rows:
                rows.setdefault(row.job_id, row)
            startrow += len(page_rows)
        wanted = [r for r in rows.values() if self.row_is_india(r)]
        for row in wanted:
            self.mark_listed(row.job_id)
        self.listing_complete = True

        for row in wanted:
            if self.is_known_unchanged(row.job_id):
                continue
            page = None
            if self.take_detail_budget():
                try:
                    response = self.http.get(row.url, headers={"Accept": "text/html"})
                    page = parse_job_page(response.text)
                except AccessBlockedError:
                    raise
                except FetchError as exc:
                    if exc.status_code in (404, 410):
                        continue
                    self.degrade(f"some job pages could not be downloaded ({exc})")
            else:
                self.degrade("detail download budget used up; remaining details are fetched next run")
            yield self.to_raw_job(row, page)
