"""Deloitte: two official India sources.

* Deloitte South Asia (Deloitte India's own firm): SuccessFactors CSB site southasiacareers.deloitte.com,
  searched with locationsearch=India. Job IDs are the site's numeric IDs.
* Deloitte US – India Offices (USI): Avature site usijobs.deloitte.com. Job IDs are prefixed "usi-".
"""

from __future__ import annotations

from typing import Iterator

from companies.adapters import avature
from companies.adapters.parsing import clean, html_to_text
from companies.adapters.successfactors import SuccessFactorsSearchScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import AccessBlockedError, FetchError, ParseError
from engine.india_locations import mentions_india

USI_SEARCH = "https://usijobs.deloitte.com/en_US/careersUSI/SearchJobs"
USI_PAGE = 10


class DeloitteScraper(SuccessFactorsSearchScraper):
    key = "deloitte"
    name = "Deloitte"
    category = CompanyCategory.CONSULTING
    careers_url = "https://www2.deloitte.com/in/en/careers.html"
    platform = "SAP SuccessFactors CSB + Avature"
    source_url = "https://southasiacareers.deloitte.com/search/ ; " + USI_SEARCH
    status = IntegrationStatus.ACTIVE
    base_url = "https://southasiacareers.deloitte.com"

    def fetch_jobs(self) -> Iterator[RawJob]:
        yield from super().fetch_jobs()  # South Asia; sets listing_complete when its listing is done
        south_asia_complete = self.listing_complete
        self.listing_complete = False
        yield from self._usi()
        self.listing_complete = south_asia_complete and self.listing_complete

    def _usi(self) -> Iterator[RawJob]:
        rows: dict[str, avature.AvatureRow] = {}
        offset, total = 0, None
        while total is None or offset < total:
            response = self.http.get(
                USI_SEARCH, params={"jobRecordsPerPage": USI_PAGE, "jobOffset": offset}, headers={"Accept": "text/html"}
            )
            page_rows, page_total = avature.parse_search(response.text)
            if total is None:
                if page_total is None and not page_rows:
                    raise ParseError("deloitte: USI search page has no results")
                total = page_total or len(page_rows)
            if not page_rows:
                break
            for row in page_rows:
                rows.setdefault(row.job_id, row)
            offset += USI_PAGE
        wanted = [r for r in rows.values() if self.usi_is_india(r)]
        for row in wanted:
            self.mark_listed(f"usi-{row.job_id}")
        self.listing_complete = True

        for row in wanted:
            job_id = f"usi-{row.job_id}"
            if self.is_known_unchanged(job_id):
                continue
            page = None
            if self.take_detail_budget():
                try:
                    page = avature.parse_job(self.http.get(row.url, headers={"Accept": "text/html"}).text)
                except AccessBlockedError:
                    raise
                except FetchError as exc:
                    if exc.status_code in (404, 410):
                        continue
                    self.degrade(f"some USI job pages could not be downloaded ({exc})")
            else:
                self.degrade("detail download budget used up; remaining details are fetched next run")
            yield self.usi_raw_job(row, job_id, page)

    @staticmethod
    def usi_is_india(row: avature.AvatureRow) -> bool:
        """USI is "Deloitte US – India Offices": rows without a city ("Multiple Locations") still carry
        that business label, which places them in India."""
        return mentions_india(row.location or "") or any("india offices" in s.lower() for s in row.subtitle[:1])

    def usi_raw_job(self, row: avature.AvatureRow, job_id: str, page: dict | None) -> RawJob:
        parts = [p.strip() for p in (row.location or "").split(",")]
        description_html = (page or {}).get("description_html")
        return RawJob(
            company=self.name,
            title=row.title,
            job_id=job_id,
            location=row.location,
            city=parts[0] if len(parts) == 3 else None,
            state=parts[1] if len(parts) == 3 else None,
            country=parts[-1] if len(parts) >= 2 else ("India" if self.usi_is_india(row) else None),
            description=description_html,
            apply_url=row.url,
            source_url=row.url,
            extra={
                "source": "Deloitte USI",
                "business": clean(row.subtitle[0]) if row.subtitle else None,
                "india_basis": None if len(parts) >= 2 else "site section 'Deloitte US – India Offices'",
                "legal_entity": clean(row.subtitle[1]) if len(row.subtitle) > 2 else None,
                "requisition_code": (page or {}).get("requisition_code"),
                "detail_fetched": page is not None,
                "description_text": html_to_text(description_html),
            },
        )
