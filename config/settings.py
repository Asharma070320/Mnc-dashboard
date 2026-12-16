"""Application settings, loaded from environment variables (and a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")


def _env_str(name: str, default: str) -> str:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    return int(value) if value not in (None, "") else default


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    return float(value) if value not in (None, "") else default


def _env_list(name: str) -> list[str]:
    value = os.getenv(name, "")
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    # Scheduling
    scrape_interval_hours: float = 6
    # Companies scraped at the same time in one cycle (each has its own host, so pacing is unchanged).
    scrape_workers: int = 4

    # Storage
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'jobs.db').as_posix()}"
    data_dir: Path = PROJECT_ROOT / "data"
    log_dir: Path = PROJECT_ROOT / "logs"
    log_level: str = "INFO"

    # HTTP behaviour
    user_agent: str = "MultiMNCJobTracker/0.1 (+personal job-tracking tool)"
    request_timeout: float = 30.0
    min_request_interval: float = 2.0  # seconds between requests to the same host
    max_retries: int = 3
    backoff_base: float = 2.0  # seconds; grows exponentially per retry
    max_backoff: float = 60.0
    robots_cache_ttl: int = 6 * 3600  # seconds
    # Detail pages fetched per company per run (new or changed jobs only). The rest are
    # fetched on later runs, which keeps first runs on large sites polite and bounded.
    max_detail_fetches_per_company: int = 1500
    # A job is marked closed after this many consecutive complete listings without it.
    close_after_missed_runs: int = 2
    # Safety valve: if one run would close more than this share of a company's active jobs,
    # treat it as a source glitch and close nothing.
    max_close_fraction: float = 0.5

    # Notifications (credentials come only from the environment)
    # Secrets use repr=False so they never appear when settings are printed or logged.
    telegram_bot_token: str = field(default="", repr=False)
    telegram_chat_id: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: str = "starttls"  # starttls (port 587) | ssl (port 465) | none
    smtp_username: str = ""
    smtp_password: str = field(default="", repr=False)
    email_from: str = ""
    email_to: list[str] = field(default_factory=list)
    # Failed alerts are retried on later cycles for jobs first seen within this many hours.
    notify_retry_hours: int = 72
    notify_max_attempts: int = 3

    @classmethod
    def from_env(cls) -> "Settings":
        defaults = cls()
        return cls(
            scrape_interval_hours=_env_float("SCRAPE_INTERVAL_HOURS", defaults.scrape_interval_hours),
            scrape_workers=_env_int("SCRAPE_WORKERS", defaults.scrape_workers),
            database_url=_env_str("DATABASE_URL", defaults.database_url),
            data_dir=Path(_env_str("DATA_DIR", str(defaults.data_dir))),
            log_dir=Path(_env_str("LOG_DIR", str(defaults.log_dir))),
            log_level=_env_str("LOG_LEVEL", defaults.log_level).upper(),
            user_agent=_env_str("USER_AGENT", defaults.user_agent),
            request_timeout=_env_float("REQUEST_TIMEOUT", defaults.request_timeout),
            min_request_interval=_env_float("MIN_REQUEST_INTERVAL", defaults.min_request_interval),
            max_retries=_env_int("MAX_RETRIES", defaults.max_retries),
            backoff_base=_env_float("BACKOFF_BASE", defaults.backoff_base),
            max_backoff=_env_float("MAX_BACKOFF", defaults.max_backoff),
            robots_cache_ttl=_env_int("ROBOTS_CACHE_TTL", defaults.robots_cache_ttl),
            close_after_missed_runs=_env_int("CLOSE_AFTER_MISSED_RUNS", defaults.close_after_missed_runs),
            max_close_fraction=_env_float("MAX_CLOSE_FRACTION", defaults.max_close_fraction),
            max_detail_fetches_per_company=_env_int(
                "MAX_DETAIL_FETCHES_PER_COMPANY", defaults.max_detail_fetches_per_company
            ),
            telegram_bot_token=_env_str("TELEGRAM_BOT_TOKEN", ""),
            telegram_chat_id=_env_str("TELEGRAM_CHAT_ID", ""),
            smtp_host=_env_str("SMTP_HOST", ""),
            smtp_port=_env_int("SMTP_PORT", defaults.smtp_port),
            smtp_security=_env_str("SMTP_SECURITY", defaults.smtp_security).lower(),
            smtp_username=_env_str("SMTP_USERNAME", ""),
            smtp_password=_env_str("SMTP_PASSWORD", ""),
            email_from=_env_str("EMAIL_FROM", ""),
            email_to=_env_list("EMAIL_TO"),
            notify_retry_hours=_env_int("NOTIFY_RETRY_HOURS", defaults.notify_retry_hours),
            notify_max_attempts=_env_int("NOTIFY_MAX_ATTEMPTS", defaults.notify_max_attempts),
        )


_settings: Settings | None = None


def get_settings() -> Settings:
    """Return the process-wide settings (loaded once)."""
    global _settings
    if _settings is None:
        _settings = Settings.from_env()
    return _settings
