"""Shared pytest fixtures."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

import config.settings as settings_module
from engine.enrichment import classify

from companies.registry import all_scrapers
from database.db import Database
from database.repository import JobRepository


@pytest.fixture
def db(tmp_path):
    """A fresh, migrated SQLite database with all 25 companies registered."""
    database = Database(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    database.migrate()
    with database.session() as session:
        JobRepository(session).sync_companies(all_scrapers())
    return database


def job(job_id, **kw):
    from tests.test_database import njob

    return classify(njob(job_id, **kw))


NOW = datetime.now(timezone.utc)


@pytest.fixture
def seeded(db):
    """Two initial-import jobs, then (after the import is complete) one genuinely new job."""
    with db.session() as s:
        repo = JobRepository(s)
        wipro = repo.get_company("wipro")
        repo.save_jobs(wipro, [
            job("R1", description="<p>Need 3-5 years of experience in Java, Spring Boot and Kafka.</p>",
                required_skills=["Java", "Spring Boot"], date_posted=date(2026, 12, 1)),
            job("R2", title="SAP FICO Consultant", location="Chennai, Tamil Nadu, India", city="Chennai",
                description="<p>SAP FICO, 8+ years of experience. C++ not needed.</p>", date_posted=date(2026, 10, 1)),
        ], now=NOW - timedelta(days=3))
        wipro.initial_import_done = True
        repo.save_jobs(wipro, [
            job("R3", title="Python Developer (Fresher)", location="Remote, India", city=None, remote=True,
                description="<p>Freshers welcome. Python, Django. Candidates based in India.</p>",
                date_posted=date.today()),
        ], now=NOW - timedelta(hours=2))
    return db



APP = str(Path(__file__).resolve().parent.parent / "dashboard" / "app.py")


@pytest.fixture
def app_env(seeded, tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", str(seeded.engine.url))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings_module, "_settings", None)
    from streamlit.testing.v1 import AppTest

    def make(page=None):
        at = AppTest.from_file(APP, default_timeout=30)
        if page:
            at.session_state["start_page"] = page
        return at

    yield make
    import streamlit as st

    st.cache_resource.clear()
