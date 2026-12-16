"""Phase 10: watch-list alerts over Telegram and email (fake transports, no real messages)."""

import json
import smtplib
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from config.settings import Settings
from database.models import NotificationLog
from database.repository import JobRepository
from engine.enrichment import classify
from engine.preferences import Preference, save_preference
from notifications.channels import TELEGRAM_LIMIT, DeliveryError, EmailChannel, Message, TelegramChannel
from notifications.notifier import MAX_JOBS_PER_DIGEST, Notifier, build_message
from tests.helpers import make_response
from tests.test_database import njob

NOW = datetime.now(timezone.utc)
TOKEN = "123456:SECRET-TOKEN"
SETTINGS = replace(Settings(), telegram_bot_token=TOKEN, telegram_chat_id="42", smtp_host="smtp.test",
                   email_from="tracker@test", email_to=["me@test"], smtp_password="pw-secret")


class FakeChannel:
    def __init__(self, name, fail=False, configured=True):
        self.name, self.fail, self._configured, self.sent = name, fail, configured, []

    def configured(self):
        return self._configured

    def send(self, message):
        if self.fail:
            raise DeliveryError(f"{self.name} down")
        self.sent.append(message)


def add_jobs(db, *specs, baseline=False, when=None):
    with db.session() as s:
        repo = JobRepository(s)
        company = repo.get_company("wipro")
        company.initial_import_done = not baseline
        repo.save_jobs(company, [classify(njob(i, **kw)) for i, kw in specs], now=when or NOW - timedelta(hours=1))


def watch(db, name="Java", **kw):
    kw.setdefault("keywords", ["java"])
    kw.setdefault("notify_telegram", True)
    with db.session() as s:
        return save_preference(s, Preference(name, **kw))


def notifier(db, **channels):
    channels = channels or {"telegram": FakeChannel("telegram"), "email": FakeChannel("email")}
    return Notifier(db, SETTINGS, channels)


def logs(db):
    with db.session() as s:
        return sorted((l.job_id, l.channel, l.status, l.attempts) for l in s.scalars(select(NotificationLog)))


# --- planning and dedup -------------------------------------------------------------


def test_new_matching_job_is_sent_once(db):
    add_jobs(db, ("R1", {}), ("R2", {"title": "SAP Consultant", "description": "<p>SAP FICO</p>"}))
    watch(db)
    n = notifier(db)
    results = n.send()
    assert [(r.channel, r.status, r.jobs) for r in results] == [("telegram", "sent", 1)]
    message = n.channels["telegram"].sent[0]
    assert "Java Developer" in message.telegram_parts[0] and "SAP" not in message.telegram_parts[0]
    assert n.send() == []  # nothing new: no second message
    assert len(n.channels["telegram"].sent) == 1 and [l[2:] for l in logs(db)] == [("sent", 1)]


def test_job_matching_several_watch_lists_is_sent_once_naming_all(db):
    add_jobs(db, ("R1", {}))
    watch(db, "Java")
    watch(db, "Pune", keywords=[], cities=["Pune"])
    n = notifier(db)
    n.send()
    part = n.channels["telegram"].sent[0].telegram_parts[0]
    assert part.count("Java Developer") == 1 and "Java, Pune" in part


def test_initial_import_and_duplicates_never_alert(db):
    add_jobs(db, ("R1", {}), baseline=True)
    add_jobs(db, ("R2", {}))  # same title, place and description as R1: probable duplicate
    watch(db)
    assert notifier(db).send() == []


def test_channels_follow_watch_list_switches(db):
    add_jobs(db, ("R1", {}))
    watch(db, notify_telegram=False, notify_email=True)
    n = notifier(db)
    assert [(r.channel, r.status) for r in n.send()] == [("email", "sent")]
    assert n.channels["telegram"].sent == []


def test_inactive_or_silent_watch_lists_send_nothing(db):
    add_jobs(db, ("R1", {}))
    watch(db, "off", active=False)
    watch(db, "silent", notify_telegram=False)
    assert notifier(db).send() == []


def test_failed_delivery_is_retried_up_to_the_limit(db):
    add_jobs(db, ("R1", {}))
    watch(db)
    broken = notifier(db, telegram=FakeChannel("telegram", fail=True))
    for attempt in (1, 2, 3):
        result = broken.send()
        assert result[0].status == "failed" and "down" in result[0].error
        assert logs(db)[0][2:] == ("failed", attempt)
    assert broken.send() == []  # NOTIFY_MAX_ATTEMPTS reached


def test_failure_then_success_marks_sent(db):
    add_jobs(db, ("R1", {}))
    watch(db)
    notifier(db, telegram=FakeChannel("telegram", fail=True)).send()
    working = notifier(db, telegram=FakeChannel("telegram"))
    assert working.send()[0].status == "sent"
    assert logs(db)[0][2:] == ("sent", 2)


def test_unconfigured_channel_records_nothing_so_jobs_stay_pending(db):
    add_jobs(db, ("R1", {}))
    watch(db)
    result = notifier(db, telegram=FakeChannel("telegram", configured=False)).send()
    assert result[0].status == "not configured" and logs(db) == []
    assert notifier(db).send()[0].status == "sent"


def test_old_jobs_fall_outside_the_retry_window(db):
    add_jobs(db, ("R1", {}), when=NOW - timedelta(hours=SETTINGS.notify_retry_hours + 1))
    watch(db)
    assert notifier(db).send() == []


def test_dry_run_sends_and_records_nothing(db):
    add_jobs(db, ("R1", {}))
    watch(db)
    n = notifier(db)
    assert n.send(dry_run=True)[0].status == "dry run"
    assert n.channels["telegram"].sent == [] and logs(db) == []


def test_digest_is_capped_and_the_rest_waits(db):
    specs = [(f"R{i}", {"title": f"Java Developer {i}", "description": f"<p>Java role number {i}</p>"})
             for i in range(MAX_JOBS_PER_DIGEST + 5)]
    add_jobs(db, *specs)
    watch(db)
    n = notifier(db)
    first = n.send()[0]
    assert (first.jobs, first.pending) == (MAX_JOBS_PER_DIGEST, 5)
    assert all(len(part) <= TELEGRAM_LIMIT for part in n.channels["telegram"].sent[0].telegram_parts)
    assert n.send()[0].jobs == 5


def test_after_cycle_hook_skips_skipped_cycles(db):
    add_jobs(db, ("R1", {}))
    watch(db)
    n = notifier(db)
    n.after_cycle(type("S", (), {"skipped_reason": "locked"})())
    assert n.channels["telegram"].sent == []
    n.after_cycle(type("S", (), {"skipped_reason": ""})())
    assert len(n.channels["telegram"].sent) == 1


# --- message formatting -------------------------------------------------------------


def test_message_escapes_html_and_handles_missing_values(db):
    add_jobs(db, ("R1", {"title": "C++ <Lead> & Architect", "date_posted": None,
                         "description": "<p>C++ & Java, 5+ years of experience</p>"}))
    watch(db)
    alerts = notifier(db).plan()["telegram"]
    message = build_message(alerts)
    part = message.telegram_parts[0]
    assert "C++ &lt;Lead&gt; &amp; Architect" in part and "Posting date not published" in part
    assert "5+ years" in part and 'href="https://x/R1"' in part
    assert "C++ &lt;Lead&gt;" in message.html and "posted not published" in message.text


# --- transports ---------------------------------------------------------------------


class FakeHttp:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_telegram_posts_html_and_waits_on_flood_control():
    flood = make_response(429, json.dumps({"ok": False, "parameters": {"retry_after": 3}}), "application/json")
    ok = make_response(200, json.dumps({"ok": True}), "application/json")
    http, sleeps = FakeHttp([flood, ok, ok]), []
    channel = TelegramChannel(SETTINGS, session=http, sleep=sleeps.append)
    channel.send(Message("s", "t", ["part 1", "part 2"], "<p>h</p>"))
    assert [c[1]["text"] for c in http.calls] == ["part 1", "part 1", "part 2"]
    assert http.calls[0][1]["parse_mode"] == "HTML" and http.calls[0][1]["chat_id"] == "42"
    assert 3 in sleeps


def test_telegram_errors_never_contain_the_token():
    import requests

    http = FakeHttp([requests.ConnectionError(f"https://api.telegram.org/bot{TOKEN}/sendMessage failed")] * 3)
    with pytest.raises(DeliveryError) as info:
        TelegramChannel(SETTINGS, session=http, sleep=lambda s: None).send(Message("s", "t", ["x"], ""))
    assert TOKEN not in str(info.value) and "***" in str(info.value)
    denied = FakeHttp([make_response(401, json.dumps({"description": "Unauthorized"}), "application/json")])
    with pytest.raises(DeliveryError, match="401"):
        TelegramChannel(SETTINGS, session=denied, sleep=lambda s: None).send(Message("s", "t", ["x"], ""))


def test_settings_repr_hides_secrets():
    assert TOKEN not in repr(SETTINGS) and "pw-secret" not in repr(SETTINGS)


class FakeSMTP:
    instances = []

    def __init__(self, host, port):
        self.host, self.port, self.actions = host, port, []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.actions.append("starttls")

    def login(self, user, password):
        if password == "wrong":
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials pw wrong")
        self.actions.append(("login", user))

    def send_message(self, mail):
        self.actions.append(("send", mail["To"], mail["Subject"], mail.is_multipart()))


def test_email_uses_starttls_login_and_multipart():
    FakeSMTP.instances = []
    settings = replace(SETTINGS, smtp_username="me", email_to=["a@test", "b@test"])
    EmailChannel(settings, smtp_factory=FakeSMTP).send(Message("Subject", "text", [], "<p>html</p>"))
    smtp = FakeSMTP.instances[0]
    assert (smtp.host, smtp.port) == ("smtp.test", 587)
    assert smtp.actions == ["starttls", ("login", "me"), ("send", "a@test, b@test", "Subject", True)]


def test_email_errors_hide_the_password():
    settings = replace(SETTINGS, smtp_username="me", smtp_password="wrong")
    with pytest.raises(DeliveryError) as info:
        EmailChannel(settings, smtp_factory=FakeSMTP).send(Message("s", "t", [], "<p/>"))
    assert "wrong" not in str(info.value)


def test_channels_report_missing_configuration():
    empty = Settings()
    assert not TelegramChannel(empty).configured() and not EmailChannel(empty).configured()
    with pytest.raises(DeliveryError, match="not configured"):
        TelegramChannel(empty).send(Message("s", "t", ["x"], ""))
