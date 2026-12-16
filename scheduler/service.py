"""Long-running scheduler: one scrape cycle every SCRAPE_INTERVAL_HOURS (default 6).

APScheduler settings:
* `max_instances=1`: never two cycles at once inside this process (the lock file covers other processes);
* `coalesce=True`: if the computer slept through several due runs, run once, not once per missed slot;
* `misfire_grace_time`: a run that is late (e.g. after sleep) still happens within half an interval.

The first cycle starts immediately unless `run_now=False`.
"""

from __future__ import annotations

import logging
import os
import signal
from datetime import datetime, timedelta, timezone
from typing import Callable

from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger

from scheduler.runner import CycleRunner, write_status

logger = logging.getLogger(__name__)

JOB_ID = "scrape_cycle"


def build_scheduler(
    runner: CycleRunner,
    interval_hours: float,
    run_now: bool = True,
    blocking: bool = True,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
):
    scheduler = (BlockingScheduler if blocking else BackgroundScheduler)(timezone=timezone.utc)
    first = now() if run_now else now() + timedelta(hours=interval_hours)
    scheduler.add_job(
        runner.run,
        trigger=IntervalTrigger(hours=interval_hours, timezone=timezone.utc),
        id=JOB_ID,
        name="scrape all companies",
        next_run_time=first,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=int(interval_hours * 3600 / 2),
        replace_existing=True,
    )

    def record_next_run(event) -> None:
        if event.code == EVENT_JOB_ERROR:
            logger.error("scrape cycle crashed", exc_info=event.exception)
        elif event.code == EVENT_JOB_MISSED:
            logger.warning("scrape cycle missed its slot", extra={"scheduled": str(event.scheduled_run_time)})
        job = scheduler.get_job(JOB_ID)
        if job is not None and job.next_run_time is not None:
            write_status(runner.status_path, next_run_at=job.next_run_time.isoformat())

    scheduler.add_listener(record_next_run, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED)
    write_status(
        runner.status_path,
        scheduler="running",
        interval_hours=interval_hours,
        next_run_at=first.isoformat(),
        scheduler_started_at=now().isoformat(),
        scheduler_pid=os.getpid(),
    )
    return scheduler


def serve(runner: CycleRunner, interval_hours: float, run_now: bool = True) -> None:
    """Run until Ctrl+C / SIGTERM. A cycle already in progress is allowed to finish (so its results and
    the lock are cleaned up); if the process is killed instead, the next start takes over the stale lock."""
    scheduler = build_scheduler(runner, interval_hours, run_now=run_now, blocking=True)

    def stop(*_):
        logger.info("scheduler stopping")
        scheduler.shutdown(wait=False)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, stop)
        except (ValueError, OSError):  # not in the main thread
            pass
    logger.info("scheduler started", extra={"interval_hours": interval_hours, "run_now": run_now})
    try:
        scheduler.start()
    finally:
        write_status(runner.status_path, scheduler="stopped", next_run_at=None)
