"""Phase 9: job search, Excel/CSV exports, watch-list matching and the Streamlit dashboard."""

import io
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import openpyxl
import pandas as pd
import pytest
from sqlalchemy import select

import config.settings as settings_module
from database.models import Company
from database.repository import JobRepository
from database.search import JobFilters, count_jobs, filter_options, search_jobs
from engine.enrichment import classify
from engine.preferences import Preference, delete_preference, list_preferences, matches, matching_terms, save_preference
from exports.exporter import COLUMNS, export_file, to_csv_bytes, to_excel_bytes
from tests.test_database import njob

NOW = datetime.now(timezone.utc)


def job(job_id, **kw):
    return classify(njob(job_id, **kw))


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


# --- search ---------------------------------------------------------------------------


def test_text_search_needs_every_word(seeded):
    with seeded.session() as s:
        assert [r.source_job_id for r in search_jobs(s, JobFilters(text="java kafka"))] == ["R1"]
        assert search_jobs(s, JobFilters(text="java django")) == []
        assert [r.source_job_id for r in search_jobs(s, JobFilters(text="SPRING"))] == ["R1"]  # case-insensitive
        assert search_jobs(s, JobFilters(text="100%")) == []  # LIKE wildcards are escaped


def test_structured_filters(seeded):
    with seeded.session() as s:
        ids = lambda f: sorted(r.source_job_id for r in search_jobs(s, f))  # noqa: E731
        assert ids(JobFilters(categories=["SAP"])) == ["R2"]
        assert ids(JobFilters(cities=["Chennai"])) == ["R2"]
        assert ids(JobFilters(experience_levels=["2-4 Years"])) == ["R1"]
        assert ids(JobFilters(remote_only=True)) == ["R3"]
        assert ids(JobFilters(posted_from=date(2026, 11, 15))) == ["R1", "R3"]
        assert ids(JobFilters(exclude_baseline=True)) == ["R3"]
        assert ids(JobFilters(companies=["tcs"])) == []
        assert count_jobs(s, JobFilters(limit=1)) == 3
        assert [r.source_job_id for r in search_jobs(s, JobFilters(sort="newest posted"))][0] == "R3"
        options = filter_options(s)
        assert "SAP" in options["categories"] and "Chennai" in options["cities"]


def test_experience_required_text(seeded):
    with seeded.session() as s:
        rows = {r.source_job_id: r for r in search_jobs(s, JobFilters())}
    assert rows["R1"].experience_required == "3–5 years"
    assert rows["R2"].experience_required == "8+ years"


# --- exports --------------------------------------------------------------------------


def test_excel_export_layout(seeded, tmp_path):
    with seeded.session() as s:
        rows = search_jobs(s, JobFilters(sort="title"))
    path = export_file(rows, tmp_path / "out" / "jobs.xlsx", JobFilters(text="x"))
    book = openpyxl.load_workbook(path)
    sheet = book["Jobs"]
    headers = [c.value for c in sheet[1]]
    assert headers[:3] == ["Company", "Job Title", "Job ID"] and "First Discovered (UTC)" in headers
    assert sheet.max_row == 4 and sheet.freeze_panes == "C2" and sheet[1][0].font.bold
    url_cell = sheet.cell(row=2, column=headers.index("Apply URL") + 1)
    assert url_cell.hyperlink.target.startswith("https://x/")
    info = dict(book["Export info"].iter_rows(min_row=2, values_only=True))
    assert info["Jobs"] == "3" and info["text"] == "x"


def test_missing_values_stay_empty(seeded):
    with seeded.session() as s:
        rows = search_jobs(s, JobFilters(text="python"))
    frame = pd.read_excel(io.BytesIO(to_excel_bytes(rows)), sheet_name="Jobs")
    assert pd.isna(frame.loc[0, "Education"]) and pd.isna(frame.loc[0, "City"])


def test_csv_export_has_bom_and_all_columns(seeded):
    with seeded.session() as s:
        rows = search_jobs(s, JobFilters())
    raw = to_csv_bytes(rows)
    assert raw.startswith(b"\xef\xbb\xbf")
    frame = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
    assert len(frame) == 3 and len(frame.columns) == len(COLUMNS)


def test_export_rejects_unknown_extension(tmp_path):
    with pytest.raises(ValueError):
        export_file([], tmp_path / "jobs.json")


# --- watch lists ----------------------------------------------------------------------


def _rows(db):
    with db.session() as s:
        return {r.source_job_id: r for r in search_jobs(s, JobFilters())}


def test_preference_matching_rules(seeded):
    rows = _rows(seeded)
    hit = lambda pref: sorted(k for k, r in rows.items() if matches(r, pref))  # noqa: E731
    assert hit(Preference("kafka", keywords=["kafka"])) == ["R1"]
    assert hit(Preference("pooled", keywords=["kafka"], skills=["django"])) == ["R1", "R3"]
    assert hit(Preference("word", keywords=["java"])) == ["R1"]  # not "javascript"-style substrings
    assert hit(Preference("symbols", keywords=["C++"])) == ["R2"]
    assert hit(Preference("city", cities=["Chennai"])) == ["R2"]
    assert hit(Preference("remote", cities=["Remote"])) == ["R3"]
    assert hit(Preference("no freshers", include_freshers=False)) == ["R1", "R2"]
    assert hit(Preference("cat+level", categories=["SAP"], experience_levels=["6-10 Years"])) == ["R2"]
    assert hit(Preference("company", companies=["infosys"])) == []
    assert matching_terms(rows["R1"], Preference("t", keywords=["kafka", "rust"], skills=["Spring Boot"])) == [
        "kafka", "Spring Boot"]


def test_preference_storage(db):
    with db.session() as s:
        saved = save_preference(s, Preference("Backend", keywords=["Java", "java ", "Kafka"], cities=["Pune"]))
        assert saved.keywords == ["Java", "Kafka"]  # trimmed, de-duplicated
        with pytest.raises(ValueError):
            save_preference(s, Preference("Backend"))
        with pytest.raises(ValueError):
            save_preference(s, Preference("  "))
        saved.keywords = ["Go"]
        save_preference(s, saved)
    with db.session() as s:
        prefs = list_preferences(s)
        assert [(p.name, p.keywords) for p in prefs] == [("Backend", ["Go"])]
        delete_preference(s, prefs[0].id)
    with db.session() as s:
        assert list_preferences(s) == []


# --- dashboard (Streamlit AppTest, no browser) ----------------------------------------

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


@pytest.mark.parametrize("page", [None, "search", "new", "changes", "watchlists", "companies", "export"])
def test_every_dashboard_page_renders(app_env, page):
    at = app_env(page)
    at.run()
    assert not at.exception, at.exception


def test_overview_shows_counts(app_env):
    at = app_env()
    at.run()
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Active jobs"] == "3" and metrics["New in 24 h"] == "1"


def test_search_page_filters(app_env):
    at = app_env("search")
    at.run()
    at.text_input(key="search_text").input("sap").run()
    assert not at.exception
    assert any("1 jobs" in m.value for m in at.markdown)


def test_watch_list_can_be_saved_from_dashboard(app_env, seeded):
    at = app_env("watchlists")
    at.run()
    at.text_input[0].input("Kafka jobs")
    at.text_area[0].input("kafka")
    at.button[0].click().run()  # the form's "Save watch list"
    assert not at.exception
    with seeded.session() as s:
        assert [p.keywords for p in list_preferences(s)] == [["kafka"]]


def test_companies_page_toggles_enabled(app_env, seeded):
    at = app_env("companies")
    at.run()
    assert not at.exception
    from dashboard import data

    data.set_enabled(seeded, {"wipro": False})
    with seeded.session() as s:
        assert s.scalar(select(Company.enabled).where(Company.key == "wipro")) is False
