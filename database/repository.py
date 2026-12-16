"""Reads and writes for the tracker. Everything that touches the database goes through here."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from companies.base_scraper import BaseScraper, ScrapeOutcome, ScrapeResult
from database.models import Company, Job, JobHistory, ScrapeLog
from engine.change_detector import detect_changes, summarize
from engine.duplicate_detector import is_probable_duplicate
from engine.job_normalizer import DERIVED_FIELDS, TRACKED_FIELDS, NormalizedJob, content_hash


@dataclass
class SaveStats:
    new: int = 0
    baseline_new: int = 0  # new records found during a company's initial import
    updated: int = 0  # a published value changed
    filled: int = 0  # a value we lacked arrived (e.g. details downloaded later)
    unchanged: int = 0
    reopened: int = 0
    still_listed: int = 0  # listed but not re-downloaded (known and unchanged)
    closed: int = 0
    missing: int = 0  # not in a complete listing, not yet closed
    duplicates_flagged: int = 0
    close_guard: str = ""  # why closing was skipped this run, if it was
    new_job_ids: list[int] = field(default_factory=list)
    updated_job_ids: list[int] = field(default_factory=list)
    change_kinds: dict[str, int] = field(default_factory=dict)


def _history_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


class JobRepository:
    def __init__(self, session: Session):
        self.session = session

    # Companies ------------------------------------------------------------------------

    def sync_companies(self, scrapers: dict[str, type[BaseScraper]]) -> None:
        """Create or refresh company rows from the registry. The user's `enabled` flag is kept."""
        existing = {c.key: c for c in self.session.scalars(select(Company))}
        for key, cls in scrapers.items():
            company = existing.get(key) or Company(key=key, enabled=True)
            company.name = cls.name
            company.category = cls.category.value
            company.careers_url = cls.careers_url
            company.platform = cls.platform or None
            company.source_url = cls.source_url or None
            company.integration_status = cls.status.value
            company.status_reason = cls.status_reason or None
            self.session.add(company)
        self.session.flush()

    def get_company(self, key: str) -> Company:
        company = self.session.scalar(select(Company).where(Company.key == key))
        if company is None:
            raise KeyError(f"company {key!r} is not in the database; run sync_companies first")
        return company

    def set_company_enabled(self, key: str, enabled: bool) -> None:
        self.get_company(key).enabled = enabled

    # Jobs -----------------------------------------------------------------------------

    def known_jobs(self, company: Company) -> dict[str, datetime | None]:
        """Source job ID -> source update time, for stored jobs whose details are complete.

        Jobs stored from listing data only are left out so their details get downloaded.
        """
        rows = self.session.execute(
            select(Job.source_job_id, Job.source_last_updated).where(
                Job.company_id == company.id, Job.source_job_id.is_not(None), Job.detail_complete.is_(True)
            )
        )
        return {job_id: updated for job_id, updated in rows}

    def save_jobs(
        self,
        company: Company,
        jobs: Iterable[NormalizedJob],
        listed_job_ids: Iterable[str] = (),
        log: ScrapeLog | None = None,
        now: datetime | None = None,
        listing_complete: bool = False,
        close_after_missed_runs: int = 2,
        max_close_fraction: float = 0.5,
    ) -> SaveStats:
        """Store one company's scrape results.

        * new jobs are created (flagged `baseline` during the company's initial import);
        * known jobs get their changes recorded (see engine.change_detector);
        * IDs the source still lists refresh `last_checked_at`;
        * if the listing was complete, active jobs missing from it count a missed run and are
          closed after `close_after_missed_runs`. If one run would close more than
          `max_close_fraction` of the company's active jobs, nothing is closed.
        """
        now = now or datetime.now(timezone.utc)
        stats = SaveStats()
        stored = {j.job_uid: j for j in self.session.scalars(select(Job).where(Job.company_id == company.id))}
        by_title: dict[str, list[Job]] = {}
        for job in stored.values():
            by_title.setdefault(job.title_normalized, []).append(job)
        seen_uids: set[str] = set()
        created: list[Job] = []
        updated: list[Job] = []
        duplicate_links: list[tuple[Job, Job]] = []

        for incoming in jobs:
            if incoming.job_uid in seen_uids:
                continue  # the same job listed twice in one run
            seen_uids.add(incoming.job_uid)
            existing = stored.get(incoming.job_uid)
            if existing is None:
                job = self._create(company, incoming, now)
                stored[job.job_uid] = job
                self._history(job, "created", log, now)
                twin = self._find_duplicate(job, by_title.get(job.title_normalized, []))
                if twin is not None:
                    duplicate_links.append((job, twin))
                by_title.setdefault(job.title_normalized, []).append(job)
                created.append(job)
                stats.new += 1
                stats.baseline_new += int(job.baseline)
            else:
                outcome, kinds = self._update(existing, incoming, log, now)
                if outcome == "updated":
                    stats.updated += 1
                    updated.append(existing)
                    for kind in kinds:
                        stats.change_kinds[kind] = stats.change_kinds.get(kind, 0) + 1
                elif outcome == "filled":
                    stats.filled += 1
                else:
                    stats.unchanged += 1
                if self._mark_seen(existing, log, now):
                    stats.reopened += 1

        # Jobs the source still lists but that we did not re-download.
        for job_id in listed_job_ids:
            uid = f"{company.key}:{job_id.strip()}"
            if uid in seen_uids or uid not in stored:
                continue
            seen_uids.add(uid)
            stats.still_listed += 1
            if self._mark_seen(stored[uid], log, now):
                stats.reopened += 1

        if listing_complete:
            self._close_missing(stored, seen_uids, log, now, close_after_missed_runs, max_close_fraction, stats)

        self.session.flush()  # assigns IDs to new jobs
        for job, twin in duplicate_links:
            job.duplicate_of_id = twin.duplicate_of_id or twin.id
            stats.duplicates_flagged += 1
        stats.new_job_ids = [j.id for j in created]
        stats.updated_job_ids = [j.id for j in updated]
        self.session.flush()
        return stats

    def _close_missing(self, stored: dict[str, Job], seen_uids: set[str], log: ScrapeLog | None,
                       now: datetime, close_after: int, max_fraction: float, stats: SaveStats) -> None:
        active = [j for j in stored.values() if j.status == "active"]
        missing = [j for j in active if j.job_uid not in seen_uids]
        if not missing:
            return
        if len(missing) > max(5, max_fraction * len(active)):
            stats.close_guard = (
                f"{len(missing)} of {len(active)} active jobs missing from the listing; "
                "treated as a source glitch, nothing closed"
            )
            return
        for job in missing:
            job.missed_runs += 1
            if job.missed_runs >= close_after:
                job.status = "closed"
                job.closed_at = now
                self._history(job, "closed", log, now, None, None, f"missing from {job.missed_runs} complete listings")
                stats.closed += 1
            else:
                stats.missing += 1

    @staticmethod
    def _find_duplicate(job: Job, candidates: list[Job]) -> Job | None:
        for other in candidates:
            if other is job or other.status != "active":
                continue
            if is_probable_duplicate(
                job.title_normalized, job.city, job.location_raw, job.description_text,
                other.title_normalized, other.city, other.location_raw, other.description_text,
            ):
                return other
        return None

    def _create(self, company: Company, data: NormalizedJob, now: datetime) -> Job:
        job = Job(
            company_id=company.id,
            job_uid=data.job_uid,
            source_job_id=data.source_job_id,
            title_normalized=data.title_normalized,
            cities=data.cities,
            description_raw=data.description_raw,
            posted_text=data.posted_text,
            source_url=data.source_url,
            source_last_updated=data.source_last_updated,
            detail_complete=data.detail_complete,
            content_hash=data.content_hash,
            extra=data.extra or None,
            first_discovered_at=now,
            last_checked_at=now,
            last_modified_at=now,
            status="active",
            missed_runs=0,
            baseline=not company.initial_import_done,
        )
        for name in TRACKED_FIELDS + DERIVED_FIELDS:
            setattr(job, name, getattr(data, name))
        self.session.add(job)
        return job

    def _update(self, job: Job, data: NormalizedJob, log: ScrapeLog | None, now: datetime) -> tuple[str, list[str]]:
        """Apply changed values. Returns ('updated' | 'filled' | 'unchanged', change kinds)."""
        if data.detail_complete or not job.detail_complete:
            # Classifications are ours, not the source's: refresh silently. Listing-only data
            # is too thin to reclassify a job whose details we already have.
            for name in DERIVED_FIELDS:
                setattr(job, name, getattr(data, name))
        if data.content_hash == job.content_hash and data.detail_complete <= job.detail_complete:
            job.posted_text = data.posted_text or job.posted_text
            job.source_last_updated = data.source_last_updated or job.source_last_updated
            return "unchanged", []

        changes = detect_changes({name: getattr(job, name) for name in TRACKED_FIELDS}, data)
        for change in changes:
            self._history(job, change.change_type, log, now, change.field, change.old, change.new)
            setattr(job, change.field, change.new)
            if change.field == "description_text":
                job.description_raw = data.description_raw

        if job.title == data.title:
            job.title_normalized = data.title_normalized
        job.cities = data.cities if data.cities is not None else job.cities
        job.posted_text = data.posted_text or job.posted_text
        job.source_url = data.source_url or job.source_url
        job.source_last_updated = data.source_last_updated or job.source_last_updated
        job.detail_complete = job.detail_complete or data.detail_complete
        if data.extra:
            job.extra = {**(job.extra or {}), **data.extra}
        job.content_hash = content_hash({name: getattr(job, name) for name in TRACKED_FIELDS})
        kinds = summarize(changes)
        if kinds:
            job.last_modified_at = now
            return "updated", kinds
        return ("filled" if changes else "unchanged"), []

    def _mark_seen(self, job: Job, log: ScrapeLog | None, now: datetime) -> bool:
        """Record that the source lists the job. Returns True if it had been closed."""
        job.last_checked_at = now
        job.missed_runs = 0
        if job.status == "closed":
            job.status = "active"
            job.closed_at = None
            self._history(job, "reopened", log, now)
            return True
        return False

    def _history(self, job: Job, change_type: str, log: ScrapeLog | None, now: datetime,
                 field: str | None = None, old: Any = None, new: Any = None) -> None:
        self.session.add(
            JobHistory(
                job=job,
                scrape_log_id=log.id if log is not None else None,
                changed_at=now,
                change_type=change_type,
                field=field,
                old_value=_history_value(old),
                new_value=_history_value(new),
            )
        )

    # Scrape logs ----------------------------------------------------------------------

    def start_log(self, company: Company, run_id: str | None, started_at: datetime) -> ScrapeLog:
        log = ScrapeLog(company_id=company.id, run_id=run_id, started_at=started_at, outcome="running")
        self.session.add(log)
        self.session.flush()
        return log

    def finish_log(self, company: Company, log: ScrapeLog, result: ScrapeResult, stats: SaveStats,
                   skipped: int = 0) -> None:
        log.finished_at = result.finished_at or datetime.now(timezone.utc)
        log.outcome = result.outcome.value
        log.message = result.message or None
        log.jobs_found = len(result.jobs)
        log.jobs_listed = len(result.listed_job_ids)
        log.jobs_new = stats.new
        log.jobs_updated = stats.updated
        log.jobs_closed = stats.closed
        if stats.close_guard:
            log.message = "; ".join(filter(None, [log.message, stats.close_guard]))
        log.jobs_skipped = skipped
        log.invalid_records = result.invalid_records
        log.requests_made = result.requests_made
        log.listing_complete = result.listing_complete

        company.last_scrape_at = log.finished_at
        company.last_outcome = result.outcome.value
        if result.outcome is ScrapeOutcome.SUCCESS and result.listing_complete:
            company.initial_import_done = True
        if result.outcome in (ScrapeOutcome.SUCCESS, ScrapeOutcome.PARTIAL):
            company.last_success_at = log.finished_at
            company.consecutive_failures = 0
        elif result.outcome in (ScrapeOutcome.FAILED, ScrapeOutcome.BLOCKED):
            company.consecutive_failures += 1
        self.session.flush()
