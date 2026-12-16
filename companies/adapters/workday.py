"""Adapter for Workday career sites (the public `wday/cxs` JSON API their own pages use).

Listing:  POST https://{host}/wday/cxs/{tenant}/{site}/jobs   {"limit", "offset", "searchText", "appliedFacets"}
Detail:   GET  https://{host}/wday/cxs/{tenant}/{site}{externalPath}

India-only: the first listing call returns facets. We apply a country facet whose value is
"India" when the tenant has one, otherwise every location facet value that names India or an
Indian city. Workday caps `total` at 2,000, so if a combined query hits the cap we query each
location separately.

Workday sits behind Cloudflare bot management, which challenges clients that request too fast.
We use a slow per-host pace, and if a challenge appears during detail downloads we keep the
listing data already collected and stop downloading details for this run.
"""

from __future__ import annotations

import re
from typing import Any, ClassVar, Iterator

from companies.adapters.parsing import clean, html_to_text, parse_date, parse_relative_posted
from companies.base_scraper import BaseScraper, RawJob
from core.exceptions import AccessBlockedError, FetchError, ParseError
from engine.india_locations import mentions_india

PAGE_SIZE = 20  # Workday's maximum
TOTAL_CAP = 2000
_JOB_ID_RE = re.compile(r"_([^_/]+)$")


class WorkdayScraper(BaseScraper):
    """Subclass and set `workday_host`, `tenant` and `site` (plus the usual company metadata)."""

    platform = "Workday"
    workday_host: ClassVar[str]
    tenant: ClassVar[str]
    site: ClassVar[str]
    request_interval: ClassVar[float] = 8.0  # seconds between requests to this Workday host

    # URLs -----------------------------------------------------------------------------

    @property
    def api_base(self) -> str:
        return f"https://{self.workday_host}/wday/cxs/{self.tenant}/{self.site}"

    def public_url(self, external_path: str) -> str:
        return f"https://{self.workday_host}/en-US/{self.site}{external_path}"

    # Listing --------------------------------------------------------------------------

    def _list_page(self, offset: int, applied: dict[str, list[str]]) -> dict[str, Any]:
        data = self.http.post_json(
            f"{self.api_base}/jobs",
            json={"limit": PAGE_SIZE, "offset": offset, "searchText": "", "appliedFacets": applied},
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        if not isinstance(data, dict) or "jobPostings" not in data:
            raise ParseError(f"{self.key}: Workday listing has no 'jobPostings'")
        return data

    @staticmethod
    def india_facets(facets: list[dict[str, Any]]) -> dict[str, list[str]]:
        """Pick the facet filter that restricts results to India.

        Returns {facetParameter: [ids]}: a country facet set to India if present, else all
        location facet values naming India or an Indian city.
        """
        country: dict[str, list[str]] = {}
        locations: dict[str, list[str]] = {}

        def walk(facet_list: list[dict[str, Any]]) -> None:
            for facet in facet_list:
                param = facet.get("facetParameter", "")
                for value in facet.get("values", []) or []:
                    if "values" in value:  # nested facet group
                        walk([value])
                        continue
                    descriptor = value.get("descriptor") or ""
                    if "country" in param.lower():
                        if descriptor.strip().lower() == "india":
                            country.setdefault(param, []).append(value["id"])
                    elif "location" in param.lower() and mentions_india(descriptor):
                        locations.setdefault(param, []).append(value["id"])

        walk(facets)
        return country or locations

    def _iterate_postings(self) -> Iterator[dict[str, Any]]:
        first = self._list_page(0, {})
        applied = self.india_facets(first.get("facets", []))
        if not applied:
            self.log.warning("no India facet found; tenant lists no India jobs right now")
            self.listing_complete = True
            return

        # Build the queries: one combined query, split per location value if it hits the cap.
        queries: list[dict[str, list[str]]] = [applied]
        combined = self._list_page(0, applied)
        combined_total = combined.get("total") or 0
        param, ids = next(iter(applied.items()))
        if combined_total >= TOTAL_CAP and len(ids) > 1:
            queries = [{param: [value_id]} for value_id in ids]
            combined = None

        seen_paths: set[str] = set()
        complete = True
        for query in queries:
            page = combined if (combined is not None and query is applied) else self._list_page(0, query)
            total = page.get("total") or 0  # Workday only reports total on the first page
            if total >= TOTAL_CAP:
                complete = False
                self.degrade(f"Workday result cap reached for {query}; some listings may be missing")
            offset = 0
            while True:
                postings = page.get("jobPostings") or []
                for posting in postings:
                    path = posting.get("externalPath")
                    if path and path not in seen_paths:
                        seen_paths.add(path)
                        yield posting
                offset += PAGE_SIZE
                if not postings or offset >= total:
                    break
                page = self._list_page(offset, query)
        self.listing_complete = complete

    # Mapping --------------------------------------------------------------------------

    def job_id_for(self, posting: dict[str, Any]) -> str:
        path = posting.get("externalPath") or ""
        match = _JOB_ID_RE.search(path)
        if match:
            return match.group(1)
        bullets = posting.get("bulletFields") or []
        if bullets:
            return str(bullets[0])
        raise ParseError(f"{self.key}: cannot find a job ID in posting {path!r}")

    def from_listing(self, posting: dict[str, Any], job_id: str) -> RawJob:
        path = posting["externalPath"]
        posted_text = clean(posting.get("postedOn"))
        location = clean(posting.get("locationsText"))
        if location is None:
            bullets = posting.get("bulletFields") or []
            location = clean(bullets[1]) if len(bullets) > 1 else None
        return RawJob(
            company=self.name,
            title=clean(posting.get("title")) or "",
            job_id=job_id,
            location=location,
            posted_text=posted_text,
            date_posted=parse_relative_posted(posted_text),
            apply_url=self.public_url(path),
            source_url=self.public_url(path),
            extra={"externalPath": path, "bulletFields": posting.get("bulletFields"), "detail_fetched": False},
        )

    def apply_detail(self, job: RawJob, detail: dict[str, Any]) -> RawJob:
        info = detail.get("jobPostingInfo")
        if not isinstance(info, dict):
            raise ParseError(f"{self.key}: Workday detail has no 'jobPostingInfo'")
        locations = [clean(info.get("location"))] + [clean(x) for x in info.get("additionalLocations") or []]
        locations = [loc for loc in locations if loc]
        description_html = info.get("jobDescription")
        job.title = clean(info.get("title")) or job.title
        job.location = "; ".join(locations) or job.location
        job.country = clean((info.get("country") or {}).get("descriptor"))
        job.description = description_html
        job.employment_type = clean(info.get("timeType"))
        job.date_posted = parse_date(info.get("startDate")) or job.date_posted
        job.application_deadline = parse_date(info.get("endDate"))
        job.apply_url = clean(info.get("externalUrl")) or job.apply_url
        remote_type = clean(info.get("remoteType"))
        if remote_type:
            job.remote = "remote" in remote_type.lower() and "hybrid" not in remote_type.lower()
        job.extra.update(
            {
                "detail_fetched": True,
                "jobReqId": clean(info.get("jobReqId")),
                "remoteType": remote_type,
                "description_text": html_to_text(description_html),
            }
        )
        return job

    # Main loop ------------------------------------------------------------------------

    def fetch_jobs(self) -> Iterator[RawJob]:
        self.http.set_host_interval(self.workday_host, self.request_interval)
        postings = list(self._iterate_postings())  # list first: listing data survives a later block
        details_blocked = False
        for posting in postings:
            job_id = self.job_id_for(posting)
            self.mark_listed(job_id)
            job = self.from_listing(posting, job_id)
            if self.is_known_unchanged(job_id):
                continue  # still listed; nothing new to download
            if not details_blocked and self.take_detail_budget():
                try:
                    detail = self.http.get_json(
                        f"{self.api_base}{posting['externalPath']}", headers={"Accept": "application/json"}
                    )
                    job = self.apply_detail(job, detail)
                except AccessBlockedError as exc:
                    details_blocked = True
                    self.degrade(f"job details stopped (site blocked further requests: {exc.reason}); listing data kept")
                except FetchError as exc:
                    self.degrade(f"some job details could not be downloaded ({exc})")
            elif not details_blocked:
                self.degrade("detail download budget used up; remaining details next run")
            yield job
