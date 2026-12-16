"""Job search shared by the dashboard, exports and notifications.

`JobFilters` describes what to show; `search_jobs` turns it into one SQL query and returns plain rows
(`JobRow`), so callers never hold database sessions open. Text search is case-insensitive and matches
title, skills and description; several words must all appear (in any of those fields).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Sequence

from sqlalchemy import Select, String, and_, cast, func, or_, select
from sqlalchemy.orm import Session

from database.models import Company, Job

SORTS = {
    "newest discovered": (Job.first_discovered_at.desc(), Job.id.desc()),
    "newest posted": (Job.date_posted.desc().nulls_last(), Job.first_discovered_at.desc()),
    "recently changed": (Job.last_modified_at.desc(), Job.id.desc()),
    "company": (Company.name, Job.title),
    "title": (Job.title, Company.name),
}


@dataclass
class JobFilters:
    text: str = ""  # words that must all appear in title, skills or description
    companies: Sequence[str] = ()  # company keys
    categories: Sequence[str] = ()  # matches any of a job's categories
    experience_levels: Sequence[str] = ()
    cities: Sequence[str] = ()
    states: Sequence[str] = ()
    status: str = "active"  # "active" | "closed" | "all"
    remote_only: bool = False
    posted_from: date | None = None
    posted_to: date | None = None
    discovered_since: datetime | None = None
    changed_since: datetime | None = None
    exclude_baseline: bool = False  # only jobs found after each company's initial import
    include_duplicates: bool = True
    sort: str = "newest discovered"
    limit: int | None = None


@dataclass
class JobRow:
    id: int
    company_key: str
    company: str
    title: str
    source_job_id: str | None
    location: str | None
    city: str | None
    state: str | None
    country: str | None
    is_remote: bool | None
    experience_level: str | None
    min_experience_years: float | None
    max_experience_years: float | None
    job_category: str | None
    job_categories: list[str] = field(default_factory=list)
    required_skills: list[str] = field(default_factory=list)
    preferred_skills: list[str] = field(default_factory=list)
    education: str | None = None
    employment_type: str | None = None
    date_posted: date | None = None
    application_deadline: date | None = None
    first_discovered_at: datetime | None = None
    last_checked_at: datetime | None = None
    last_modified_at: datetime | None = None
    status: str = "active"
    closed_at: datetime | None = None
    apply_url: str | None = None
    baseline: bool = False
    duplicate_of_id: int | None = None
    detail_complete: bool = True
    description_text: str | None = None

    @property
    def experience_required(self) -> str:
        lo, hi = self.min_experience_years, self.max_experience_years
        if lo is None and hi is None:
            return ""
        fmt = lambda v: f"{v:g}"  # noqa: E731
        if hi is None:
            return f"{fmt(lo)}+ years"
        if lo is None:
            return f"up to {fmt(hi)} years"
        return f"{fmt(lo)}–{fmt(hi)} years"


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped.lower()}%"


def _text_condition(word: str):
    pattern = _like(word)
    return or_(
        func.lower(Job.title).like(pattern, escape="\\"),
        func.lower(func.coalesce(cast(Job.required_skills, String), "")).like(pattern, escape="\\"),
        func.lower(func.coalesce(cast(Job.preferred_skills, String), "")).like(pattern, escape="\\"),
        func.lower(func.coalesce(Job.description_text, "")).like(pattern, escape="\\"),
    )


def build_query(filters: JobFilters) -> Select:
    query = select(Job, Company.key, Company.name).join(Company, Company.id == Job.company_id)
    conditions: list[Any] = []
    if filters.status in ("active", "closed"):
        conditions.append(Job.status == filters.status)
    for word in filters.text.split():
        conditions.append(_text_condition(word))
    if filters.companies:
        conditions.append(Company.key.in_(list(filters.companies)))
    if filters.categories:
        # job_categories is a JSON list; match the quoted value inside it, or the primary category
        conditions.append(or_(
            Job.job_category.in_(list(filters.categories)),
            *[func.lower(cast(Job.job_categories, String)).like(_like(f'"{c}"'), escape="\\")
              for c in filters.categories],
        ))
    if filters.experience_levels:
        conditions.append(Job.experience_level.in_(list(filters.experience_levels)))
    if filters.cities:
        conditions.append(or_(
            Job.city.in_(list(filters.cities)),
            *[func.lower(cast(Job.cities, String)).like(_like(f'"{c}"'), escape="\\") for c in filters.cities],
        ))
    if filters.states:
        conditions.append(Job.state.in_(list(filters.states)))
    if filters.remote_only:
        conditions.append(Job.is_remote.is_(True))
    if filters.posted_from:
        conditions.append(Job.date_posted >= filters.posted_from)
    if filters.posted_to:
        conditions.append(Job.date_posted <= filters.posted_to)
    if filters.discovered_since:
        conditions.append(Job.first_discovered_at >= filters.discovered_since)
    if filters.changed_since:
        conditions.append(Job.last_modified_at >= filters.changed_since)
    if filters.exclude_baseline:
        conditions.append(Job.baseline.is_(False))
    if not filters.include_duplicates:
        conditions.append(Job.duplicate_of_id.is_(None))
    if conditions:
        query = query.where(and_(*conditions))
    query = query.order_by(*SORTS.get(filters.sort, SORTS["newest discovered"]))
    if filters.limit:
        query = query.limit(filters.limit)
    return query


def _row(job: Job, key: str, name: str) -> JobRow:
    return JobRow(
        id=job.id,
        company_key=key,
        company=name,
        title=job.title,
        source_job_id=job.source_job_id,
        location=job.location_raw,
        city=job.city,
        state=job.state,
        country=job.country,
        is_remote=job.is_remote,
        experience_level=job.experience_level,
        min_experience_years=job.min_experience_years,
        max_experience_years=job.max_experience_years,
        job_category=job.job_category,
        job_categories=list(job.job_categories or []),
        required_skills=list(job.required_skills or []),
        preferred_skills=list(job.preferred_skills or []),
        education=job.education,
        employment_type=job.employment_type,
        date_posted=job.date_posted,
        application_deadline=job.application_deadline,
        first_discovered_at=job.first_discovered_at,
        last_checked_at=job.last_checked_at,
        last_modified_at=job.last_modified_at,
        status=job.status,
        closed_at=job.closed_at,
        apply_url=job.apply_url or job.source_url,
        baseline=job.baseline,
        duplicate_of_id=job.duplicate_of_id,
        detail_complete=job.detail_complete,
        description_text=job.description_text,
    )


def search_jobs(session: Session, filters: JobFilters) -> list[JobRow]:
    return [_row(job, key, name) for job, key, name in session.execute(build_query(filters))]


def count_jobs(session: Session, filters: JobFilters) -> int:
    inner = build_query(JobFilters(**{**filters.__dict__, "limit": None})).order_by(None).subquery()
    return session.scalar(select(func.count()).select_from(inner)) or 0


def filter_options(session: Session) -> dict[str, Any]:
    """Distinct values present in active jobs, for filter widgets."""
    def distinct(column) -> list[str]:
        rows = session.scalars(select(column).where(Job.status == "active", column.is_not(None)).distinct())
        return sorted(v for v in rows if v)

    categories: set[str] = set()
    for values in session.scalars(select(Job.job_categories).where(Job.status == "active")):
        categories.update(values or [])
    companies = session.execute(select(Company.key, Company.name).order_by(Company.name)).all()
    return {
        "companies": [k for k, _ in companies],
        "company_names": {k: n for k, n in companies},
        "categories": sorted(categories),
        "experience_levels": distinct(Job.experience_level),
        "cities": distinct(Job.city),
        "states": distinct(Job.state),
    }
