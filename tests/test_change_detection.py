"""Phase 6: change detection, duplicates, closed listings, baseline handling, queries."""

from datetime import date, timedelta

from sqlalchemy import select

from companies.base_scraper import ScrapeOutcome, ScrapeResult
from database import queries
from database.models import Company
from database.repository import JobRepository
from engine.change_detector import detect_changes, summarize
from engine.duplicate_detector import dedupe_batch
from tests.test_database import T0, get_job, history, njob

H = timedelta(hours=6)


def run(db, jobs, listed=(), now=T0, complete=True, outcome=ScrapeOutcome.SUCCESS, **kw):
    """Save like the pipeline does, including the scrape log and company bookkeeping."""
    with db.session() as session:
        repo = JobRepository(session)
        company = repo.get_company("wipro")
        log = repo.start_log(company, None, now)
        stats = repo.save_jobs(company, jobs, listed, log=log, now=now, listing_complete=complete, **kw)
        result = ScrapeResult(company_key="wipro", outcome=outcome, finished_at=now, listing_complete=complete)
        repo.finish_log(company, log, result, stats)
        return stats


# --- change detector ----------------------------------------------------------------


def test_detect_changes_classifies_kinds_and_fill_ins():
    stored = njob(min_experience_years=None).tracked_values()
    incoming = njob(location="Chennai, Tamil Nadu, India", city="Chennai", description="<p>New text</p>",
                    min_experience_years=4)
    changes = detect_changes(stored, incoming)
    by_field = {c.field: c for c in changes}
    assert by_field["city"].change_type == "updated" and by_field["city"].kind == "location"
    assert by_field["description_text"].kind == "description"
    assert by_field["min_experience_years"].change_type == "filled"
    assert summarize(changes) == ["description", "location"]  # fills are not modifications


def test_listing_only_record_does_not_count_missing_values_as_changes():
    stored = njob().tracked_values()
    listing_only = njob(description=None, extra={"detail_fetched": False})
    assert detect_changes(stored, listing_only) == []


def test_experience_requirement_change_is_detected():
    stored = njob(min_experience_years=3, max_experience_years=5).tracked_values()
    changes = detect_changes(stored, njob(min_experience_years=5, max_experience_years=8))
    assert summarize(changes) == ["experience"]


# --- duplicates ---------------------------------------------------------------------


def test_dedupe_batch_keeps_most_complete_copy():
    listing_only = njob(description=None, extra={"detail_fetched": False})
    full = njob()
    kept, dropped = dedupe_batch([listing_only, full])
    assert dropped == 1 and kept[0].detail_complete


def test_repost_with_identical_description_is_flagged_not_deleted(db):
    run(db, [njob("R1")])
    stats = run(db, [njob("R1"), njob("R2")], now=T0 + H)  # same title/place/description, new ID
    assert stats.duplicates_flagged == 1
    r1, r2 = get_job(db, "wipro:R1"), get_job(db, "wipro:R2")
    assert r2.duplicate_of_id == r1.id and r2.status == "active"


def test_bulk_hiring_with_different_descriptions_is_not_a_duplicate(db):
    stats = run(db, [njob("R1"), njob("R2", description="<p>Different team, Kafka</p>")])
    assert stats.duplicates_flagged == 0


# --- closed listings ----------------------------------------------------------------


def test_job_closes_after_two_complete_listings_without_it(db):
    run(db, [njob(f"R{i}") for i in range(1, 11)])
    remaining = [njob(f"R{i}") for i in range(1, 10)]  # R10 gone
    first = run(db, remaining, now=T0 + H)
    assert first.missing == 1 and first.closed == 0
    assert get_job(db, "wipro:R10").status == "active"
    second = run(db, remaining, now=T0 + 2 * H)
    assert second.closed == 1
    job = get_job(db, "wipro:R10")
    assert job.status == "closed" and job.closed_at == T0 + 2 * H
    assert ("closed", None) in history(db, "wipro:R10")


def test_incomplete_listing_never_counts_as_missing(db):
    run(db, [njob("R1"), njob("R2")])
    for i in range(1, 4):
        stats = run(db, [njob("R1")], now=T0 + i * H, complete=False, outcome=ScrapeOutcome.BLOCKED)
        assert stats.missing == 0 and stats.closed == 0
    assert get_job(db, "wipro:R2").missed_runs == 0


def test_job_seen_again_resets_missed_runs_and_reopens(db):
    run(db, [njob(f"R{i}") for i in range(1, 11)])
    others = [njob(f"R{i}") for i in range(2, 11)]
    run(db, others, now=T0 + H)
    run(db, others, now=T0 + 2 * H)
    assert get_job(db).status == "closed"
    stats = run(db, [], listed=[f"R{i}" for i in range(1, 11)], now=T0 + 3 * H)
    assert stats.reopened == 1
    job = get_job(db)
    assert job.status == "active" and job.missed_runs == 0 and job.closed_at is None


def test_glitch_guard_closes_nothing_when_most_jobs_vanish(db):
    run(db, [njob(f"R{i}") for i in range(1, 21)])
    stats = run(db, [njob("R1")], now=T0 + H)  # 19 of 20 missing: source glitch
    assert stats.close_guard and stats.missing == 0
    stats = run(db, [njob("R1")], now=T0 + 2 * H)
    assert stats.closed == 0
    assert all(get_job(db, f"wipro:R{i}").status == "active" for i in range(1, 21))


# --- baseline / new detection -------------------------------------------------------


def test_initial_import_is_baseline_and_later_jobs_are_new(db):
    first = run(db, [njob("R1"), njob("R2", title="QA Engineer")])
    assert first.baseline_new == 2
    second = run(db, [njob("R1"), njob("R2", title="QA Engineer"), njob("R3", title="Python Developer")], now=T0 + H)
    assert second.new == 1 and second.baseline_new == 0
    with db.session() as session:
        fresh = queries.new_jobs(session, since=T0 - H)
        assert [j.source_job_id for j in fresh] == ["R3"]
        assert len(queries.new_jobs(session, since=T0 - H, include_baseline=True)) == 3


def test_partial_first_run_keeps_company_in_initial_import(db):
    run(db, [njob("R1")], outcome=ScrapeOutcome.PARTIAL)  # e.g. detail budget used up
    stats = run(db, [njob("R1"), njob("R2", title="Tester")], now=T0 + H, outcome=ScrapeOutcome.PARTIAL)
    assert stats.baseline_new == 1
    with db.session() as session:
        assert session.scalar(select(Company.initial_import_done).where(Company.key == "wipro")) is False


# --- queries ------------------------------------------------------------------------


def test_changed_and_recent_and_closed_queries(db):
    run(db, [njob("R1", date_posted=date(2026, 12, 15)), njob("R2", date_posted=date(2026, 10, 1))])
    run(db, [njob("R1", date_posted=date(2026, 12, 15), location="Chennai", city="Chennai"),
             njob("R2", date_posted=date(2026, 10, 1))], now=T0 + H)
    with db.session() as session:
        changed = queries.changed_jobs(session, since=T0 + timedelta(minutes=1))
        assert [(job.source_job_id, sorted({e.field for e in entries})) for job, entries in changed] == [
            ("R1", ["city", "location_raw", "state"])
        ]
        assert queries.changed_jobs(session, since=T0, kinds=["description"]) == []
        recent = queries.recently_posted(session, days=7, today=date(2026, 12, 16))
        assert [j.source_job_id for j in recent] == ["R1"]
        assert queries.closed_jobs(session, since=T0) == []
        timeline = queries.job_timeline(session, get_job(db).id)
        assert [e.change_type for e in timeline][0] == "created"


def test_dates_are_kept_distinct(db):
    run(db, [njob("R1", date_posted=date(2026, 12, 1))])
    run(db, [njob("R1", date_posted=date(2026, 12, 1))], now=T0 + H)
    job = get_job(db)
    assert job.date_posted == date(2026, 12, 1)
    assert job.first_discovered_at == T0 and job.last_modified_at == T0
    assert job.last_checked_at == T0 + H
