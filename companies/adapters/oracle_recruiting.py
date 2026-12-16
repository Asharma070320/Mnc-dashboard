"""Oracle Recruiting Cloud (Candidate Experience) adapter: Oracle, KPMG India.

The careers sites are single-page apps backed by public REST resources:
* list:   GET {host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions
          ?onlyData=true&expand=requisitionList.secondaryLocations
          &finder=findReqs;siteNumber=..,limit=..,offset=..[,locationId=..],sortBy=POSTING_DATES_DESC
* detail: GET {host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails
          ?onlyData=true&expand=all&finder=ById;Id="..",siteNumber=..
"""

from __future__ import annotations

from typing import Any, ClassVar, Iterator

from companies.adapters.parsing import clean, html_to_text, parse_date
from companies.base_scraper import BaseScraper, RawJob
from core.exceptions import AccessBlockedError, FetchError, ParseError
from engine.india_locations import mentions_india

PAGE_SIZE = 25  # the API's maximum


class OracleRecruitingScraper(BaseScraper):
    platform = "Oracle Recruiting Cloud"
    host: ClassVar[str]  # e.g. "eeho.fa.us2.oraclecloud.com"
    site_numbers: ClassVar[tuple[str, ...]]  # e.g. ("CX_45001",)
    location_id: ClassVar[str | None] = None  # the site's own "India" location facet, if it has several countries

    @property
    def _api(self) -> str:
        return f"https://{self.host}/hcmRestApi/resources/latest"

    def job_url(self, site: str, req_id: str) -> str:
        return f"https://{self.host}/hcmUI/CandidateExperience/en/sites/{site}/job/{req_id}"

    def _list_page(self, site: str, offset: int) -> dict[str, Any]:
        finder = f"findReqs;siteNumber={site},limit={PAGE_SIZE},offset={offset},sortBy=POSTING_DATES_DESC"
        if self.location_id:
            finder += f",locationId={self.location_id}"
        data = self.http.get_json(
            f"{self._api}/recruitingCEJobRequisitions",
            params={"onlyData": "true", "expand": "requisitionList.secondaryLocations", "finder": finder},
            headers={"Accept": "application/json"},
        )
        items = data.get("items") if isinstance(data, dict) else None
        if not items or "requisitionList" not in items[0]:
            raise ParseError(f"{self.key}: requisition search response has no requisitionList")
        return items[0]

    def _detail(self, site: str, req_id: str) -> dict[str, Any] | None:
        data = self.http.get_json(
            f"{self._api}/recruitingCEJobRequisitionDetails",
            params={"onlyData": "true", "expand": "all", "finder": f'ById;Id="{req_id}",siteNumber={site}'},
            headers={"Accept": "application/json"},
        )
        items = data.get("items") if isinstance(data, dict) else None
        return items[0] if items else None

    @staticmethod
    def locations(item: dict[str, Any]) -> list[str]:
        names = [clean(item.get("PrimaryLocation"))]
        names += [clean(s.get("Name")) for s in item.get("secondaryLocations") or [] if isinstance(s, dict)]
        return [n for n in names if n]

    def to_raw_job(self, site: str, item: dict[str, Any], detail: dict[str, Any] | None) -> RawJob:
        req_id = str(item.get("Id"))
        locations = self.locations(item)
        primary = locations[0] if locations else None
        parts = [p.strip() for p in (primary or "").split(",")]
        description_html = None
        extra: dict[str, Any] = {"site": site, "all_locations": locations, "detail_fetched": detail is not None}
        if detail:
            sections = [
                detail.get("ExternalDescriptionStr"),
                detail.get("ExternalResponsibilitiesStr"),
                detail.get("ExternalQualificationsStr"),
            ]
            description_html = "\n".join(s for s in sections if s) or None
            extra.update(
                job_function=clean(detail.get("JobFunction")),
                job_level=clean(detail.get("JobLevel")),
                organization=clean(detail.get("Organization")),
                description_text=html_to_text(description_html),
            )
        else:
            extra["short_description"] = clean(item.get("ShortDescriptionStr"))
        country = (
            clean(item.get("PrimaryLocationCountry"))
            or clean((detail or {}).get("PrimaryLocationCountry"))
            or (parts[-1] if len(parts) > 1 else None)
        )
        return RawJob(
            company=self.name,
            title=clean(item.get("Title")) or "",
            job_id=req_id,
            location="; ".join(locations) or None,
            city=parts[0].title() if len(parts) >= 2 else None,
            state=parts[1].title() if len(parts) >= 3 else None,
            country="India" if country in ("IN", "India") else country,
            description=description_html,
            education=clean((detail or {}).get("StudyLevel")),
            employment_type=clean((detail or {}).get("JobSchedule") or (detail or {}).get("JobType")),
            date_posted=parse_date(item.get("PostedDate"), ("%Y-%m-%d",)),
            application_deadline=parse_date(
                item.get("PostingEndDate") or (detail or {}).get("ExternalPostedEndDate"), ("%Y-%m-%d",)
            ),
            apply_url=self.job_url(site, req_id),
            source_url=self.job_url(site, req_id),
            remote=(clean(item.get("WorkplaceTypeCode")) == "ORA_REMOTE") or None,
            extra=extra,
        )

    def fetch_jobs(self) -> Iterator[RawJob]:
        for site in self.site_numbers:
            offset, total = 0, None
            while total is None or offset < total:
                page = self._list_page(site, offset)
                total = int(page.get("TotalJobsCount") or 0)
                items = page["requisitionList"] or []
                for item in items:
                    yield from self._job(site, item)
                if not items:
                    break
                offset += len(items)
        self.listing_complete = True

    def _job(self, site: str, item: dict[str, Any]) -> Iterator[RawJob]:
        req_id = str(item.get("Id") or "")
        if not req_id:
            return
        self.mark_listed(req_id)
        if not self.location_id and not any(mentions_india(l) for l in self.locations(item)):
            return  # site spans countries without an India facet: skip non-India before any detail fetch
        if self.is_known_unchanged(req_id):
            return
        detail = None
        if self.take_detail_budget():
            try:
                detail = self._detail(site, req_id)
            except AccessBlockedError:
                raise
            except FetchError as exc:
                self.degrade(f"some job details could not be downloaded ({exc})")
        else:
            self.degrade("detail download budget used up; remaining details are fetched next run")
        yield self.to_raw_job(site, item, detail)
