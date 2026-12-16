from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from companies.base_scraper import RawJob, ScrapeOutcome, ScrapeResult
from companies.registry import all_scrapers
from database.db import Database
from database.models import Company, Job, JobHistory, NotificationLog
from database.repository import JobRepository
from engine.job_normalizer import normalize

T0 = datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc)



def njob(job_id="R1", **kw):
    base = dict(company="Wipro", title="Java Developer", job_id=job_id, location="Pune, Maharashtra, India",
                city="Pune", country="India", description="<p>Java, Spring</p>", apply_url=f"https://x/{job_id}")
    base.update(kw)
    return normalize(RawJob(**base), "wipro")


def save(db, jobs, listed=(), now=T0):
    with db.session() as session:
        repo = JobRepository(session)
        return repo.save_jobs(repo.get_company("wipro"), jobs, listed, now=now)


def get_job(db, uid="wipro:R1"):
    with db.session() as session:
        return session.scalar(select(Job).where(Job.job_uid == uid))


def history(db, uid="wipro:R1"):
    with db.session() as session:
        job = session.scalar(select(Job).where(Job.job_uid == uid))
        return [(h.change_type, h.field) for h in session.scalars(select(JobHistory).where(JobHistory.job_id == job.id).order_by(JobHistory.id))]


# --- schema & migrations ----------------------------------------------------------------


def test_all_tables_and_indexes_exist(db):
    insp = inspect(db.engine)
    tables = set(insp.get_table_names())
    assert {"companies", "jobs", "job_history", "scrape_logs", "user_preferences", "notification_logs", "schema_version"} <= tables
    indexes = {ix["name"] for ix in insp.get_indexes("jobs")}
    for name in ("ix_jobs_company", "ix_jobs_source_job_id", "ix_jobs_title", "ix_jobs_city",
                 "ix_jobs_date_posted", "ix_jobs_experience_level"):
        assert name in indexes


def test_migrations_are_recorded_and_idempotent(db):
    assert db.migrate() == []  # nothing pending on the second run
    with db.engine.connect() as conn:
        assert conn.execute(text("SELECT version FROM schema_version ORDER BY version")).scalars().all() == [1, 2, 3, 4, 5, 6]


def test_sync_companies_keeps_user_toggle(db):
    with db.session() as session:
        JobRepository(session).set_company_enabled("wipro", False)
    with db.session() as session:
        JobRepository(session).sync_companies(all_scrapers())
        company = session.scalar(select(Company).where(Company.key == "wipro"))
        assert company.enabled is False
        assert session.scalar(select(Company).where(Company.key == "tcs")).integration_status == "unavailable"


# --- saving jobs ------------------------------------------------------------------------


def test_new_job_is_stored_with_dates_and_history(db):
    stats = save(db, [njob()])
    assert stats.new == 1
    job = get_job(db)
    assert job.first_discovered_at == job.last_checked_at == job.last_modified_at == T0
    assert job.first_discovered_at.tzinfo is not None
    assert job.status == "active" and job.city == "Pune"
    assert history(db) == [("created", None)]


def test_unchanged_job_only_updates_last_checked(db):
    save(db, [njob()])
    later = T0 + timedelta(hours=6)
    stats = save(db, [njob()], now=later)
    assert stats.unchanged == 1 and stats.new == 0
    job = get_job(db)
    assert job.last_checked_at == later and job.last_modified_at == T0
    assert history(db) == [("created", None)]


def test_changed_fields_are_recorded(db):
    save(db, [njob()])
    later = T0 + timedelta(hours=6)
    stats = save(db, [njob(location="Chennai, Tamil Nadu, India", city="Chennai", min_experience_years=3)], now=later)
    assert stats.updated == 1
    job = get_job(db)
    assert job.city == "Chennai" and job.last_modified_at == later
    changes = history(db)
    assert ("updated", "location_raw") in changes and ("updated", "city") in changes
    assert ("filled", "min_experience_years") in changes  # was unknown, not a modification


def test_listing_only_data_never_erases_details(db):
    save(db, [njob()])
    listing_only = njob(description=None, extra={"detail_fetched": False})
    stats = save(db, [listing_only], now=T0 + timedelta(hours=6))
    job = get_job(db)
    assert job.description_text == "Java, Spring"
    assert job.detail_complete is True
    assert stats.unchanged == 1


def test_details_arriving_later_fill_in(db):
    save(db, [njob(description=None, extra={"detail_fetched": False})])
    assert get_job(db).detail_complete is False
    stats = save(db, [njob()], now=T0 + timedelta(hours=6))
    assert stats.filled == 1
    job = get_job(db)
    assert job.detail_complete is True and job.description_text == "Java, Spring"
    assert job.last_modified_at == T0  # filling a gap is not a modification


def test_known_jobs_excludes_listing_only_records(db):
    save(db, [njob("R1"), njob("R2", description=None, extra={"detail_fetched": False})])
    with db.session() as session:
        repo = JobRepository(session)
        assert set(repo.known_jobs(repo.get_company("wipro"))) == {"R1"}


def test_listed_ids_refresh_last_checked_and_reopen_closed_jobs(db):
    save(db, [njob("R1"), njob("R2")])
    with db.session() as session:
        session.execute(Job.__table__.update().where(Job.job_uid == "wipro:R2").values(status="closed"))
    later = T0 + timedelta(hours=6)
    stats = save(db, [], listed=["R1", "R2", "UNKNOWN"], now=later)
    assert stats.still_listed == 2 and stats.reopened == 1
    assert get_job(db, "wipro:R1").last_checked_at == later
    assert get_job(db, "wipro:R2").status == "active"
    assert ("reopened", None) in history(db, "wipro:R2")


def test_duplicate_records_in_one_run_are_stored_once(db):
    stats = save(db, [njob(), njob()])
    assert stats.new == 1


def test_scrape_log_and_company_health(db):
    result = ScrapeResult(company_key="wipro", outcome=ScrapeOutcome.BLOCKED, message="HTTP 403", finished_at=T0)
    with db.session() as session:
        repo = JobRepository(session)
        company = repo.get_company("wipro")
        log = repo.start_log(company, "run1", T0)
        repo.finish_log(company, log, result, repo.save_jobs(company, [], now=T0))
        assert company.last_outcome == "blocked" and company.consecutive_failures == 1
        assert log.outcome == "blocked" and log.message == "HTTP 403"


def test_notification_log_prevents_duplicates(db):
    save(db, [njob()])
    job = get_job(db)
    with pytest.raises(IntegrityError):
        with db.session() as session:
            session.add(NotificationLog(job_id=job.id, preference_id=None, channel="telegram", status="sent"))
            session.flush()
            session.add(NotificationLog(job_id=job.id, preference_id=None, channel="telegram", status="sent"))


def test_upgrade_from_version_1_adds_classification_columns(tmp_path):
    from database import migrations

    database = Database(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with database.engine.begin() as conn:  # simulate a database created before Phase 5
        conn.execute(text("CREATE TABLE companies (id INTEGER PRIMARY KEY, key VARCHAR(64))"))
        conn.execute(text("CREATE TABLE jobs (id INTEGER PRIMARY KEY, title VARCHAR(500))"))
        migrations.current_version(conn)
        conn.execute(text("INSERT INTO schema_version VALUES (1, 'initial schema', '2026-12-16')"))
    assert database.migrate() == [2, 3, 4, 5, 6]
    columns = {c["name"] for c in inspect(database.engine).get_columns("jobs")}
    assert {"job_categories", "experience_source", "india_reason"} <= columns


def test_reclassify_removes_non_india_and_refreshes_levels(db):
    from engine.enrichment import reclassify_stored

    save(db, [njob("R1"), njob("US1", location="Austin, TX", city=None, country="United States")])
    with db.session() as session:
        counts = reclassify_stored(session)
    assert counts["removed_non_india"] == 1
    assert get_job(db, "wipro:US1") is None
    job = get_job(db)
    assert job.experience_level == "Experience Not Specified" and job.job_category == "Java Developer"
