"""IBM: the search API behind ibm.com/careers/search, filtered by the index's own country field
(`field_keyword_05 = India`).

IBM's job detail pages (careers.ibm.com/careers/JobDetail) answer automated clients with an empty
HTTP 202 challenge, so full descriptions are not collected: each job keeps the search snippet
(`extra.description_snippet`) and the structured fields. Experience years are therefore rarely known.
"""

from __future__ import annotations

import re
from typing import Any, Iterator

from companies.adapters.parsing import clean, parse_date
from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import ParseError

API_URL = "https://www-api.ibm.com/search/api/v2"
PAGE_SIZE = 100
FIELDS = ["_id", "title", "url", "description", "field_keyword_05", "field_keyword_08",
          "field_keyword_17", "field_keyword_18", "field_keyword_19", "dcdate"]


class IbmScraper(BaseScraper):
    key = "ibm"
    name = "IBM"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://www.ibm.com/careers/search?field_keyword_05[0]=India"
    platform = "IBM careers search API"
    source_url = API_URL
    status = IntegrationStatus.ACTIVE

    def _page(self, offset: int) -> dict[str, Any]:
        body = {
            "appId": "careers",
            "scopes": ["careers2"],
            "query": {"bool": {"must": []}},
            "post_filter": {"term": {"field_keyword_05": "India"}},
            "size": PAGE_SIZE,
            "from": offset,
            "sort": [{"dcdate": "desc"}, "_score"],
            "lang": "zz",
            "localeSelector": {},
            "sm": {"query": "", "lang": "zz"},
            "_source": FIELDS,
        }
        data = self.http.post_json(API_URL, json=body, headers={"Accept": "application/json"})
        hits = data.get("hits") if isinstance(data, dict) else None
        if not isinstance(hits, dict) or not isinstance(hits.get("hits"), list):
            raise ParseError("ibm: search response has no hits.hits")
        return hits

    def to_raw_job(self, source: dict[str, Any]) -> RawJob:
        url = clean(source.get("url"))
        match = re.search(r"jobId=(\d+)", url or "")
        place = clean(source.get("field_keyword_19"))  # "Kolkata, IN" or "Multiple Cities"
        parts = [p.strip() for p in (place or "").split(",")]
        city = parts[0] if len(parts) == 2 and parts[1] == "IN" else None
        work = clean(source.get("field_keyword_17"))  # Hybrid / Remote / On-site
        level = clean(source.get("field_keyword_18"))  # Entry Level / Professional / ...
        return RawJob(
            company=self.name,
            title=clean(source.get("title")) or "",
            job_id=match.group(1) if match else None,
            location=", ".join(p for p in (city or place, "India") if p),
            city=city,
            country=clean(source.get("field_keyword_05")),
            date_posted=parse_date(source.get("dcdate"), ("%Y-%m-%d",)),
            apply_url=url,
            source_url=url,
            remote=True if work and work.lower() == "remote" else None,
            extra={
                "experience_level": level,
                "work_arrangement": work,
                "job_area": clean(source.get("field_keyword_08")),
                "description_snippet": clean(source.get("description")),
            },
        )

    def fetch_jobs(self) -> Iterator[RawJob]:
        offset = 0
        while True:
            hits = self._page(offset)
            items = hits["hits"]
            for item in items:
                job = self.to_raw_job(item.get("_source") or {})
                if job.job_id:
                    self.mark_listed(job.job_id)
                yield job
            offset += len(items)
            total = hits.get("total")
            total = total.get("value") if isinstance(total, dict) else total
            if not items or offset >= int(total or 0):
                break
        self.listing_complete = True
