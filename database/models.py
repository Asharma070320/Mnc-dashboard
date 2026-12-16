"""SQLAlchemy models. Schema changes must also get a migration in database/migrations/."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Stores naive UTC in SQLite and always returns timezone-aware UTC datetimes."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        return None if value is None else value.replace(tzinfo=timezone.utc)


class Base(DeclarativeBase):
    pass


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    careers_url: Mapped[str | None] = mapped_column(String(500))
    platform: Mapped[str | None] = mapped_column(String(100))
    source_url: Mapped[str | None] = mapped_column(String(500))
    integration_status: Mapped[str] = mapped_column(String(32), nullable=False)
    status_reason: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)  # user toggle
    last_scrape_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_outcome: Mapped[str | None] = mapped_column(String(16))
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # False until a run has seen the company's complete listing. Jobs found before then are the
    # initial import ("baseline"), not new postings, so they don't trigger new-job alerts.
    initial_import_done: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow, nullable=False)

    jobs: Mapped[list["Job"]] = relationship(back_populates="company")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)
    # company key + source job ID, or "h:<hash>" of company/title/location/url when no ID exists
    job_uid: Mapped[str] = mapped_column(String(300), unique=True, nullable=False)
    source_job_id: Mapped[str | None] = mapped_column(String(200))

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    title_normalized: Mapped[str] = mapped_column(String(500), nullable=False)

    location_raw: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(100))  # primary city (canonical name)
    cities: Mapped[list[str] | None] = mapped_column(JSON)  # every Indian city named
    state: Mapped[str | None] = mapped_column(String(100))
    country: Mapped[str | None] = mapped_column(String(100))
    is_remote: Mapped[bool | None] = mapped_column(Boolean)

    description_raw: Mapped[str | None] = mapped_column(Text)  # original, verbatim
    description_text: Mapped[str | None] = mapped_column(Text)  # plain text derived from it

    required_skills: Mapped[list[str] | None] = mapped_column(JSON)
    preferred_skills: Mapped[list[str] | None] = mapped_column(JSON)
    min_experience_years: Mapped[float | None] = mapped_column(Float)
    max_experience_years: Mapped[float | None] = mapped_column(Float)
    experience_level: Mapped[str | None] = mapped_column(String(32))  # Phase 5 classifier
    job_category: Mapped[str | None] = mapped_column(String(64))  # primary category
    job_categories: Mapped[list[str] | None] = mapped_column(JSON)  # every matching category
    experience_source: Mapped[str | None] = mapped_column(String(16))  # "source" | "description"
    india_reason: Mapped[str | None] = mapped_column(String(200))  # why the India filter kept it
    education: Mapped[str | None] = mapped_column(Text)
    employment_type: Mapped[str | None] = mapped_column(String(100))

    date_posted: Mapped[date | None] = mapped_column(Date)  # as published by the company
    posted_text: Mapped[str | None] = mapped_column(String(100))
    application_deadline: Mapped[date | None] = mapped_column(Date)
    apply_url: Mapped[str | None] = mapped_column(String(1000))
    source_url: Mapped[str | None] = mapped_column(String(1000))
    source_last_updated: Mapped[datetime | None] = mapped_column(UTCDateTime)  # as published

    first_discovered_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    last_checked_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    last_modified_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)  # active | closed
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Consecutive complete listings that no longer included this job (closed at the threshold).
    missed_runs: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    baseline: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # found during initial import
    duplicate_of_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))

    detail_complete: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    company: Mapped[Company] = relationship(back_populates="jobs")
    history: Mapped[list["JobHistory"]] = relationship(back_populates="job", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_jobs_company", "company_id"),
        Index("ix_jobs_source_job_id", "source_job_id"),
        Index("ix_jobs_title", "title_normalized"),
        Index("ix_jobs_city", "city"),
        Index("ix_jobs_state", "state"),
        Index("ix_jobs_date_posted", "date_posted"),
        Index("ix_jobs_experience_level", "experience_level"),
        Index("ix_jobs_category", "job_category"),
        Index("ix_jobs_status", "status"),
        Index("ix_jobs_first_discovered", "first_discovered_at"),
    )


class JobHistory(Base):
    __tablename__ = "job_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False)
    scrape_log_id: Mapped[int | None] = mapped_column(ForeignKey("scrape_logs.id", ondelete="SET NULL"))
    changed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    # created | updated | filled (a missing value arrived) | closed | reopened
    change_type: Mapped[str] = mapped_column(String(16), nullable=False)
    field: Mapped[str | None] = mapped_column(String(64))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)

    job: Mapped[Job] = relationship(back_populates="history")

    __table_args__ = (Index("ix_job_history_job", "job_id"), Index("ix_job_history_changed_at", "changed_at"))


class ScrapeLog(Base):
    __tablename__ = "scrape_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(64))  # groups the companies of one scheduled run
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    message: Mapped[str | None] = mapped_column(Text)
    jobs_found: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    jobs_listed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    jobs_new: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    jobs_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    jobs_closed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    jobs_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # e.g. outside India (Phase 5)
    invalid_records: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    requests_made: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    listing_complete: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (Index("ix_scrape_logs_company_started", "company_id", "started_at"),)


class UserPreference(Base):
    __tablename__ = "user_preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    keywords: Mapped[list[str] | None] = mapped_column(JSON)
    skills: Mapped[list[str] | None] = mapped_column(JSON)
    categories: Mapped[list[str] | None] = mapped_column(JSON)
    cities: Mapped[list[str] | None] = mapped_column(JSON)
    companies: Mapped[list[str] | None] = mapped_column(JSON)  # company keys; empty = all
    experience_levels: Mapped[list[str] | None] = mapped_column(JSON)
    include_freshers: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notify_telegram: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notify_email: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow, nullable=False)


class NotificationLog(Base):
    __tablename__ = "notification_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False)
    preference_id: Mapped[int | None] = mapped_column(ForeignKey("user_preferences.id", ondelete="SET NULL"))
    channel: Mapped[str] = mapped_column(String(16), nullable=False)  # telegram | email
    reason: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # sent | failed
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, nullable=False)

    __table_args__ = (
        # One alert per job per channel, however many preference profiles match it.
        # (preference_id is informational: SQLite treats NULLs as distinct in unique constraints.)
        UniqueConstraint("job_id", "channel", name="uq_notification_once"),
        Index("ix_notification_logs_sent_at", "sent_at"),
    )
