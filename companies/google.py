"""Google: google.com/about/careers job results filtered with location=India.

The results page embeds its data in `AF_initDataCallback({key: 'ds:1', ... data: [...]})`: 20 jobs per
page, each with the full description. The data is positional (no field names), so the parser checks
the shape of every record and raises ParseError when it changes. Google publishes no posting date.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterator

from companies.adapters.parsing import clean, html_to_text
from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import ParseError

RESULTS_URL = "https://www.google.com/about/careers/applications/jobs/results"
_DATA_RE = re.compile(r"AF_initDataCallback\(\{key: 'ds:1',.*?data:(.*?), sideChannel: \{\}\}\);</script>", re.S)


def parse_results(html: str) -> tuple[list[list[Any]], int]:
    match = _DATA_RE.search(html)
    if not match:
        raise ParseError("google: results page has no ds:1 data block")
    try:
        data = json.loads(match.group(1))
        jobs, total = data[0] or [], int(data[2] or 0)
    except (json.JSONDecodeError, IndexError, TypeError, ValueError) as exc:
        raise ParseError(f"google: unexpected ds:1 structure ({exc})") from exc
    return jobs, total


def _html(value: Any) -> str | None:
    return value[1] if isinstance(value, list) and len(value) > 1 and isinstance(value[1], str) and value[1] else None


class GoogleScraper(BaseScraper):
    key = "google"
    name = "Google"
    category = CompanyCategory.PRODUCT
    careers_url = f"{RESULTS_URL}?location=India"
    platform = "Google Careers"
    source_url = f"{RESULTS_URL}?location=India"
    status = IntegrationStatus.ACTIVE

    def to_raw_job(self, record: list[Any]) -> RawJob:
        if not isinstance(record, list) or len(record) < 11 or not isinstance(record[1], str):
            raise ParseError("google: job record has an unexpected shape")
        job_id = str(record[0])
        about, responsibilities, qualifications = _html(record[10]), _html(record[3]), _html(record[4])
        sections = [about,
                    f"<h3>Responsibilities</h3>{responsibilities}" if responsibilities else None,
                    qualifications]
        description_html = "\n".join(s for s in sections if s) or None
        places = [p for p in record[9] or [] if isinstance(p, list) and p]
        india = [p for p in places if len(p) > 5 and p[5] == "IN"]
        single = india[0] if len(india) == 1 else None
        url = f"{RESULTS_URL}/{job_id}"
        return RawJob(
            company=self.name,
            title=clean(record[1]) or "",
            job_id=job_id,
            location="; ".join(clean(p[0]) for p in places if clean(p[0])) or None,
            city=clean(single[2]) if single else None,
            state=clean(single[4]) if single else None,
            country="India" if india else None,
            description=description_html,
            apply_url=url,
            source_url=url,
            extra={
                "all_locations": [clean(p[0]) for p in places],
                "brand": clean(record[7]) if len(record) > 7 else None,
                "description_text": html_to_text(description_html),
            },
        )

    def fetch_jobs(self) -> Iterator[RawJob]:
        page_number, seen, total = 1, 0, None
        while total is None or seen < total:
            response = self.http.get(RESULTS_URL, params={"location": "India", "page": page_number},
                                     headers={"Accept": "text/html"})
            records, total = parse_results(response.text)
            if not records:
                break
            for record in records:
                job = self.to_raw_job(record)
                self.mark_listed(job.job_id)
                yield job
            seen += len(records)
            page_number += 1
        self.listing_complete = True
