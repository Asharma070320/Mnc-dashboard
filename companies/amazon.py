"""Amazon: amazon.jobs search JSON (the backend of amazon.jobs/en/search), filtered to India
with the site's own `normalized_country_code[]=IND`. Listings include the full description."""

from __future__ import annotations

import re
from typing import Any, Iterator

from companies.adapters.parsing import clean, html_to_text, parse_date
from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import ParseError

API_URL = "https://www.amazon.jobs/en/search.json"
PAGE_SIZE = 100


class AmazonScraper(BaseScraper):
    key = "amazon"
    name = "Amazon"
    category = CompanyCategory.PRODUCT
    careers_url = "https://www.amazon.jobs/en/locations/india"
    platform = "amazon.jobs"
    source_url = API_URL
    status = IntegrationStatus.ACTIVE

    def _page(self, offset: int) -> dict[str, Any]:
        data = self.http.get_json(
            API_URL,
            params={"normalized_country_code[]": "IND", "result_limit": PAGE_SIZE, "offset": offset, "sort": "recent"},
            headers={"Accept": "application/json"},
        )
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
            raise ParseError("amazon: search response has no 'jobs' list")
        return data

    def to_raw_job(self, item: dict[str, Any]) -> RawJob:
        sections = [
            item.get("description"),
            "<h3>Basic qualifications</h3>" + item["basic_qualifications"] if item.get("basic_qualifications") else None,
            "<h3>Preferred qualifications</h3>" + item["preferred_qualifications"]
            if item.get("preferred_qualifications")
            else None,
        ]
        description_html = "<br/>".join(s for s in sections if s) or None
        normalized = [p.strip() for p in (item.get("normalized_location") or "").split(",")]
        path = clean(item.get("job_path"))
        url = f"https://www.amazon.jobs{path}" if path else None
        return RawJob(
            company=self.name,
            title=clean(item.get("title")) or "",
            job_id=clean(item.get("id_icims")) or clean(item.get("id")),
            location=clean(item.get("normalized_location")) or clean(item.get("location")),
            city=clean(item.get("city")),
            state=normalized[1] if len(normalized) == 3 else None,
            country="India" if item.get("country_code") == "IND" else clean(item.get("country_code")),
            description=description_html,
            employment_type=clean(item.get("job_schedule_type")),
            date_posted=parse_date(re.sub(r"\s+", " ", item.get("posted_date") or ""), ("%B %d, %Y",)),
            apply_url=clean(item.get("url_next_step")) or url,
            source_url=url,
            extra={
                "job_category": clean(item.get("job_category")),
                "business_category": clean(item.get("business_category")),
                "legal_entity": clean(item.get("company_name")),
                "is_intern": item.get("is_intern"),
                "university_job": item.get("university_job"),
                "description_text": html_to_text(description_html),
            },
        )

    def fetch_jobs(self) -> Iterator[RawJob]:
        offset = 0
        while True:
            page = self._page(offset)
            items = page["jobs"]
            for item in items:
                job = self.to_raw_job(item)
                if job.job_id:
                    self.mark_listed(job.job_id)
                yield job
            offset += len(items)
            if not items or offset >= int(page.get("hits") or 0):
                break
        self.listing_complete = True
