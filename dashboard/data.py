"""Read/write helpers for the dashboard. Everything returns plain Python data (no open sessions)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from config.settings import get_settings
from database.db import Database, open_database
from database.models import Company, Job, ScrapeLog
from database.repository import JobRepository
from database import queries
from database.search import JobFilters, JobRow, filter_options, search_jobs
from scheduler.runner import _pid_alive, read_status

IST = timezone(timedelta(hours=5, minutes=30), "IST")  # India has no daylight saving time


def ist(value: datetime | None, fmt: str = "%d %b %Y, %H:%M") -> str:
    if value is None:
        return "—"
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(IST).strftime(fmt) + " IST"


def ist_iso(value: str | None) -> str:
    if not value:
        return "—"
    try:
        return ist(datetime.fromisoformat(value))
    except ValueError:
        return value


def open_db(database_url: str | None = None) -> Database:
    db = open_database(database_url or get_settings().database_url)
    from companies.registry import all_scrapers

    with db.session() as session:
        JobRepository(session).sync_companies(all_scrapers())
    return db


def scheduler_status() -> dict[str, Any]:
    """The scheduler's status file, with `running` checked against the live process."""
    status = read_status(Path(get_settings().data_dir) / "scheduler_status.json")
    status["running"] = status.get("scheduler") == "running" and _pid_alive(int(status.get("scheduler_pid") or -1))
    return status


def overview(db: Database, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    with db.session() as s:
        active = select(Job).where(Job.status == "active").subquery()
        total = s.scalar(select(func.count()).select_from(active)) or 0
        by_company = dict(s.execute(
            select(Company.name, func.count(Job.id)).join(Job).where(Job.status == "active").group_by(Company.name)
        ).all())
        by_level = dict(s.execute(
            select(Job.experience_level, func.count()).where(Job.status == "active").group_by(Job.experience_level)
        ).all())
        by_city = dict(s.execute(
            select(Job.city, func.count()).where(Job.status == "active", Job.city.is_not(None))
            .group_by(Job.city).order_by(func.count().desc()).limit(15)
        ).all())
        categories: Counter[str] = Counter()
        for primary in s.scalars(select(Job.job_category).where(Job.status == "active")):
            categories[primary or "Uncategorized"] += 1
        new_24h = len(queries.new_jobs(s, now - timedelta(hours=24)))
        changed_24h = len(queries.changed_jobs(s, now - timedelta(hours=24)))
        closed_7d = len(queries.closed_jobs(s, now - timedelta(days=7)))
        companies = s.execute(select(Company).order_by(Company.name)).scalars().all()
        company_rows = [
            {
                "Company": c.name,
                "Integration": c.integration_status,
                "Enabled": c.enabled,
                "Last run": c.last_outcome or "—",
                "Last run at": ist(c.last_scrape_at),
                "Last success": ist(c.last_success_at),
                "Failures in a row": c.consecutive_failures,
                "Active jobs": by_company.get(c.name, 0),
            }
            for c in companies
        ]
    return {
        "total": total,
        "new_24h": new_24h,
        "changed_24h": changed_24h,
        "closed_7d": closed_7d,
        "by_company": by_company,
        "by_level": {k or "Not classified": v for k, v in by_level.items()},
        "by_city": by_city,
        "by_category": dict(categories.most_common(15)),
        "companies": company_rows,
        "active_integrations": sum(1 for c in company_rows if c["Integration"] == "active"),
        "healthy": sum(1 for c in company_rows if c["Integration"] == "active" and c["Last run"] == "success"),
    }


def options(db: Database) -> dict[str, Any]:
    with db.session() as s:
        return filter_options(s)


def find_jobs(db: Database, filters: JobFilters) -> list[JobRow]:
    with db.session() as s:
        return search_jobs(s, filters)


def data_version(db: Database) -> tuple:
    """Changes whenever jobs are added, changed, closed or re-checked (used as a cache key)."""
    with db.session() as s:
        return tuple(s.execute(select(func.count(Job.id), func.max(Job.last_checked_at),
                                      func.max(Job.last_modified_at), func.max(Job.closed_at))).one())


def resume_candidates(db: Database) -> tuple[list[JobRow], dict[int, list[str]]]:
    """Active, non-duplicate jobs and the skills each one asks for (slow: cache the result)."""
    from engine.resume_match import job_skills

    jobs = find_jobs(db, JobFilters(include_duplicates=False, limit=None))
    return jobs, {job.id: job_skills(job) for job in jobs}


def job_history(db: Database, job_id: int) -> list[dict[str, Any]]:
    with db.session() as s:
        return [
            {"When": ist(h.changed_at), "Change": h.change_type, "Field": h.field or "",
             "Old": (h.old_value or "")[:200], "New": (h.new_value or "")[:200]}
            for h in queries.job_timeline(s, job_id)
        ]


def changes(db: Database, since: datetime, kinds: list[str] | None = None) -> list[dict[str, Any]]:
    rows = []
    with db.session() as s:
        names = dict(s.execute(select(Company.id, Company.name)).all())
        for job, entries in queries.changed_jobs(s, since, kinds or None):
            rows.append({
                "id": job.id,
                "Company": names.get(job.company_id, "?"),
                "Job Title": job.title,
                "City": job.city,
                "Changed": ", ".join(sorted({e.field for e in entries if e.field})),
                "Details": "; ".join(f"{e.field}: {(e.old_value or '—')[:60]} → {(e.new_value or '—')[:60]}"
                                     for e in entries if e.field != "description_text"),
                "When": ist(entries[0].changed_at),
                "Apply": job.apply_url or job.source_url,
            })
    return rows


def closed(db: Database, since: datetime) -> list[dict[str, Any]]:
    with db.session() as s:
        names = dict(s.execute(select(Company.id, Company.name)).all())
        return [{"Company": names.get(j.company_id, "?"), "Job Title": j.title, "City": j.city,
                 "Closed": ist(j.closed_at), "First seen": ist(j.first_discovered_at),
                 "Link": j.apply_url or j.source_url}
                for j in queries.closed_jobs(s, since)]


def companies(db: Database) -> list[dict[str, Any]]:
    with db.session() as s:
        counts = dict(s.execute(select(Job.company_id, func.count()).where(Job.status == "active")
                                .group_by(Job.company_id)).all())
        return [
            {"key": c.key, "Company": c.name, "Type": c.category, "Integration": c.integration_status,
             "Enabled": c.enabled, "Platform": c.platform or "", "Active jobs": counts.get(c.id, 0),
             "Last run": c.last_outcome or "—", "Last success": ist(c.last_success_at),
             "Failures in a row": c.consecutive_failures,
             "Initial import done": c.initial_import_done, "Why / notes": c.status_reason or "",
             "Careers page": c.careers_url}
            for c in s.scalars(select(Company).order_by(Company.name))
        ]


def set_enabled(db: Database, changes_by_key: dict[str, bool]) -> None:
    with db.session() as s:
        repo = JobRepository(s)
        for key, enabled in changes_by_key.items():
            repo.set_company_enabled(key, enabled)


def recent_runs(db: Database, limit: int = 50) -> list[dict[str, Any]]:
    with db.session() as s:
        rows = s.execute(select(ScrapeLog, Company.name).join(Company).order_by(ScrapeLog.id.desc()).limit(limit)).all()
        return [{"Company": name, "Started": ist(log.started_at), "Outcome": log.outcome,
                 "Found": log.jobs_found, "New": log.jobs_new, "Updated": log.jobs_updated,
                 "Closed": log.jobs_closed, "Requests": log.requests_made, "Message": (log.message or "")[:200]}
                for log, name in rows]
