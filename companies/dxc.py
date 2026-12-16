"""DXC Technology: the job API behind careers.dxc.com (m-cloud, organization 2492).

The API ignores country filters and returns DXC's worldwide listing (~1,400 jobs, 14 requests),
which includes full descriptions; India jobs are selected here by their country code.
"""

from __future__ import annotations

from typing import Any, Iterator

from companies.adapters.parsing import clean, html_to_text, parse_datetime
from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import ParseError

API_URL = "https://jobsapi-internal.m-cloud.io/api/job"
PAGE_SIZE = 100


class DxcScraper(BaseScraper):
    key = "dxc"
    name = "DXC Technology"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://careers.dxc.com/"
    platform = "m-cloud (Workday ATS)"
    source_url = API_URL
    status = IntegrationStatus.ACTIVE

    def _page(self, offset: int) -> dict[str, Any]:
        data = self.http.get_json(
            API_URL,
            params={"Organization": 2492, "Limit": PAGE_SIZE, "Offset": offset},
            headers={"Accept": "application/json"},
        )
        if not isinstance(data, dict) or not isinstance(data.get("queryResult"), list):
            raise ParseError("dxc: job API response has no queryResult list")
        return data

    @staticmethod
    def is_india(item: dict[str, Any]) -> bool:
        if item.get("primary_country") == "IN":
            return True
        return any(isinstance(l, dict) and l.get("country") == "IN" for l in item.get("addtnl_locations") or [])

    def to_raw_job(self, item: dict[str, Any]) -> RawJob:
        description_html = item.get("description")
        url = clean(item.get("url"))
        city, state = clean(item.get("primary_city")), clean(item.get("primary_state"))
        country = "India" if item.get("primary_country") == "IN" else clean(item.get("primary_country"))
        updated = parse_datetime(item.get("update_date"))
        opened = parse_datetime(item.get("open_date"))
        closes = parse_datetime(item.get("close_date"))
        return RawJob(
            company=self.name,
            title=clean(item.get("title")) or "",
            job_id=clean(item.get("ref")) or str(item.get("id")),
            location=", ".join(p for p in (city, state, country) if p) or None,
            city=city,
            state=state,
            country=country,
            description=description_html,
            education=clean(item.get("education")),
            employment_type=clean(item.get("employment_type")),
            date_posted=opened.date() if opened else None,
            application_deadline=closes.date() if closes else None,
            apply_url=clean(item.get("seo_url")) or url,
            source_url=url,
            last_updated=updated,
            extra={
                "category": clean(item.get("primary_category")),
                "level": clean(item.get("level")),
                "years_experience": clean(item.get("years_experience")),
                "additional_locations": item.get("addtnl_locations") or [],
                "description_text": html_to_text(description_html),
            },
        )

    def fetch_jobs(self) -> Iterator[RawJob]:
        offset = 0
        while True:
            page = self._page(offset)
            items = page["queryResult"]
            for item in items:
                if not self.is_india(item):
                    continue
                job = self.to_raw_job(item)
                self.mark_listed(job.job_id)
                yield job
            offset += len(items)
            if not items or offset >= int(page.get("totalHits") or 0):
                break
        self.listing_complete = True
