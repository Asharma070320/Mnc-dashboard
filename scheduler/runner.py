"""One scrape cycle: every enabled, active company, a few at a time.

* **No overlap:** a lock file (`data/scrape.lock`) stops a second cycle, e.g. a manual `run-once`
  while the scheduler is mid-cycle, or a second scheduler process. A lock left by a crashed process is
  taken over once its PID is gone, or after `STALE_LOCK_HOURS`.
* **Parallel but polite:** companies run in a small thread pool (`SCRAPE_WORKERS`, default 4). Each
  company gets its own HTTP client, and companies use different hosts, so per-host pacing is unchanged.
  Without this, first imports of the large sites (Workday at 8 s a request) would outlast the 6-hour
  interval.
* **Isolation:** one company failing never stops the others; every outcome is in `scrape_logs`.
* **Status:** a JSON status file (`data/scheduler_status.json`) records the last cycle and the next
  planned run, for the dashboard.
* **Hooks:** `after_cycle` callbacks get the cycle summary (the notifier is registered here by main.py).
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from config.settings import Settings
from core.http_client import HttpClient
from database.db import Database
from engine.pipeline import CompanyRunReport, ScrapePipeline

logger = logging.getLogger(__name__)

STALE_LOCK_HOURS = 12


class CycleAlreadyRunning(RuntimeError):
    pass


@dataclass
class CycleSummary:
    run_id: str
    started_at: datetime
    finished_at: datetime | None = None
    reports: list[CompanyRunReport] = field(default_factory=list)
    skipped_reason: str = ""

    @property
    def outcomes(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for report in self.reports:
            counts[report.outcome] = counts.get(report.outcome, 0) + 1
        return counts

    @property
    def new_jobs(self) -> int:
        return sum(r.new - r.baseline_new for r in self.reports)

    def to_json(self) -> dict:
        return {
            "run_id": self.run_id,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "seconds": round((self.finished_at - self.started_at).total_seconds(), 1) if self.finished_at else None,
            "outcomes": self.outcomes,
            "new_jobs": self.new_jobs,
            "updated_jobs": sum(r.updated for r in self.reports),
            "closed_jobs": sum(r.closed for r in self.reports),
            "skipped_reason": self.skipped_reason,
            "companies": [
                {k: v for k, v in asdict(r).items() if k not in ("new_job_ids", "updated_job_ids")}
                for r in self.reports
            ],
        }


# --- lock ---------------------------------------------------------------------------


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        exit_code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return exit_code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class CycleLock:
    """Exclusive lock file holding the owner's PID and start time."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time,
                 pid_alive: Callable[[int], bool] = _pid_alive):
        self.path = path
        self._clock = clock
        self._pid_alive = pid_alive
        self._held = False

    def _is_stale(self) -> bool:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True  # unreadable or half-written: treat as abandoned
        if self._clock() - float(data.get("created", 0)) > STALE_LOCK_HOURS * 3600:
            return True
        return not self._pid_alive(int(data.get("pid", -1)))

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if not self._is_stale():
                    raise CycleAlreadyRunning(f"another scrape cycle holds {self.path}") from None
                logger.warning("removing stale scrape lock", extra={"path": str(self.path)})
                self.path.unlink(missing_ok=True)
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump({"pid": os.getpid(), "created": self._clock()}, handle)
            self._held = True
            return
        raise CycleAlreadyRunning(f"could not take {self.path}")

    def release(self) -> None:
        if self._held:
            self.path.unlink(missing_ok=True)
            self._held = False

    def __enter__(self) -> "CycleLock":
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()


# --- cycle --------------------------------------------------------------------------


def write_status(path: Path, **values) -> None:
    """Merge values into the status file (written atomically)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        status = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        status = {}
    status.update(values)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)


def read_status(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class CycleRunner:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        http_factory: Callable[[Settings], HttpClient] = HttpClient,
        after_cycle: Iterable[Callable[[CycleSummary], None]] = (),
    ):
        self.db = db
        self.settings = settings
        self.http_factory = http_factory
        self.after_cycle = list(after_cycle)
        self.lock_path = Path(settings.data_dir) / "scrape.lock"
        self.status_path = Path(settings.data_dir) / "scheduler_status.json"

    def _run_company(self, key: str, run_id: str, max_jobs: int | None) -> CompanyRunReport:
        http = self.http_factory(self.settings)
        try:
            return ScrapePipeline(self.db, http).run_company(key, run_id=run_id, max_jobs=max_jobs)
        except Exception as exc:  # database trouble etc.; scraper errors are already contained
            logger.exception("company run failed", extra={"company": key})
            return CompanyRunReport(company_key=key, outcome="failed", message=f"{type(exc).__name__}: {exc}")
        finally:
            http.close()

    def run(self, keys: list[str] | None = None, max_jobs: int | None = None) -> CycleSummary:
        summary = CycleSummary(run_id=uuid.uuid4().hex[:12], started_at=datetime.now(timezone.utc))
        try:
            lock = CycleLock(self.lock_path)
            lock.acquire()
        except CycleAlreadyRunning as exc:
            summary.skipped_reason = str(exc)
            summary.finished_at = datetime.now(timezone.utc)
            logger.warning("scrape cycle skipped", extra={"reason": summary.skipped_reason})
            return summary

        try:
            setup = ScrapePipeline(self.db, self.http_factory(self.settings))
            try:
                setup.sync_companies()
                keys = keys or setup.runnable_companies()
            finally:
                setup.http.close()
            write_status(self.status_path, state="running", current_run_id=summary.run_id,
                         current_started_at=summary.started_at.isoformat(), current_companies=keys)
            logger.info("scrape cycle started", extra={"run_id": summary.run_id, "companies": len(keys)})

            workers = max(1, min(self.settings.scrape_workers, len(keys) or 1))
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="scrape") as pool:
                futures = {pool.submit(self._run_company, key, summary.run_id, max_jobs): key for key in keys}
                for future in as_completed(futures):
                    summary.reports.append(future.result())
            summary.reports.sort(key=lambda r: keys.index(r.company_key))
        finally:
            summary.finished_at = datetime.now(timezone.utc)
            lock.release()

        write_status(self.status_path, state="idle", last_cycle=summary.to_json(), current_run_id=None,
                     current_started_at=None, current_companies=None)
        logger.info("scrape cycle finished", extra={k: v for k, v in summary.to_json().items() if k != "companies"})
        for hook in self.after_cycle:
            try:
                hook(summary)
            except Exception:
                logger.exception("after-cycle hook failed", extra={"hook": getattr(hook, "__name__", repr(hook))})
        return summary
