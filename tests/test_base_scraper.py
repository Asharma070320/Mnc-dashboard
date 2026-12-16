from typing import Iterator

from companies.base_scraper import (
    BaseScraper,
    CompanyCategory,
    IntegrationStatus,
    RawJob,
    ScrapeOutcome,
    StatusOnlyScraper,
)
from core.exceptions import AccessBlockedError, ParseError
from tests.helpers import FakeSession, make_client


def _job(i: int, **kw) -> RawJob:
    return RawJob(company="Acme", title=f"Engineer {i}", job_id=f"R{i}", **kw)


def _scraper(jobs_or_error) -> BaseScraper:
    class AcmeScraper(BaseScraper):
        key = "acme"
        name = "Acme"
        category = CompanyCategory.IT_SERVICES
        careers_url = "https://acme.example/careers"

        def fetch_jobs(self) -> Iterator[RawJob]:
            for item in jobs_or_error:
                if isinstance(item, Exception):
                    raise item
                yield item

    return AcmeScraper(make_client(FakeSession()))


def test_successful_run_collects_jobs():
    result = _scraper([_job(1), _job(2)]).run()
    assert result.outcome is ScrapeOutcome.SUCCESS
    assert [j.job_id for j in result.jobs] == ["R1", "R2"]
    assert result.finished_at is not None


def test_invalid_records_are_dropped_and_counted():
    bad = RawJob(company="Acme", title="No id or url")
    result = _scraper([_job(1), bad]).run()
    assert len(result.jobs) == 1
    assert result.invalid_records == 1


def test_max_jobs_stops_early():
    result = _scraper([_job(i) for i in range(10)]).run(max_jobs=3)
    assert len(result.jobs) == 3


def test_block_mid_run_keeps_jobs_and_reports_blocked():
    result = _scraper([_job(1), AccessBlockedError("https://x", "HTTP 403")]).run()
    assert result.outcome is ScrapeOutcome.BLOCKED
    assert len(result.jobs) == 1
    assert "HTTP 403" in result.message


def test_parse_error_after_some_jobs_is_partial():
    result = _scraper([_job(1), ParseError("missing jobPostings")]).run()
    assert result.outcome is ScrapeOutcome.PARTIAL


def test_unexpected_exception_is_contained():
    result = _scraper([KeyError("boom")]).run()
    assert result.outcome is ScrapeOutcome.FAILED
    assert "KeyError" in result.message


def test_status_only_scraper_is_skipped_with_reason():
    class Down(StatusOnlyScraper):
        key = "down"
        name = "Down"
        category = CompanyCategory.CONSULTING
        careers_url = "https://down.example"
        status = IntegrationStatus.UNAVAILABLE
        status_reason = "HTTP 403 to automated clients"

    session = FakeSession()
    result = Down(make_client(session)).run()
    assert result.outcome is ScrapeOutcome.SKIPPED
    assert "HTTP 403" in result.message
    assert result.jobs == []
    assert session.calls == []  # never touches the network
