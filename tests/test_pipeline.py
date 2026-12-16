from typing import Iterator

import pytest
from sqlalchemy import select

from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import AccessBlockedError
from database.db import Database
from database.models import Company, Job, ScrapeLog
from engine import pipeline as pipeline_module
from engine.pipeline import ScrapePipeline
from tests.helpers import FakeSession, make_client


class GoodScraper(BaseScraper):
    key = "good"
    name = "Good Co"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://good.example"
    source_url = "https://good.example/api"
    status = IntegrationStatus.ACTIVE
    seen_known: dict = {}

    def fetch_jobs(self) -> Iterator[RawJob]:
        GoodScraper.seen_known = dict(self.known_jobs)
        for i in (1, 2):
            self.mark_listed(f"G{i}")
            if self.is_known_unchanged(f"G{i}"):
                continue
            yield RawJob(company=self.name, title=f"Dev {i}", job_id=f"G{i}", location="Pune", country="India")
        self.listing_complete = True


class BlockedScraper(GoodScraper):
    key = "blocked"
    name = "Blocked Co"

    def fetch_jobs(self) -> Iterator[RawJob]:
        raise AccessBlockedError("https://blocked.example", "HTTP 403")
        yield  # pragma: no cover


class CrashingScraper(GoodScraper):
    key = "crash"
    name = "Crash Co"

    def fetch_jobs(self) -> Iterator[RawJob]:
        raise RuntimeError("bug")
        yield  # pragma: no cover


class DisabledScraper(GoodScraper):
    key = "off"
    name = "Off Co"


SCRAPERS = {cls.key: cls for cls in (GoodScraper, BlockedScraper, CrashingScraper, DisabledScraper)}


@pytest.fixture
def pipe(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline_module, "all_scrapers", lambda: dict(SCRAPERS))
    monkeypatch.setattr(pipeline_module, "get_scraper", lambda key: SCRAPERS[key])
    db = Database(f"sqlite:///{(tmp_path / 'p.db').as_posix()}")
    db.migrate()
    p = ScrapePipeline(db, make_client(FakeSession()))
    p.sync_companies()
    with db.session() as session:
        session.scalar(select(Company).where(Company.key == "off")).enabled = False
    return p


def test_run_all_isolates_failures_and_skips_disabled(pipe):
    reports = {r.company_key: r for r in pipe.run_all()}
    assert set(reports) == {"good", "blocked", "crash"}
    assert reports["good"].outcome == "success" and reports["good"].new == 2
    assert reports["blocked"].outcome == "blocked"
    assert reports["crash"].outcome == "failed"
    with pipe.db.session() as session:
        logs = session.scalars(select(ScrapeLog)).all()
        assert {log.outcome for log in logs} == {"success", "blocked", "failed"}
        assert len({log.run_id for log in logs}) == 1


def test_second_run_passes_known_jobs_and_counts_still_listed(pipe):
    pipe.run_company("good")
    report = pipe.run_company("good")
    assert set(GoodScraper.seen_known) == {"G1", "G2"}
    assert report.new == 0 and report.still_listed == 2 and report.found == 0


def test_filter_hook_drops_jobs(pipe):
    pipe.job_filter = lambda job: job.source_job_id == "G1"
    report = pipe.run_company("good")
    assert report.new == 1 and report.filtered_out == 1
    with pipe.db.session() as session:
        assert session.scalars(select(Job.source_job_id)).all() == ["G1"]
        assert session.scalars(select(ScrapeLog.jobs_skipped)).one() == 1


class MixedScraper(GoodScraper):
    key = "mixed"
    name = "Mixed Co"

    def fetch_jobs(self) -> Iterator[RawJob]:
        yield RawJob(company=self.name, title="Java Developer", job_id="M1", location="Pune", country="India",
                     description="Need 3-5 years of experience in Java.")
        yield RawJob(company=self.name, title="Graduate Engineer Trainee", job_id="M2", location="Chennai")
        yield RawJob(company=self.name, title="Java Developer", job_id="M3", location="Austin, TX", country="United States")
        yield RawJob(company=self.name, title="Support Engineer", job_id="M4", location="Remote")


def test_india_filter_and_classification_are_applied(pipe, monkeypatch):
    SCRAPERS["mixed"] = MixedScraper
    try:
        pipe.sync_companies()
        report = pipe.run_company("mixed")
    finally:
        del SCRAPERS["mixed"]
    assert report.new == 2 and report.filtered_out == 2
    with pipe.db.session() as session:
        jobs = {j.source_job_id: j for j in session.scalars(select(Job))}
    assert set(jobs) == {"M1", "M2"}
    m1 = jobs["M1"]
    assert (m1.experience_level, m1.min_experience_years, m1.max_experience_years) == ("2-4 Years", 3, 5)
    assert m1.experience_source == "description" and m1.job_category == "Java Developer"
    assert m1.india_reason
    assert jobs["M2"].experience_level == "Fresher / Entry Level"
