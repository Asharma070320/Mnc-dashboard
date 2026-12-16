"""Runs scrapers and stores their results: scrape -> normalize -> classify -> India filter -> save.

Network work happens outside database transactions. Each company gets:
* a short transaction to read what we already know and open a scrape log;
* the scrape itself;
* one transaction to save the results and close the log.

A failure in one company never stops the others.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import select

from companies.base_scraper import IntegrationStatus, ScrapeOutcome, ScrapeResult
from companies.registry import all_scrapers, get_scraper
from core.http_client import HttpClient
from database.db import Database
from database.models import Company, ScrapeLog
from database.repository import JobRepository, SaveStats
from engine.duplicate_detector import dedupe_batch
from engine.enrichment import classify, india_decision
from engine.job_normalizer import NormalizedJob, normalize

logger = logging.getLogger(__name__)

# Optional extra filter after the India filter; returns True to keep a job.
JobFilter = Callable[[NormalizedJob], bool]


@dataclass
class CompanyRunReport:
    company_key: str
    outcome: str
    found: int = 0
    new: int = 0
    updated: int = 0
    filled: int = 0
    still_listed: int = 0
    filtered_out: int = 0
    closed: int = 0
    missing: int = 0
    duplicates: int = 0
    baseline_new: int = 0
    requests: int = 0
    message: str = ""
    listing_complete: bool = False
    new_job_ids: list[int] = field(default_factory=list)  # ids of jobs created this run
    updated_job_ids: list[int] = field(default_factory=list)
    change_kinds: dict[str, int] = field(default_factory=dict)


class ScrapePipeline:
    def __init__(self, db: Database, http: HttpClient, job_filter: JobFilter | None = None, india_only: bool = True):
        self.db = db
        self.http = http
        self.job_filter = job_filter
        self.india_only = india_only

    def sync_companies(self) -> None:
        with self.db.session() as session:
            JobRepository(session).sync_companies(all_scrapers())

    def runnable_companies(self) -> list[str]:
        """Companies that are both enabled by the user and have an active integration."""
        with self.db.session() as session:
            rows = session.scalars(
                select(Company.key).where(
                    Company.enabled.is_(True), Company.integration_status == IntegrationStatus.ACTIVE.value
                )
            )
            return sorted(rows)

    def run_company(self, key: str, run_id: str | None = None, max_jobs: int | None = None) -> CompanyRunReport:
        scraper_cls = get_scraper(key)
        started = datetime.now(timezone.utc)

        with self.db.session() as session:
            repo = JobRepository(session)
            company = repo.get_company(key)
            known = repo.known_jobs(company)
            log_id = repo.start_log(company, run_id, started).id

        try:
            result = scraper_cls(self.http).run(max_jobs=max_jobs, known_jobs=known)
        except Exception as exc:  # run() already contains errors; this is a last resort
            logger.exception("scraper crashed", extra={"company": key})
            result = ScrapeResult(company_key=key, outcome=ScrapeOutcome.FAILED, message=f"crashed: {exc}")
            result.finished_at = datetime.now(timezone.utc)

        normalized: list[NormalizedJob] = []
        filtered_out = 0
        normalize_errors = 0
        for raw in result.jobs:
            try:
                job = classify(normalize(raw, key))
            except Exception:
                normalize_errors += 1
                logger.exception("could not normalize job", extra={"company": key, "job_id": raw.job_id})
                continue
            decision = india_decision(job)
            if self.india_only and not decision.include:
                filtered_out += 1
                continue
            job.india_reason = decision.reason
            if self.job_filter is not None and not self.job_filter(job):
                filtered_out += 1
                continue
            normalized.append(job)
        result.invalid_records += normalize_errors
        normalized, _ = dedupe_batch(normalized)

        with self.db.session() as session:
            repo = JobRepository(session)
            company = repo.get_company(key)
            log = session.get(ScrapeLog, log_id)
            settings = self.http.settings
            stats: SaveStats = repo.save_jobs(
                company,
                normalized,
                result.listed_job_ids,
                log=log,
                now=started,
                listing_complete=result.listing_complete,
                close_after_missed_runs=settings.close_after_missed_runs,
                max_close_fraction=settings.max_close_fraction,
            )
            repo.finish_log(company, log, result, stats, skipped=filtered_out)

        report = CompanyRunReport(
            company_key=key,
            outcome=result.outcome.value,
            found=len(result.jobs),
            new=stats.new,
            updated=stats.updated,
            filled=stats.filled,
            still_listed=stats.still_listed,
            filtered_out=filtered_out,
            closed=stats.closed,
            missing=stats.missing,
            duplicates=stats.duplicates_flagged,
            baseline_new=stats.baseline_new,
            requests=result.requests_made,
            message="; ".join(filter(None, [result.message, stats.close_guard])),
            listing_complete=result.listing_complete,
            new_job_ids=stats.new_job_ids,
            updated_job_ids=stats.updated_job_ids,
            change_kinds=stats.change_kinds,
        )
        logger.info(
            "company stored",
            extra={k: v for k, v in report.__dict__.items() if k not in ("new_job_ids", "updated_job_ids")},
        )
        return report

    def run_all(self, keys: list[str] | None = None, max_jobs: int | None = None) -> list[CompanyRunReport]:
        self.sync_companies()
        keys = keys or self.runnable_companies()
        run_id = uuid.uuid4().hex[:12]
        reports = []
        for key in keys:
            try:
                reports.append(self.run_company(key, run_id=run_id, max_jobs=max_jobs))
            except Exception as exc:  # e.g. database error for one company
                logger.exception("company run failed", extra={"company": key})
                reports.append(CompanyRunReport(company_key=key, outcome="failed", message=str(exc)))
        return reports
