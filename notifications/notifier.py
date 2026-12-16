"""New-job alerts for watch lists.

After every scrape cycle (and on `python main.py notify`):
1. Candidates are active jobs first seen within NOTIFY_RETRY_HOURS that are neither initial-import
   jobs nor probable duplicates.
2. Each active watch list with Telegram and/or email switched on picks the candidates it matches.
3. Per channel, jobs already delivered are dropped. Dedup is per job and channel (`notification_logs`),
   so a job matching three watch lists is sent once and the message names all three. Jobs whose
   earlier attempts failed are retried, up to NOTIFY_MAX_ATTEMPTS.
4. Each channel gets one digest per cycle (Telegram splits it into messages under 4,096 characters).
   At most MAX_JOBS_PER_DIGEST jobs are sent per cycle; the rest wait for the next one.
5. The outcome is recorded per job: `sent`, or `failed` with the (secret-free) error.

A channel that is not configured is skipped without recording anything, so its jobs are still pending
if it is configured within the retry window.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from config.settings import Settings
from database.db import Database
from database.models import NotificationLog
from database.search import JobFilters, JobRow, search_jobs
from engine.preferences import list_preferences, matches, matching_terms
from notifications.channels import TELEGRAM_LIMIT, Channel, DeliveryError, Message, available_channels, escape

logger = logging.getLogger(__name__)

MAX_JOBS_PER_DIGEST = 100
IST = timezone(timedelta(hours=5, minutes=30), "IST")


@dataclass
class Alert:
    job: JobRow
    watch_lists: list[str] = field(default_factory=list)
    terms: list[str] = field(default_factory=list)
    preference_id: int | None = None
    previous_attempts: int = 0


@dataclass
class ChannelResult:
    channel: str
    status: str  # sent | failed | not configured | nothing to send | dry run
    jobs: int = 0
    pending: int = 0  # matched but held back for the next cycle (digest limit)
    error: str = ""


# --- formatting ---------------------------------------------------------------------


def _years(job: JobRow) -> str:
    return f" ({job.experience_required})" if job.experience_required else ""


def _telegram_block(alert: Alert) -> str:
    job = alert.job
    place = job.city or job.location or "India"
    lines = [
        f"<b>{escape(job.title)}</b>",
        f"{escape(job.company)} · {escape(place)}" + (" · remote" if job.is_remote else ""),
        f"{escape(job.experience_level or 'Experience not specified')}{escape(_years(job))}",
    ]
    posted = f"Posted {job.date_posted:%d %b %Y}" if job.date_posted else "Posting date not published"
    link = f' · <a href="{escape(job.apply_url)}">Apply</a>' if job.apply_url else ""
    lines.append(posted + link)
    match = ", ".join(alert.watch_lists)
    if alert.terms:
        match += f" ({', '.join(alert.terms)})"
    lines.append(f"<i>Matches: {escape(match)}</i>")
    return "\n".join(lines)


def build_message(alerts: list[Alert], pending: int = 0, now: datetime | None = None) -> Message:
    now = now or datetime.now(timezone.utc)
    count = len(alerts)
    companies = sorted({a.job.company for a in alerts})
    subject = f"{count} new job{'s' if count != 1 else ''} matching your watch lists – {', '.join(companies[:4])}" + (
        "…" if len(companies) > 4 else "")
    header = f"🆕 <b>{count} new job{'s' if count != 1 else ''}</b> matching your watch lists"
    footer = f"\n\n…and {pending} more, sent after the next scrape." if pending else ""

    parts: list[str] = []
    current = header
    for alert in alerts:
        block = _telegram_block(alert)
        if len(current) + len(block) + 2 > TELEGRAM_LIMIT - 200:
            parts.append(current)
            current = "(continued)"
        current += "\n\n" + block
    parts.append(current + escape(footer) if footer else current)

    text_lines = [f"{count} new jobs matching your watch lists ({now.astimezone(IST):%d %b %Y %H:%M} IST)", ""]
    rows = []
    for alert in alerts:
        job = alert.job
        place = job.city or job.location or "India"
        level = (job.experience_level or "Experience not specified") + _years(job)
        posted = f"{job.date_posted:%d %b %Y}" if job.date_posted else "not published"
        match = ", ".join(alert.watch_lists) + (f" ({', '.join(alert.terms)})" if alert.terms else "")
        text_lines += [f"{job.title} – {job.company}, {place}", f"  {level}; posted {posted}",
                       f"  Matches: {match}", f"  {job.apply_url or ''}", ""]
        title_cell = (f'<a href="{escape(job.apply_url)}">{escape(job.title)}</a>' if job.apply_url
                      else escape(job.title))
        rows.append(f"<tr><td>{title_cell}</td><td>{escape(job.company)}</td><td>{escape(place)}</td>"
                    f"<td>{escape(level)}</td><td>{escape(posted)}</td><td>{escape(match)}</td></tr>")
    if pending:
        text_lines.append(f"…and {pending} more, sent after the next scrape.")
    html_body = (
        f"<p><b>{count} new jobs</b> matching your watch lists.</p>"
        "<table border=\"1\" cellpadding=\"6\" cellspacing=\"0\" style=\"border-collapse:collapse;font-family:sans-serif;font-size:13px\">"
        "<tr><th>Job</th><th>Company</th><th>City</th><th>Experience</th><th>Posted</th><th>Watch list</th></tr>"
        + "".join(rows) + "</table>"
        + (f"<p>…and {pending} more, sent after the next scrape.</p>" if pending else "")
        + "<p style=\"color:#666;font-size:12px\">Sent by your MNC Job Tracker. Change watch lists or alerts in the dashboard.</p>"
    )
    return Message(subject=subject, text="\n".join(text_lines), telegram_parts=parts, html=html_body)


# --- planning and sending -----------------------------------------------------------


class Notifier:
    def __init__(self, db: Database, settings: Settings, channels: dict[str, Channel] | None = None):
        self.db = db
        self.settings = settings
        self.channels = channels if channels is not None else available_channels(settings)

    def plan(self, now: datetime | None = None) -> dict[str, list[Alert]]:
        """channel -> alerts still to deliver, oldest first."""
        now = now or datetime.now(timezone.utc)
        since = now - timedelta(hours=self.settings.notify_retry_hours)
        with self.db.session() as session:
            prefs = [p for p in list_preferences(session, active_only=True) if p.notify_telegram or p.notify_email]
            if not prefs:
                return {}
            jobs = search_jobs(session, JobFilters(discovered_since=since, exclude_baseline=True,
                                                   include_duplicates=False, sort="newest discovered"))
            logs = {(log.job_id, log.channel): log for log in session.scalars(
                select(NotificationLog).where(NotificationLog.job_id.in_([j.id for j in jobs]))
            )}
            plan: dict[str, dict[int, Alert]] = {}
            for job in reversed(jobs):  # oldest first
                for pref in prefs:
                    if not matches(job, pref):
                        continue
                    for channel, wanted in (("telegram", pref.notify_telegram), ("email", pref.notify_email)):
                        if not wanted:
                            continue
                        log = logs.get((job.id, channel))
                        if log is not None and (log.status == "sent" or log.attempts >= self.settings.notify_max_attempts):
                            continue
                        alert = plan.setdefault(channel, {}).get(job.id)
                        if alert is None:
                            alert = Alert(job=job, preference_id=pref.id,
                                          previous_attempts=log.attempts if log is not None else 0)
                            plan[channel][job.id] = alert
                        alert.watch_lists.append(pref.name)
                        alert.terms = sorted(set(alert.terms) | set(matching_terms(job, pref)), key=str.lower)
        return {channel: list(alerts.values()) for channel, alerts in plan.items()}

    def _record(self, alerts: list[Alert], channel: str, status: str, error: str, now: datetime) -> None:
        with self.db.session() as session:
            existing = {log.job_id: log for log in session.scalars(select(NotificationLog).where(
                NotificationLog.channel == channel, NotificationLog.job_id.in_([a.job.id for a in alerts])))}
            for alert in alerts:
                log = existing.get(alert.job.id)
                if log is None:
                    log = NotificationLog(job_id=alert.job.id, channel=channel, attempts=0)
                    session.add(log)
                log.preference_id = alert.preference_id
                log.reason = "new job"
                log.status = status
                log.error = error or None
                log.attempts = (log.attempts or 0) + 1
                log.sent_at = now

    def send(self, dry_run: bool = False, now: datetime | None = None) -> list[ChannelResult]:
        now = now or datetime.now(timezone.utc)
        results = []
        for channel_name, alerts in self.plan(now).items():
            channel = self.channels.get(channel_name)
            batch, pending = alerts[:MAX_JOBS_PER_DIGEST], max(0, len(alerts) - MAX_JOBS_PER_DIGEST)
            if not batch:
                results.append(ChannelResult(channel_name, "nothing to send"))
                continue
            if dry_run:
                results.append(ChannelResult(channel_name, "dry run", len(batch), pending))
                continue
            if channel is None or not channel.configured():
                results.append(ChannelResult(channel_name, "not configured", 0, len(alerts)))
                continue
            message = build_message(batch, pending, now)
            try:
                channel.send(message)
            except DeliveryError as exc:
                self._record(batch, channel_name, "failed", str(exc), now)
                logger.warning("alert delivery failed", extra={"channel": channel_name, "jobs": len(batch), "error": str(exc)})
                results.append(ChannelResult(channel_name, "failed", len(batch), pending, str(exc)))
                continue
            self._record(batch, channel_name, "sent", "", now)
            logger.info("alerts sent", extra={"channel": channel_name, "jobs": len(batch), "pending": pending})
            results.append(ChannelResult(channel_name, "sent", len(batch), pending))
        return results

    def after_cycle(self, summary: Any) -> None:
        """CycleRunner hook: send alerts once the cycle's jobs are stored."""
        if getattr(summary, "skipped_reason", ""):
            return
        self.send()

    def test_message(self, channel_name: str) -> None:
        """Send a short test message (used by `python main.py notify --test`)."""
        channel = self.channels[channel_name]
        text = "✅ MNC Job Tracker test message: this channel is set up correctly."
        channel.send(Message(subject="MNC Job Tracker: test message", text=text, telegram_parts=[text],
                             html=f"<p>{escape(text)}</p>"))


def recent_alerts(db: Database, limit: int = 50) -> list[dict[str, Any]]:
    from database.models import Company, Job

    with db.session() as session:
        rows = session.execute(
            select(NotificationLog, Job.title, Company.name).join(Job, Job.id == NotificationLog.job_id)
            .join(Company, Company.id == Job.company_id).order_by(NotificationLog.sent_at.desc()).limit(limit)
        ).all()
        return [{"When": log.sent_at, "Channel": log.channel, "Status": log.status, "Attempts": log.attempts,
                 "Job": title, "Company": company, "Error": log.error or ""} for log, title, company in rows]
