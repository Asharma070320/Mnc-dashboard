"""Phase 11: the command-line interface (offline commands only; no network)."""

import logging
from datetime import datetime, timedelta, timezone

import openpyxl
import pandas as pd
import pytest

import config.settings as settings_module
import main
from database.db import Database
from database.repository import JobRepository
from engine.enrichment import classify
from engine.india_locations import expand_state_code, find_states, state_from_location
from engine.preferences import Preference, save_preference
from tests.test_database import njob

NOW = datetime.now(timezone.utc)


@pytest.fixture
def cli(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "SMTP_HOST", "EMAIL_FROM", "EMAIL_TO"):
        monkeypatch.setenv(name, "")
    monkeypatch.setattr(settings_module, "_settings", None)
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    assert main.main(["init-db"]) == 0
    db = Database(url)
    with db.session() as s:
        repo = JobRepository(s)
        wipro = repo.get_company("wipro")
        repo.save_jobs(wipro, [classify(njob("R1", date_posted=None))], now=NOW - timedelta(days=2))
        wipro.initial_import_done = True
        repo.save_jobs(wipro, [classify(njob("R2", title="Python Developer", location="Hyderabad, Telangana, India",
                                             city="Hyderabad", description="<p>Python, Django</p>"))],
                       now=NOW - timedelta(hours=1))
    yield db
    for handler in root.handlers:
        if handler not in saved[0]:
            handler.close()
    root.handlers[:], root.level = saved
    db.engine.dispose()
    monkeypatch.setattr(settings_module, "_settings", None)


def test_companies_lists_all_25_with_status(cli, capsys):
    assert main.main(["companies"]) == 0
    out = capsys.readouterr().out
    assert "accenture" in out and "intel" in out and "19 active, 6 unavailable (25 total)" in out


def test_stats_and_report(cli, capsys):
    assert main.main(["stats"]) == 0
    assert main.main(["report", "--hours", "24"]) == 0
    out = capsys.readouterr().out
    assert "Python Developer" in out


def test_export_xlsx_and_csv_with_filters(cli, tmp_path, capsys):
    xlsx, csv = tmp_path / "out" / "jobs.xlsx", tmp_path / "jobs.csv"
    assert main.main(["export", str(xlsx)]) == 0
    assert openpyxl.load_workbook(xlsx)["Jobs"].max_row == 3
    assert main.main(["export", str(csv), "-t", "django", "--city", "Hyderabad"]) == 0
    frame = pd.read_csv(csv, encoding="utf-8-sig")
    assert frame["Job Title"].tolist() == ["Python Developer"] and frame["State"].tolist() == ["Telangana"]
    assert main.main(["export", str(csv), "--new-hours", "24"]) == 0
    assert pd.read_csv(csv, encoding="utf-8-sig")["Job ID"].tolist() == ["R2"]  # baseline job excluded


def test_disable_and_enable_company(cli, capsys):
    assert main.main(["disable", "wipro"]) == 0
    with cli.session() as s:
        assert JobRepository(s).get_company("wipro").enabled is False
    assert main.main(["enable", "wipro"]) == 0
    with cli.session() as s:
        assert JobRepository(s).get_company("wipro").enabled is True


def test_unknown_company_is_rejected(cli):
    with pytest.raises(KeyError):
        main.main(["disable", "not-a-company"])


def test_notify_dry_run_and_unconfigured_test_message(cli, capsys):
    with cli.session() as s:
        save_preference(s, Preference("Python", keywords=["python"], notify_telegram=True))
    assert main.main(["notify", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "not configured" in out and "dry run" in out and "jobs=1" in out
    assert main.main(["notify", "--test", "telegram"]) == 1
    assert "not configured" in capsys.readouterr().out


def test_scheduler_status_without_any_cycle(cli, capsys):
    assert main.main(["scheduler-status"]) == 0
    assert capsys.readouterr().out.strip()


def test_reclassify_keeps_jobs(cli, capsys):
    assert main.main(["reclassify"]) == 0
    with cli.session() as s:
        from database.search import JobFilters, count_jobs

        assert count_jobs(s, JobFilters()) == 2


@pytest.mark.parametrize("location, state", [
    ("Pune, Maharashtra, India", "Maharashtra"),
    ("Bengaluru, Karnataka", "Karnataka"),
    ("New Delhi, Delhi, India", "Delhi"),
    ("Bengaluru, Karnataka; Chennai, Tamil Nadu", None),  # two states: don't pick one
    ("Pune, India", None),  # not written: not inferred from the city
    (None, None),
])
def test_state_is_read_only_when_written(location, state):
    assert state_from_location(location) == state


def test_find_states_order_and_dedupe():
    assert find_states("Hyderabad, Telangana / Telangana; Kochi, Kerala") == ["Telangana", "Kerala"]


def test_state_codes_expand_only_for_india():
    assert expand_state_code("KA", "India") == "Karnataka"
    assert expand_state_code("TN", "United States") == "TN"  # Tennessee
    assert expand_state_code("Karnataka", "India") == "Karnataka"
