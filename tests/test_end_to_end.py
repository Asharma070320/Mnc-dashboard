"""Phase 11: whole-system test.

Four scheduled cycles of one fake company run through the real pipeline (normalize, classify,
India filter, dedupe, save, change detection, closing), the scheduler's runner and its after-cycle
notifier, then the search, export and dashboard layers read the result. Only the network is fake.
"""

import io
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Iterator

import openpyxl
import pytest
from sqlalchemy import select

from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from config.settings import Settings
from dashboard import data as dashboard_data
from database.db import Database
from database.models import Job, NotificationLog
from database.queries import changed_jobs, closed_jobs, new_jobs
from database.search import JobFilters, search_jobs
from engine import pipeline as pipeline_module
from engine.preferences import Preference, save_preference
from exports.exporter import to_excel_bytes
from notifications.notifier import Notifier
from scheduler.runner import CycleRunner, read_status
from tests.helpers import FakeSession, make_client
from tests.test_notifications import FakeChannel


def raw(job_id, title, location, country="India", description="", **kw):
    return RawJob(company="Feed Co", title=title, job_id=job_id, location=location, country=country,
                  description=description, apply_url=f"https://feed.example/jobs/{job_id}", **kw)


JAVA = raw("A", "Java Developer", "Pune, Maharashtra", description="<p>3-5 years of experience in Java and Spring Boot.</p>")
SAP = raw("C", "SAP FICO Consultant", "Chennai, Tamil Nadu", description="<p>SAP FICO, 8+ years of experience.</p>")
US = raw("B", "Java Developer", "Austin, TX", country="United States", description="<p>Java</p>")
NEW_JAVA = raw("D", "Senior Java Engineer", "Bengaluru, Karnataka",
               description="<p>Java microservices, Kafka. 6-9 years of experience.</p>")

CYCLES = [
    [JAVA, US, SAP],  # 1: initial import (baseline: no alerts)
    [JAVA, US, replace(SAP, location="Hyderabad, Telangana"), NEW_JAVA],  # 2: a move and a new job
    [US, replace(SAP, location="Hyderabad, Telangana"), NEW_JAVA],  # 3: A missing once
    [US, replace(SAP, location="Hyderabad, Telangana"), NEW_JAVA],  # 4: A missing twice -> closed
]


class FeedScraper(BaseScraper):
    key = "feed"
    name = "Feed Co"
    category = CompanyCategory.PRODUCT
    careers_url = "https://feed.example"
    source_url = "https://feed.example/api"
    status = IntegrationStatus.ACTIVE
    cycle = 0

    def fetch_jobs(self) -> Iterator[RawJob]:
        for job in CYCLES[FeedScraper.cycle]:
            self.mark_listed(job.job_id)
            yield job
        self.listing_complete = True


@pytest.fixture
def system(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline_module, "all_scrapers", lambda: {"feed": FeedScraper})
    monkeypatch.setattr(pipeline_module, "get_scraper", lambda key: FeedScraper)
    db = Database(f"sqlite:///{(tmp_path / 'e2e.db').as_posix()}")
    db.migrate()
    settings = replace(Settings(), data_dir=str(tmp_path), close_after_missed_runs=2)
    telegram, email = FakeChannel("telegram"), FakeChannel("email", configured=False)
    notifier = Notifier(db, settings, {"telegram": telegram, "email": email})
    runner = CycleRunner(db, settings, http_factory=lambda s: make_client(FakeSession(), close_after_missed_runs=2),
                         after_cycle=[notifier.after_cycle])
    with db.session() as s:
        save_preference(s, Preference("Java", keywords=["java"], notify_telegram=True, notify_email=True))
    return db, runner, telegram


def run_cycle(runner, number):
    FeedScraper.cycle = number - 1
    summary = runner.run()
    assert [r.outcome for r in summary.reports] == ["success"]
    return summary.reports[0]


def test_four_cycles_end_to_end(system, tmp_path):
    db, runner, telegram = system
    start = datetime.now(timezone.utc) - timedelta(minutes=1)

    first = run_cycle(runner, 1)
    assert (first.new, first.baseline_new) == (2, 2)  # the US job was filtered out
    assert telegram.sent == []  # initial import never alerts

    second = run_cycle(runner, 2)
    assert (second.new, second.updated) == (1, 1)
    assert len(telegram.sent) == 1
    digest = telegram.sent[0].telegram_parts[0]
    assert "Senior Java Engineer" in digest and "6-10 Years" in digest and "Matches: Java (java)" in digest
    assert "Java Developer" not in digest  # baseline job not re-announced

    third = run_cycle(runner, 3)
    assert (third.new, third.missing, third.closed) == (0, 1, 0)
    assert len(telegram.sent) == 1  # nothing new, nothing re-sent

    fourth = run_cycle(runner, 4)
    assert fourth.closed == 1

    with db.session() as s:
        jobs = {j.source_job_id: j for j in s.scalars(select(Job))}
        assert set(jobs) == {"A", "C", "D"} and jobs["A"].status == "closed"
        assert (jobs["C"].city, jobs["C"].state) == ("Hyderabad", "Telangana")
        assert [j.source_job_id for j in new_jobs(s, since=start)] == ["D"]
        assert [j.source_job_id for j in closed_jobs(s, since=start)] == ["A"]
        changed = {job.source_job_id: {h.field for h in hist} for job, hist in changed_jobs(s, since=start)}
        assert {"location_raw", "city", "state"} <= changed["C"]
        logs = list(s.scalars(select(NotificationLog)))
        assert [(l.channel, l.status) for l in logs] == [("telegram", "sent")]  # email unconfigured: nothing logged

    # Search, export and dashboard read the same state.
    with db.session() as s:
        active = search_jobs(s, JobFilters())
        assert sorted(r.source_job_id for r in active) == ["C", "D"]
    sheet = openpyxl.load_workbook(io.BytesIO(to_excel_bytes(active)))["Jobs"]
    assert sheet.max_row == 3
    stats = dashboard_data.overview(db)
    assert (stats["total"], stats["new_24h"], stats["closed_7d"]) == (2, 1, 1)
    status = read_status(tmp_path / "scheduler_status.json")
    assert status["last_cycle"]["outcomes"] == {"success": 1}
