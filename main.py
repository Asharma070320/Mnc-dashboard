"""Command-line entry point for the Multi-MNC Job Tracker.

    python main.py init-db                    # create/upgrade the database and sync companies
    python main.py companies                  # companies, integration status, enabled flag, last run
    python main.py scrape [-c KEY ...] [-n N] # scrape once and store results
    python main.py stats                      # what is in the database
    python main.py reclassify                 # re-run India filter + classifiers on stored jobs
    python main.py report [--hours 24]        # new, recently posted, changed and closed jobs
    python main.py run-once                   # one full scrape cycle (all active companies, in parallel)
    python main.py schedule [--no-initial-run]  # keep running; one cycle every SCRAPE_INTERVAL_HOURS
    python main.py scheduler-status           # last cycle, next planned run, lock state
    python main.py export jobs.xlsx [filters] # export jobs to Excel or CSV (see export --help)
    python main.py dashboard [--port 8501]    # open the Streamlit dashboard
    python main.py notify [--dry-run]         # send pending watch-list alerts now (also runs after every cycle)
    python main.py notify --test telegram     # send a test message to check a channel's settings
    python main.py enable KEY / disable KEY   # turn a company's scraper on or off
    python main.py robots URL                 # check whether robots.txt allows a URL

The scheduler (Phase 8) and the dashboard (Phase 9) plug in here later.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from datetime import datetime, timedelta, timezone
import logging
import sys

from sqlalchemy import func, select

from companies.registry import all_scrapers, get_scraper
from config.settings import get_settings
from core.http_client import HttpClient
from core.logging_config import setup_logging
from database.db import open_database
from database.models import Company, Job, JobHistory, ScrapeLog
from database.repository import JobRepository
from database import queries
from engine.enrichment import reclassify_stored
from engine.pipeline import ScrapePipeline

logger = logging.getLogger("tracker")


def _db():
    db = open_database(get_settings().database_url)
    with db.session() as session:
        JobRepository(session).sync_companies(all_scrapers())
    return db


def cmd_init_db(_: argparse.Namespace) -> int:
    _db()
    print(f"Database ready: {get_settings().database_url}")
    return 0


def cmd_companies(_: argparse.Namespace) -> int:
    db = _db()
    with db.session() as session:
        companies = session.scalars(select(Company).order_by(Company.name)).all()
        counts = dict(
            session.execute(select(Job.company_id, func.count()).where(Job.status == "active").group_by(Job.company_id)).all()
        )
    print(f"{'KEY':<14} {'STATUS':<22} {'ON':<3} {'JOBS':>6}  {'LAST RUN':<17} {'OUTCOME':<8} PLATFORM")
    for c in companies:
        last = c.last_scrape_at.strftime("%Y-%m-%d %H:%M") if c.last_scrape_at else "-"
        print(
            f"{c.key:<14} {c.integration_status:<22} {'yes' if c.enabled else 'no':<3} {counts.get(c.id, 0):>6}  "
            f"{last:<17} {c.last_outcome or '-':<8} {c.platform or '-'}"
        )
    tally: dict[str, int] = {}
    for c in companies:
        tally[c.integration_status] = tally.get(c.integration_status, 0) + 1
    print("\n" + ", ".join(f"{v} {k}" for k, v in sorted(tally.items())) + f" ({len(companies)} total)")
    return 0


def cmd_scrape(args: argparse.Namespace) -> int:
    for key in args.company or []:
        get_scraper(key)  # fail fast on typos
    db = _db()
    http = HttpClient(get_settings())
    try:
        pipeline = ScrapePipeline(db, http)
        keys = args.company or pipeline.runnable_companies()
        if not keys:
            print("No enabled companies with an active integration.")
            return 0
        reports = pipeline.run_all(keys, max_jobs=args.max_jobs)
    finally:
        http.close()

    _print_reports(reports)
    return 1 if any(r.outcome == "failed" for r in reports) else 0


def cmd_stats(_: argparse.Namespace) -> int:
    db = _db()
    with db.session() as session:
        active = session.scalar(select(func.count()).select_from(Job).where(Job.status == "active"))
        closed = session.scalar(select(func.count()).select_from(Job).where(Job.status == "closed"))
        history = session.scalar(select(func.count()).select_from(JobHistory))
        runs = session.scalar(select(func.count()).select_from(ScrapeLog))
        by_company = session.execute(
            select(Company.name, func.count(Job.id))
            .join(Job, Job.company_id == Company.id)
            .where(Job.status == "active")
            .group_by(Company.name)
            .order_by(func.count(Job.id).desc())
        ).all()
        by_country = session.execute(
            select(Job.country, func.count()).where(Job.status == "active").group_by(Job.country).order_by(func.count().desc()).limit(8)
        ).all()
        by_level = session.execute(
            select(Job.experience_level, func.count()).where(Job.status == "active")
            .group_by(Job.experience_level).order_by(func.count().desc())
        ).all()
        by_category = session.execute(
            select(Job.job_category, func.count()).where(Job.status == "active")
            .group_by(Job.job_category).order_by(func.count().desc()).limit(12)
        ).all()
        by_city = session.execute(
            select(Job.city, func.count()).where(Job.status == "active", Job.city.is_not(None))
            .group_by(Job.city).order_by(func.count().desc()).limit(10)
        ).all()
    print(f"Active jobs: {active}   Closed: {closed}   History rows: {history}   Scrape runs: {runs}")
    print("\nBy company:  " + ", ".join(f"{n} {c}" for n, c in by_company))
    print("By country:  " + ", ".join(f"{n or 'unknown'} {c}" for n, c in by_country))
    print("Top cities:  " + ", ".join(f"{n} {c}" for n, c in by_city))
    print("Experience:  " + ", ".join(f"{n or 'unclassified'} {c}" for n, c in by_level))
    print("Categories:  " + ", ".join(f"{n or 'uncategorized'} {c}" for n, c in by_category))
    return 0


def cmd_reclassify(_: argparse.Namespace) -> int:
    db = _db()
    with db.session() as session:
        counts = reclassify_stored(session)
    print(
        f"Checked {counts['checked']} jobs: removed {counts['removed_non_india']} outside India, "
        f"classification changed for {counts['changed']}."
    )
    return 0


def _job_line(job: Job, company_names: dict[int, str]) -> str:
    posted = job.date_posted.isoformat() if job.date_posted else "date n/a"
    return (
        f"  {company_names.get(job.company_id, '?'):<12} {job.title[:55]:<55} {job.city or job.location_raw or '-':<14.14} "
        f"{job.experience_level or '-':<24} posted {posted}"
    )


def cmd_report(args: argparse.Namespace) -> int:
    db = _db()
    since = datetime.now(timezone.utc) - timedelta(hours=args.hours)
    with db.session() as session:
        names = dict(session.execute(select(Company.id, Company.name)).all())
        fresh = queries.new_jobs(session, since)
        baseline = [j for j in queries.new_jobs(session, since, include_baseline=True) if j.baseline]
        posted = queries.recently_posted(session, days=max(1, args.hours // 24))
        changed = queries.changed_jobs(session, since)
        closed = queries.closed_jobs(session, since)
    print(f"Since {since:%Y-%m-%d %H:%M} UTC ({args.hours}h):")
    print(f"  new jobs: {len(fresh)}   initial-import jobs: {len(baseline)}   posted in window: {len(posted)}   "
          f"changed: {len(changed)}   closed: {len(closed)}")
    for title, rows in (("New jobs", fresh), ("Recently posted", posted), ("Closed", closed)):
        if rows:
            print(f"\n{title} (showing {min(len(rows), args.limit)} of {len(rows)}):")
            for job in rows[: args.limit]:
                print(_job_line(job, names))
    if changed:
        print(f"\nChanged (showing {min(len(changed), args.limit)} of {len(changed)}):")
        for job, entries in changed[: args.limit]:
            fields = sorted({e.field for e in entries if e.field})
            print(_job_line(job, names) + f"  changed: {', '.join(fields)}")
    return 0


def _print_reports(reports) -> None:
    print(
        f"\n{'COMPANY':<14} {'OUTCOME':<8} {'FOUND':>6} {'NEW':>6} {'BASE':>5} {'UPD':>5} {'FILL':>5} "
        f"{'LISTED':>7} {'GONE':>5} {'CLOSED':>6} {'DUP':>4} {'REQ':>5}  MESSAGE"
    )
    for r in reports:
        print(
            f"{r.company_key:<14} {r.outcome:<8} {r.found:>6} {r.new:>6} {r.baseline_new:>5} {r.updated:>5} "
            f"{r.filled:>5} {r.still_listed:>7} {r.missing:>5} {r.closed:>6} {r.duplicates:>4} {r.requests:>5}  "
            f"{r.message[:100]}"
        )
    print("BASE = new during the initial import; GONE = missing from a complete listing, not yet closed")


def _runner():
    from scheduler.runner import CycleRunner

    from notifications.notifier import Notifier

    db, settings = _db(), get_settings()
    return CycleRunner(db, settings, after_cycle=[Notifier(db, settings).after_cycle])


def cmd_run_once(args: argparse.Namespace) -> int:
    summary = _runner().run(keys=args.company or None, max_jobs=args.max_jobs)
    if summary.skipped_reason:
        print(f"Skipped: {summary.skipped_reason}")
        return 2
    _print_reports(summary.reports)
    seconds = (summary.finished_at - summary.started_at).total_seconds()
    print(f"Cycle {summary.run_id}: {summary.outcomes} in {seconds / 60:.1f} min, {summary.new_jobs} new jobs")
    return 1 if any(r.outcome == "failed" for r in summary.reports) else 0


def cmd_schedule(args: argparse.Namespace) -> int:
    from scheduler.service import serve

    settings = get_settings()
    hours = args.hours or settings.scrape_interval_hours
    print(f"Scraping every {hours:g} h ({'first cycle now' if not args.no_initial_run else 'first cycle in one interval'}). "
          "Ctrl+C stops after the running cycle.")
    serve(_runner(), hours, run_now=not args.no_initial_run)
    return 0


def cmd_scheduler_status(_: argparse.Namespace) -> int:
    from scheduler.runner import CycleLock, _pid_alive, read_status

    runner = _runner()
    status = read_status(runner.status_path)
    lock = CycleLock(runner.lock_path)
    locked = runner.lock_path.exists() and not lock._is_stale()
    state = status.get("scheduler", "never started")
    if state == "running" and not _pid_alive(int(status.get("scheduler_pid") or -1)):
        state = "not running (the process ended without a clean stop)"
    print(f"Scheduler: {state}   interval: {status.get('interval_hours', '-')} h")
    print(f"Next run:  {status.get('next_run_at') or '-'}")
    print(f"Cycle running now: {'yes (' + str(status.get('current_run_id')) + ')' if locked else 'no'}")
    last = status.get("last_cycle")
    if last:
        print(f"Last cycle: {last['started_at']} -> {last['finished_at']} ({(last['seconds'] or 0) / 60:.1f} min)")
        print(f"  outcomes: {last['outcomes']}  new: {last['new_jobs']}  updated: {last['updated_jobs']}  closed: {last['closed_jobs']}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from datetime import date as _date

    from database.search import JobFilters, search_jobs
    from exports.exporter import export_file

    filters = JobFilters(
        text=" ".join(args.text or []),
        companies=args.company or (),
        categories=args.category or (),
        experience_levels=args.experience or (),
        cities=args.city or (),
        status=args.status,
        posted_from=_date.fromisoformat(args.posted_from) if args.posted_from else None,
        discovered_since=datetime.now(timezone.utc) - timedelta(hours=args.new_hours) if args.new_hours else None,
        exclude_baseline=bool(args.new_hours),
    )
    db = _db()
    with db.session() as session:
        rows = search_jobs(session, filters)
    path = export_file(rows, Path(args.path), filters)
    print(f"Exported {len(rows)} jobs to {path.resolve()}")
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    import subprocess
    import sys

    _db()  # make sure the schema is current before the dashboard opens it
    app = Path(__file__).resolve().parent / "dashboard" / "app.py"
    # Headless mode skips Streamlit's first-run e-mail prompt (which otherwise blocks the terminal);
    # the browser is opened here instead.
    command = [sys.executable, "-m", "streamlit", "run", str(app), "--server.port", str(args.port),
               "--server.address", args.address, "--server.headless", "true",
               "--browser.gatherUsageStats", "false"]
    url = f"http://localhost:{args.port}"
    print(f"Dashboard: {url}  (Ctrl+C to stop)")
    process = subprocess.Popen(command)
    if not args.no_browser:
        import threading
        import webbrowser

        threading.Timer(3.0, webbrowser.open, args=(url,)).start()
    try:
        return process.wait()
    except KeyboardInterrupt:
        process.terminate()
        return 0


def cmd_notify(args: argparse.Namespace) -> int:
    from notifications.channels import DeliveryError
    from notifications.notifier import Notifier

    settings = get_settings()
    notifier = Notifier(_db(), settings)
    for name, channel in notifier.channels.items():
        print(f"{name:<9} {'configured' if channel.configured() else 'not configured'}")
    if args.test:
        try:
            notifier.test_message(args.test)
        except DeliveryError as exc:
            print(f"Test message failed: {exc}")
            return 1
        print(f"Test message sent via {args.test}.")
        return 0
    results = notifier.send(dry_run=args.dry_run)
    if not results:
        print("No alerts pending (no active watch list with alerts on, or no new matching jobs).")
    for r in results:
        print(f"{r.channel:<9} {r.status:<16} jobs={r.jobs} pending={r.pending} {r.error}")
    return 1 if any(r.status == "failed" for r in results) else 0


def cmd_toggle(args: argparse.Namespace) -> int:
    get_scraper(args.key)
    db = _db()
    with db.session() as session:
        JobRepository(session).set_company_enabled(args.key, args.enable)
    print(f"{args.key}: {'enabled' if args.enable else 'disabled'}")
    return 0


def cmd_robots(args: argparse.Namespace) -> int:
    http = HttpClient(get_settings())
    try:
        allowed = http.is_allowed(args.url)
    finally:
        http.close()
    print(f"{'ALLOWED' if allowed else 'DISALLOWED'}  {args.url}")
    return 0 if allowed else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Multi-MNC Job Tracker (India)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="create/upgrade the database").set_defaults(func=cmd_init_db)
    sub.add_parser("companies", help="list companies and their status").set_defaults(func=cmd_companies)
    sub.add_parser("stats", help="summarize stored jobs").set_defaults(func=cmd_stats)
    sub.add_parser("reclassify", help="re-run India filter and classifiers on stored jobs").set_defaults(
        func=cmd_reclassify
    )

    scrape = sub.add_parser("scrape", help="scrape once and store results")
    scrape.add_argument("-c", "--company", action="append", help="company key (repeatable); default: all enabled+active")
    scrape.add_argument("-n", "--max-jobs", type=int, default=None, help="stop each company after N jobs (testing)")
    scrape.set_defaults(func=cmd_scrape)

    once = sub.add_parser("run-once", help="run one full scrape cycle now")
    once.add_argument("-c", "--company", action="append", help="limit to these companies (repeatable)")
    once.add_argument("-n", "--max-jobs", type=int, help="stop each company after N jobs (testing)")
    once.set_defaults(func=cmd_run_once)

    schedule = sub.add_parser("schedule", help="run a scrape cycle every SCRAPE_INTERVAL_HOURS until stopped")
    schedule.add_argument("--hours", type=float, help="override the interval")
    schedule.add_argument("--no-initial-run", action="store_true", help="wait one interval before the first cycle")
    schedule.set_defaults(func=cmd_schedule)

    sub.add_parser("scheduler-status", help="last cycle and next planned run").set_defaults(func=cmd_scheduler_status)

    export = sub.add_parser("export", help="export jobs to .xlsx or .csv")
    export.add_argument("path", help="output file, ending in .xlsx or .csv")
    export.add_argument("-t", "--text", action="append", help="words to search in title, skills, description")
    export.add_argument("-c", "--company", action="append", help="company key (repeatable)")
    export.add_argument("--category", action="append", help="job category (repeatable)")
    export.add_argument("--experience", action="append", help='experience level, e.g. "2-4 Years" (repeatable)')
    export.add_argument("--city", action="append", help="city (repeatable)")
    export.add_argument("--status", choices=["active", "closed", "all"], default="active")
    export.add_argument("--posted-from", help="YYYY-MM-DD")
    export.add_argument("--new-hours", type=int, help="only jobs first found in the last N hours (no initial import)")
    export.set_defaults(func=cmd_export)

    dash = sub.add_parser("dashboard", help="open the Streamlit dashboard")
    dash.add_argument("--port", type=int, default=8501)
    dash.add_argument("--address", default="localhost", help="localhost keeps it private to this computer")
    dash.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    dash.set_defaults(func=cmd_dashboard)

    notify = sub.add_parser("notify", help="send pending watch-list alerts now")
    notify.add_argument("--dry-run", action="store_true", help="show what would be sent without sending")
    notify.add_argument("--test", choices=["telegram", "email"], help="send a test message on one channel")
    notify.set_defaults(func=cmd_notify)

    report = sub.add_parser("report", help="new, recently posted, changed and closed jobs")
    report.add_argument("--hours", type=int, default=24, help="look-back window (default 24)")
    report.add_argument("--limit", type=int, default=15, help="rows per section")
    report.set_defaults(func=cmd_report)

    for name, enable in (("enable", True), ("disable", False)):
        toggle = sub.add_parser(name, help=f"{name} a company's scraper")
        toggle.add_argument("key")
        toggle.set_defaults(func=cmd_toggle, enable=enable)

    robots = sub.add_parser("robots", help="check robots.txt for a URL")
    robots.add_argument("url")
    robots.set_defaults(func=cmd_robots)
    return parser


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    setup_logging(settings.log_dir, settings.log_level)
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
