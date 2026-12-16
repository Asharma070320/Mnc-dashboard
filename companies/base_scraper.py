"""The interface every company integration implements.

A scraper only *collects* what the source publishes and maps it onto `RawJob`. It does not
guess missing values, filter to India, classify experience or deduplicate: those are engine
steps (Phases 4-6) so every company is treated the same way.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, ClassVar, Iterator, Mapping

from core.exceptions import AccessBlockedError, ParseError, RobotsDisallowedError, ScraperError
from core.http_client import HttpClient

logger = logging.getLogger(__name__)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class CompanyCategory(str, Enum):
    IT_SERVICES = "IT Services"
    CONSULTING = "Consulting"
    PRODUCT = "Product / Technology"


class IntegrationStatus(str, Enum):
    ACTIVE = "active"  # implemented and verified against the live source
    PLANNED = "planned"  # a permitted source was verified in Phase 1; scraper not built yet
    PENDING = "pending_investigation"  # reachable, but no usable listing source confirmed yet
    UNAVAILABLE = "unavailable"  # source blocks automated access or no longer exists


class ScrapeOutcome(str, Enum):
    SUCCESS = "success"
    PARTIAL = "partial"  # some jobs collected before an error stopped the run
    BLOCKED = "blocked"  # robots.txt disallowed it or the site refused access
    FAILED = "failed"
    SKIPPED = "skipped"  # integration not active


@dataclass
class RawJob:
    """One listing exactly as the source describes it. Unknown fields stay None."""

    company: str
    title: str
    job_id: str | None = None
    location: str | None = None  # the source's own location text, unparsed
    city: str | None = None
    state: str | None = None
    country: str | None = None
    description: str | None = None  # original description (HTML or text), kept verbatim
    required_skills: list[str] | None = None
    preferred_skills: list[str] | None = None
    min_experience_years: float | None = None
    max_experience_years: float | None = None
    education: str | None = None
    employment_type: str | None = None
    date_posted: date | None = None
    posted_text: str | None = None  # e.g. "Posted 3 Days Ago" when no exact date is published
    application_deadline: date | None = None
    apply_url: str | None = None
    source_url: str | None = None
    last_updated: datetime | None = None
    remote: bool | None = None
    extra: dict[str, Any] = field(default_factory=dict)  # source-specific fields worth keeping

    def validation_errors(self) -> list[str]:
        errors = []
        if not (self.company or "").strip():
            errors.append("missing company")
        if not (self.title or "").strip():
            errors.append("missing title")
        if not (self.job_id or self.apply_url or self.source_url):
            errors.append("missing job_id and url (cannot identify the job)")
        return errors


@dataclass
class ScrapeResult:
    company_key: str
    outcome: ScrapeOutcome
    jobs: list[RawJob] = field(default_factory=list)
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    requests_made: int = 0
    invalid_records: int = 0
    message: str = ""
    # Every job ID the source currently lists (including known jobs we did not re-download).
    listed_job_ids: set[str] = field(default_factory=set)
    # True only when the scraper enumerated the source's entire listing. Change detection may
    # mark jobs as closed only for complete listings.
    listing_complete: bool = False

    @property
    def duration_seconds(self) -> float | None:
        if self.finished_at is None:
            return None
        return (self.finished_at - self.started_at).total_seconds()


class BaseScraper(ABC):
    """Subclass this once per company. Class attributes describe the integration."""

    key: ClassVar[str]  # stable identifier, e.g. "accenture"
    name: ClassVar[str]  # display name
    category: ClassVar[CompanyCategory]
    careers_url: ClassVar[str]  # public careers page for people
    platform: ClassVar[str] = ""  # e.g. "Workday", "Oracle Recruiting Cloud"
    source_url: ClassVar[str] = ""  # the endpoint or feed the scraper reads
    status: ClassVar[IntegrationStatus] = IntegrationStatus.ACTIVE
    status_reason: ClassVar[str] = ""

    def __init__(self, http: HttpClient):
        self.http = http
        self.log = logging.LoggerAdapter(logger, {"company": self.key})
        self.known_jobs: Mapping[str, datetime | None] = {}
        self.listed_job_ids: set[str] = set()
        self.listing_complete = False
        self.detail_budget = http.settings.max_detail_fetches_per_company
        self._notes: list[str] = []

    @abstractmethod
    def fetch_jobs(self) -> Iterator[RawJob]:
        """Yield every listing the source publishes (the engine filters to India later).

        Implementations should:
        * request India-only results from the source when it supports that, and paginate;
        * call `mark_listed(job_id)` for every listing seen and set `listing_complete = True`
          after enumerating the whole listing;
        * skip re-downloading details for jobs where `is_known_unchanged()` is True;
        * call `degrade()` when some data could not be collected but the run can continue;
        * raise `ParseError` if a response's structure changed.
        """

    # Helpers for implementations ------------------------------------------------------

    def mark_listed(self, job_id: str) -> None:
        self.listed_job_ids.add(job_id)

    def is_known_unchanged(self, job_id: str, source_updated: datetime | None = None) -> bool:
        """True when the job is already stored and the source does not report a newer update."""
        if job_id not in self.known_jobs:
            return False
        stored = self.known_jobs[job_id]
        if source_updated is None or stored is None:
            return True
        return _as_utc(source_updated) <= _as_utc(stored)

    def take_detail_budget(self) -> bool:
        """Consume one detail fetch from this run's budget; False once it is used up."""
        if self.detail_budget <= 0:
            return False
        self.detail_budget -= 1
        return True

    def degrade(self, note: str) -> None:
        """Record that the run is incomplete (the outcome becomes PARTIAL)."""
        if note not in self._notes:
            self._notes.append(note)
            self.log.warning("run degraded", extra={"note": note})

    # Running --------------------------------------------------------------------------

    def run(
        self,
        max_jobs: int | None = None,
        known_jobs: Mapping[str, datetime | None] | None = None,
    ) -> ScrapeResult:
        """Collect jobs, turning every failure into a recorded outcome instead of an exception.

        `known_jobs` maps job IDs already stored to their last source update time, so
        scrapers can skip downloading details that have not changed.
        """
        self.known_jobs = known_jobs or {}
        self.listed_job_ids = set()
        self.listing_complete = False
        self.detail_budget = self.http.settings.max_detail_fetches_per_company
        self._notes = []
        result = ScrapeResult(company_key=self.key, outcome=ScrapeOutcome.SUCCESS)
        if self.status is not IntegrationStatus.ACTIVE:
            result.outcome = ScrapeOutcome.SKIPPED
            result.message = f"{self.status.value}: {self.status_reason}".strip(": ")
            result.finished_at = datetime.now(timezone.utc)
            return result

        requests_before = self.http.request_count
        started = time.monotonic()
        try:
            for job in self.fetch_jobs():
                errors = job.validation_errors()
                if errors:
                    result.invalid_records += 1
                    self.log.warning("dropping invalid record", extra={"errors": errors, "title": job.title})
                    continue
                result.jobs.append(job)
                if max_jobs is not None and len(result.jobs) >= max_jobs:
                    break
        except (AccessBlockedError, RobotsDisallowedError) as exc:
            result.outcome = ScrapeOutcome.BLOCKED
            result.message = str(exc)
        except ParseError as exc:
            result.outcome = ScrapeOutcome.PARTIAL if result.jobs else ScrapeOutcome.FAILED
            result.message = f"source structure changed? {exc}"
        except ScraperError as exc:
            result.outcome = ScrapeOutcome.PARTIAL if result.jobs else ScrapeOutcome.FAILED
            result.message = str(exc)
        except Exception as exc:  # a bug in one scraper must not stop the others
            self.log.exception("unexpected scraper error")
            result.outcome = ScrapeOutcome.PARTIAL if result.jobs else ScrapeOutcome.FAILED
            result.message = f"unexpected error: {type(exc).__name__}: {exc}"

        if self._notes:
            if result.outcome is ScrapeOutcome.SUCCESS:
                result.outcome = ScrapeOutcome.PARTIAL
            result.message = "; ".join(filter(None, [result.message, *self._notes]))
        stopped_early = max_jobs is not None and len(result.jobs) >= max_jobs
        result.listed_job_ids = set(self.listed_job_ids)
        result.listing_complete = (
            self.listing_complete and not stopped_early and result.outcome is not ScrapeOutcome.FAILED
        )
        result.requests_made = self.http.request_count - requests_before
        result.finished_at = datetime.now(timezone.utc)
        self.log.info(
            "scrape finished",
            extra={
                "outcome": result.outcome.value,
                "jobs": len(result.jobs),
                "invalid": result.invalid_records,
                "requests": result.requests_made,
                "seconds": round(time.monotonic() - started, 1),
                "detail": result.message,
            },
        )
        return result


class StatusOnlyScraper(BaseScraper):
    """A company that is tracked but has no working integration (planned, pending or unavailable).

    It never fetches anything and never reports jobs; `run()` returns SKIPPED with the reason,
    so the dashboard can show the company's real status.
    """

    status: ClassVar[IntegrationStatus] = IntegrationStatus.PLANNED

    def fetch_jobs(self) -> Iterator[RawJob]:
        return iter(())
