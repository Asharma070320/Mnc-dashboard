"""Phase 8: scrape cycles, the lock file, the status file and the APScheduler setup."""

import json
import os
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Iterator

import pytest

from config.settings import Settings
from database.db import Database
from engine import pipeline as pipeline_module
from scheduler.runner import CycleAlreadyRunning, CycleLock, CycleRunner, read_status
from scheduler.service import JOB_ID, build_scheduler
from tests.helpers import FakeSession, make_client
from tests.test_pipeline import SCRAPERS, GoodScraper


class SlowScraper(GoodScraper):
    key = "slow"
    name = "Slow Co"
    active_now = 0
    peak = 0
    guard = threading.Lock()

    def fetch_jobs(self) -> Iterator:
        with SlowScraper.guard:
            SlowScraper.active_now += 1
            SlowScraper.peak = max(SlowScraper.peak, SlowScraper.active_now)
        time.sleep(0.2)
        with SlowScraper.guard:
            SlowScraper.active_now -= 1
        return iter(())


def _slow(n):
    return type(f"Slow{n}", (SlowScraper,), {"key": f"slow{n}", "name": f"Slow {n}"})


ALL = {**SCRAPERS, **{f"slow{n}": _slow(n) for n in range(4)}}


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline_module, "all_scrapers", lambda: dict(ALL))
    monkeypatch.setattr(pipeline_module, "get_scraper", lambda key: ALL[key])
    db = Database(f"sqlite:///{(tmp_path / 'c.db').as_posix()}")
    db.migrate()
    settings = replace(Settings(), data_dir=str(tmp_path), scrape_workers=4)
    return CycleRunner(db, settings, http_factory=lambda s: make_client(FakeSession()))


def test_cycle_runs_every_company_and_isolates_failures(runner):
    summary = runner.run(keys=["good", "blocked", "crash"])
    outcomes = {r.company_key: r.outcome for r in summary.reports}
    assert outcomes == {"good": "success", "blocked": "blocked", "crash": "failed"}
    assert [r.company_key for r in summary.reports] == ["good", "blocked", "crash"]  # stable order
    assert summary.outcomes == {"success": 1, "blocked": 1, "failed": 1}
    assert not runner.lock_path.exists()  # released


def test_cycle_writes_status_and_calls_hooks(runner):
    seen = []
    runner.after_cycle = [seen.append, lambda s: 1 / 0]  # a failing hook must not break the cycle
    summary = runner.run(keys=["good"])
    status = read_status(runner.status_path)
    assert status["state"] == "idle" and status["last_cycle"]["run_id"] == summary.run_id
    assert status["last_cycle"]["outcomes"] == {"success": 1}
    assert seen == [summary]


def test_initial_import_jobs_do_not_count_as_new(runner):
    first = runner.run(keys=["good"])
    assert first.reports[0].new == 2 and first.new_jobs == 0  # baseline


def test_companies_run_in_parallel_up_to_worker_limit(runner):
    SlowScraper.peak = 0
    runner.settings = replace(runner.settings, scrape_workers=2)
    started = time.monotonic()
    runner.run(keys=[f"slow{n}" for n in range(4)])
    assert SlowScraper.peak == 2
    assert time.monotonic() - started < 0.75  # 4 x 0.2 s sequentially would be 0.8 s+


def test_second_cycle_is_skipped_while_one_holds_the_lock(runner):
    with CycleLock(runner.lock_path):
        summary = runner.run(keys=["good"])
    assert summary.skipped_reason and summary.reports == []


def test_stale_lock_from_dead_process_is_taken_over(tmp_path):
    path = tmp_path / "scrape.lock"
    path.write_text(json.dumps({"pid": 999999, "created": time.time()}), encoding="utf-8")
    lock = CycleLock(path, pid_alive=lambda pid: False)
    lock.acquire()
    assert json.loads(path.read_text())["pid"] == os.getpid()
    lock.release()
    assert not path.exists()


def test_live_lock_blocks_and_old_lock_expires(tmp_path):
    path = tmp_path / "scrape.lock"
    path.write_text(json.dumps({"pid": 1234, "created": 1000.0}), encoding="utf-8")
    with pytest.raises(CycleAlreadyRunning):
        CycleLock(path, clock=lambda: 2000.0, pid_alive=lambda pid: True).acquire()
    old = CycleLock(path, clock=lambda: 1000.0 + 13 * 3600, pid_alive=lambda pid: True)
    old.acquire()  # older than STALE_LOCK_HOURS
    old.release()


def test_scheduler_job_configuration(runner):
    fixed = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    scheduler = build_scheduler(runner, 6, run_now=False, blocking=False, now=lambda: fixed)
    job = scheduler.get_job(JOB_ID)
    assert job.trigger.interval == timedelta(hours=6)
    assert job.max_instances == 1 and job.coalesce is True
    assert job.misfire_grace_time == 3 * 3600
    assert job.next_run_time == fixed + timedelta(hours=6)
    status = read_status(runner.status_path)
    assert status["interval_hours"] == 6 and status["next_run_at"].startswith("2026-12-16T18:00")


def test_scheduler_runs_a_cycle(runner):
    done = threading.Event()
    runner.after_cycle = [lambda s: done.set()]
    scheduler = build_scheduler(runner, 6, run_now=True, blocking=False)
    original = runner.run
    runner.run = lambda: original(keys=["good"])  # the job calls runner.run with no arguments
    scheduler.modify_job(JOB_ID, func=runner.run)
    scheduler.start()
    try:
        assert done.wait(10)
    finally:
        scheduler.shutdown(wait=True)
    assert read_status(runner.status_path)["last_cycle"]["outcomes"] == {"success": 1}
