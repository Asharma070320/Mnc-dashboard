"""Microsoft: the Eightfold "pcsx" API behind apply.careers.microsoft.com (robots.txt explicitly
allows /api/pcsx). Search with location=India, then one detail call per new job for the description.
The API rate-limits quickly (HTTP 429), so requests to this host are spaced 6 seconds apart."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterator

from companies.adapters.parsing import clean, html_to_text
from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import AccessBlockedError, FetchError, ParseError
from engine.india_locations import mentions_india

HOST = "apply.careers.microsoft.com"
SEARCH_URL = f"https://{HOST}/api/pcsx/search"
DETAIL_URL = f"https://{HOST}/api/pcsx/position_details"


def _ts_date(value: Any):
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc).date()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _first(value: Any) -> str | None:
    if isinstance(value, list):
        return clean(value[0]) if value else None
    return clean(value)


class MicrosoftScraper(BaseScraper):
    key = "microsoft"
    name = "Microsoft"
    category = CompanyCategory.PRODUCT
    careers_url = "https://careers.microsoft.com/v2/global/en/locations/india.html"
    platform = "Eightfold"
    source_url = SEARCH_URL
    status = IntegrationStatus.ACTIVE
    request_interval = 6.0

    def is_india(self, position: dict[str, Any]) -> bool:
        if "IN" in (position.get("standardizedLocations") or []):
            return True
        return any(mentions_india(l) for l in position.get("locations") or [])

    def _search(self, start: int) -> dict[str, Any]:
        data = self.http.get_json(
            SEARCH_URL,
            params={"domain": "microsoft.com", "query": "", "location": "India", "start": start},
            headers={"Accept": "application/json"},
        )
        body = data.get("data") if isinstance(data, dict) else None
        if not isinstance(body, dict) or not isinstance(body.get("positions"), list):
            raise ParseError("microsoft: search response has no data.positions")
        return body

    def to_raw_job(self, position: dict[str, Any], detail: dict[str, Any] | None) -> RawJob:
        source = detail or position
        locations = [clean(l) for l in source.get("locations") or [] if clean(l)]
        description_html = (detail or {}).get("jobDescription")
        url = clean(source.get("publicUrl")) or f"https://{HOST}/careers/job/{position.get('id')}"
        work_option = clean(source.get("workLocationOption"))
        single = [p.strip() for p in locations[0].split(",")] if len(locations) == 1 else []
        return RawJob(
            company=self.name,
            title=clean(source.get("name")) or "",
            job_id=clean(position.get("displayJobId")) or str(position.get("id")),
            location="; ".join(locations) or None,
            # "India, Karnataka, Bangalore" (country first); "Multiple Locations" is not a city
            city=single[2] if len(single) == 3 and "multiple" not in single[2].lower() else None,
            state=single[1] if len(single) == 3 and "multiple" not in single[1].lower() else None,
            country="India" if "IN" in (source.get("standardizedLocations") or []) else None,
            description=description_html,
            employment_type=_first((detail or {}).get("efcustomTextEmploymentType")),
            date_posted=_ts_date(source.get("postedTs")),
            apply_url=url,
            source_url=url,
            remote=True if work_option == "remote" else None,
            extra={
                "position_id": str(position.get("id")),
                "department": clean(source.get("department")),
                "work_location_option": work_option,
                "role_type": _first((detail or {}).get("efcustomTextRoletype")),
                "profession": _first((detail or {}).get("efcustomTextCurrentProfession")),
                "detail_fetched": detail is not None,
                "description_text": html_to_text(description_html),
                **({"is_intern": True} if "intern" in (_first((detail or {}).get("efcustomTextEmploymentType")) or "").lower() else {}),
            },
        )

    def fetch_jobs(self) -> Iterator[RawJob]:
        self.http.set_host_interval(HOST, self.request_interval)
        positions: list[dict[str, Any]] = []
        start = 0
        while True:
            body = self._search(start)
            batch = body["positions"]
            positions.extend(batch)
            start += len(batch)
            if not batch or start >= int(body.get("count") or 0):
                break
        india = [p for p in positions if self.is_india(p)]
        for p in india:
            self.mark_listed(clean(p.get("displayJobId")) or str(p.get("id")))
        self.listing_complete = True

        for position in india:
            job_id = clean(position.get("displayJobId")) or str(position.get("id"))
            if self.is_known_unchanged(job_id):
                continue
            detail = None
            if self.take_detail_budget():
                try:
                    data = self.http.get_json(
                        DETAIL_URL,
                        params={"position_id": position.get("id"), "domain": "microsoft.com", "hl": "en"},
                        headers={"Accept": "application/json"},
                    )
                    detail = data.get("data") if isinstance(data, dict) else None
                except AccessBlockedError:
                    raise
                except FetchError as exc:
                    self.degrade(f"some job details could not be downloaded ({exc})")
            else:
                self.degrade("detail download budget used up; remaining details are fetched next run")
            yield self.to_raw_job(position, detail)
