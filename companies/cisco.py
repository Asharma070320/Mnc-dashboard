"""Cisco: Phenom career site careers.cisco.com, filtered with the site's own `qcountry=India`.
Search pages carry 10 jobs each; the job page adds the full description."""

from __future__ import annotations

from typing import Any, Iterator

from companies.adapters import phenom
from companies.adapters.parsing import clean, html_to_text, parse_datetime
from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import AccessBlockedError, FetchError, ParseError

BASE = "https://careers.cisco.com/global/en"


def _location_name(value: Any) -> str | None:
    """Search pages give "Gurgaon, India"; job pages give {"location": "Gurgaon, India", ...}."""
    if isinstance(value, dict):
        return clean(value.get("location") or value.get("locationName"))
    return clean(value) if isinstance(value, str) else None


class CiscoScraper(BaseScraper):
    key = "cisco"
    name = "Cisco"
    category = CompanyCategory.PRODUCT
    careers_url = f"{BASE}/search-results?qcountry=India"
    platform = "Phenom"
    source_url = f"{BASE}/search-results?qcountry=India"
    status = IntegrationStatus.ACTIVE

    def job_url(self, job_id: str) -> str:
        return f"{BASE}/job/{job_id}"

    def to_raw_job(self, item: dict[str, Any], detail: dict[str, Any] | None) -> RawJob:
        source = {**item, **(detail or {})}
        job_id = str(item.get("jobId"))
        description_html = (detail or {}).get("description")
        locations = [_location_name(l) for l in item.get("multi_location") or []]
        locations = [l for l in locations if l] or [clean(source.get("location"))]
        posted = parse_datetime(source.get("postedDate"))
        remote_type = clean(source.get("RemoteType"))
        return RawJob(
            company=self.name,
            title=clean(source.get("title")) or "",
            job_id=job_id,
            location="; ".join(l for l in locations if l) or None,
            city=clean(source.get("city")),
            state=clean(source.get("state")),
            country=clean(source.get("country")),
            description=description_html,
            employment_type=clean(source.get("type")),
            date_posted=posted.date() if posted else None,
            apply_url=clean(source.get("applyUrl")) or self.job_url(job_id),
            source_url=self.job_url(job_id),
            remote=True if remote_type and "remote" in remote_type.lower() else None,
            extra={
                "category": clean(source.get("category")),
                "remote_type": remote_type,
                "hire_type": clean(source.get("HireType")),
                "description_teaser": clean(item.get("descriptionTeaser")),
                "detail_fetched": detail is not None,
                "description_text": html_to_text(description_html),
            },
        )

    def fetch_jobs(self) -> Iterator[RawJob]:
        items: dict[str, dict[str, Any]] = {}
        offset, total = 0, None
        while total is None or offset < total:
            page = self.http.get(f"{BASE}/search-results", params={"qcountry": "India", "from": offset},
                                 headers={"Accept": "text/html"})
            jobs, total = phenom.search_results(phenom.extract_ddo(page.text))
            if not jobs:
                break
            for job in jobs:
                if job.get("jobId"):
                    items.setdefault(str(job["jobId"]), job)
            offset += len(jobs)
        for job_id in items:
            self.mark_listed(job_id)
        self.listing_complete = True

        for job_id, item in items.items():
            if self.is_known_unchanged(job_id):
                continue
            detail = None
            if self.take_detail_budget():
                try:
                    detail = phenom.job_detail(phenom.extract_ddo(self.http.get(self.job_url(job_id)).text))
                except AccessBlockedError:
                    raise
                except (FetchError, ParseError) as exc:
                    if isinstance(exc, FetchError) and exc.status_code in (404, 410):
                        continue
                    self.degrade(f"some job pages could not be read ({exc})")
            else:
                self.degrade("detail download budget used up; remaining details are fetched next run")
            yield self.to_raw_job(item, detail)
