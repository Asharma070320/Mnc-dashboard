"""Capgemini: the job-search API behind capgemini.com/in-en/careers/join-capgemini/job-search/.

`country_code=in-en` is the India careers site's own filter, so every result belongs to the India site.
"""

from __future__ import annotations

from typing import Any, Iterator

from companies.adapters.parsing import clean, html_to_text, parse_datetime, split_list
from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import ParseError

API_URL = "https://cg-jobstream-api.azurewebsites.net/api/job-search"
PAGE_SIZE = 100


class CapgeminiScraper(BaseScraper):
    key = "capgemini"
    name = "Capgemini"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://www.capgemini.com/in-en/careers/join-capgemini/job-search/"
    platform = "Capgemini job API"
    source_url = API_URL
    status = IntegrationStatus.ACTIVE

    def _page(self, page: int) -> dict[str, Any]:
        data = self.http.get_json(
            API_URL,
            params={"page": page, "size": PAGE_SIZE, "country_code": "in-en"},
            headers={"Accept": "application/json"},
        )
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise ParseError("capgemini: API response has no 'data' list")
        return data

    def to_raw_job(self, item: dict[str, Any]) -> RawJob:
        location = clean(item.get("location"))
        cities = split_list(location, r",")
        description_html = item.get("description")
        return RawJob(
            company=self.name,
            title=clean(item.get("title")) or "",
            job_id=clean(item.get("ref")) or clean(item.get("id")),
            location=location,
            city=cities[0] if cities and len(cities) == 1 else None,
            country="India",  # the in-en site lists India jobs only
            description=description_html,
            education=clean(item.get("education_level")),
            employment_type=clean(item.get("contract_type")),
            apply_url=clean(item.get("apply_job_url")),
            source_url=clean(item.get("apply_job_url")),
            last_updated=parse_datetime(item.get("updated_at")),
            extra={
                "experience_level": clean(item.get("experience_level")),
                "brand": clean(item.get("brand")),
                "business_unit": clean(item.get("sbu")),
                "professional_community": clean(item.get("professional_communities")),
                "all_cities": cities,
                "description_text": clean(item.get("description_stripped")) or html_to_text(description_html),
            },
        )

    def fetch_jobs(self) -> Iterator[RawJob]:
        page_number = 1
        seen = 0
        while True:
            page = self._page(page_number)
            items = page["data"]
            total = page.get("count") or 0
            for item in items:
                job = self.to_raw_job(item)
                if job.job_id:
                    self.mark_listed(job.job_id)
                yield job
            seen += len(items)
            if not items or seen >= total or len(items) < PAGE_SIZE:
                break
            page_number += 1
        self.listing_complete = True
