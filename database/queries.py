"""Read-side queries for new, recently posted, changed and closed jobs (used by CLI, dashboard, alerts).

Date semantics:
* `date_posted`: the posting date the company publishes (may be missing).
* `first_discovered_at`: when this tracker first saw the job.
* `last_checked_at`: the last run whose listing included it.
* `last_modified_at`: the last time a published value changed.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from database.models import Company, Job, JobHistory
from engine.change_detector import CHANGE_KIND


def _with_company(query: Select, company_keys: list[str] | None) -> Select:
    if company_keys:
        query = query.join(Company, Company.id == Job.company_id).where(Company.key.in_(company_keys))
    return query


def new_jobs(
    session: Session,
    since: datetime,
    include_baseline: bool = False,
    include_duplicates: bool = False,
    company_keys: list[str] | None = None,
) -> list[Job]:
    """Jobs first discovered since `since`. Initial-import jobs and probable duplicates are excluded by default."""
    query = select(Job).where(Job.status == "active", Job.first_discovered_at >= since)
    if not include_baseline:
        query = query.where(Job.baseline.is_(False))
    if not include_duplicates:
        query = query.where(Job.duplicate_of_id.is_(None))
    query = _with_company(query, company_keys)
    return list(session.scalars(query.order_by(Job.first_discovered_at.desc(), Job.id.desc())))


def recently_posted(session: Session, days: int, today: date | None = None) -> list[Job]:
    """Active jobs whose published posting date is within the last `days` days."""
    today = today or datetime.now(timezone.utc).date()
    query = select(Job).where(Job.status == "active", Job.date_posted >= today - timedelta(days=days))
    return list(session.scalars(query.order_by(Job.date_posted.desc(), Job.id.desc())))


def changed_jobs(session: Session, since: datetime, kinds: list[str] | None = None) -> list[tuple[Job, list[JobHistory]]]:
    """Jobs with real (updated) changes since `since`, optionally only of the given kinds
    ("description", "location", "experience", "title", "deadline", "other")."""
    query = select(JobHistory).where(JobHistory.change_type == "updated", JobHistory.changed_at >= since)
    if kinds:
        fields = [f for f, k in CHANGE_KIND.items() if k in kinds]
        if "other" in kinds:
            query = query.where((JobHistory.field.in_(fields)) | (JobHistory.field.not_in(list(CHANGE_KIND))))
        else:
            query = query.where(JobHistory.field.in_(fields))
    grouped: dict[int, list[JobHistory]] = {}
    for entry in session.scalars(query.order_by(JobHistory.changed_at.desc())):
        grouped.setdefault(entry.job_id, []).append(entry)
    jobs = {j.id: j for j in session.scalars(select(Job).where(Job.id.in_(list(grouped))))}
    return [(jobs[job_id], entries) for job_id, entries in grouped.items() if job_id in jobs]


def closed_jobs(session: Session, since: datetime) -> list[Job]:
    query = select(Job).where(Job.status == "closed", Job.closed_at >= since)
    return list(session.scalars(query.order_by(Job.closed_at.desc())))


def job_timeline(session: Session, job_id: int) -> list[JobHistory]:
    return list(session.scalars(select(JobHistory).where(JobHistory.job_id == job_id).order_by(JobHistory.changed_at, JobHistory.id)))
