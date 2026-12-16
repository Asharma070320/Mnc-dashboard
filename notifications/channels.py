"""Delivery channels: Telegram (Bot API) and email (SMTP).

Credentials come only from settings (environment variables). They are never logged: error messages are
scrubbed of the bot token and SMTP password before they are stored or shown.
"""

from __future__ import annotations

import html
import logging
import smtplib
import ssl
import time
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Callable, Protocol

import requests

from config.settings import Settings

logger = logging.getLogger(__name__)

TELEGRAM_LIMIT = 4096  # characters per message (Bot API limit)


class DeliveryError(Exception):
    pass


@dataclass
class Message:
    subject: str
    text: str  # plain text (email body fallback)
    telegram_parts: list[str]  # HTML messages, each within TELEGRAM_LIMIT
    html: str  # email HTML body


class Channel(Protocol):
    name: str

    def configured(self) -> bool: ...

    def send(self, message: Message) -> None: ...


def scrub(text: str, *secrets: str) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


class TelegramChannel:
    name = "telegram"

    def __init__(self, settings: Settings, session: requests.Session | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.token = settings.telegram_bot_token
        self.chat_id = settings.telegram_chat_id
        self.session = session or requests.Session()
        self.sleep = sleep

    def configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def _post(self, text: str) -> None:
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload = {"chat_id": self.chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        for attempt in range(3):
            try:
                response = self.session.post(url, json=payload, timeout=20)
            except requests.RequestException as exc:
                if attempt == 2:
                    raise DeliveryError(scrub(f"Telegram request failed: {exc}", self.token)) from None
                self.sleep(2 ** attempt)
                continue
            if response.status_code == 429:  # flood control: wait as told, then retry
                try:
                    wait = float(response.json().get("parameters", {}).get("retry_after", 5))
                except ValueError:
                    wait = 5.0
                self.sleep(min(wait, 60))
                continue
            if response.status_code >= 500 and attempt < 2:
                self.sleep(2 ** attempt)
                continue
            if not response.ok:
                try:
                    detail = response.json().get("description", "")
                except ValueError:
                    detail = response.text[:200]
                raise DeliveryError(scrub(f"Telegram API error {response.status_code}: {detail}", self.token))
            return
        raise DeliveryError("Telegram kept rate-limiting the bot; will retry next cycle")

    def send(self, message: Message) -> None:
        if not self.configured():
            raise DeliveryError("Telegram is not configured (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)")
        for index, part in enumerate(message.telegram_parts):
            if index:
                self.sleep(1)  # stay well under Telegram's per-chat limits
            self._post(part)


class EmailChannel:
    name = "email"

    def __init__(self, settings: Settings, smtp_factory: Callable[..., smtplib.SMTP] | None = None):
        self.settings = settings
        self.smtp_factory = smtp_factory

    def configured(self) -> bool:
        s = self.settings
        return bool(s.smtp_host and s.email_from and s.email_to)

    def _connect(self) -> smtplib.SMTP:
        s = self.settings
        if self.smtp_factory is not None:
            return self.smtp_factory(s.smtp_host, s.smtp_port)
        if s.smtp_security == "ssl":
            return smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30, context=ssl.create_default_context())
        return smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30)

    def send(self, message: Message) -> None:
        s = self.settings
        if not self.configured():
            raise DeliveryError("email is not configured (SMTP_HOST, EMAIL_FROM, EMAIL_TO)")
        mail = EmailMessage()
        mail["Subject"] = message.subject
        mail["From"] = s.email_from
        mail["To"] = ", ".join(s.email_to)
        mail.set_content(message.text)
        mail.add_alternative(message.html, subtype="html")
        try:
            with self._connect() as smtp:
                if s.smtp_security == "starttls":
                    smtp.starttls(context=ssl.create_default_context())
                if s.smtp_username:
                    smtp.login(s.smtp_username, s.smtp_password)
                smtp.send_message(mail)
        except (smtplib.SMTPException, OSError) as exc:
            raise DeliveryError(scrub(f"email delivery failed: {exc}", s.smtp_password)) from None


def available_channels(settings: Settings) -> dict[str, Channel]:
    return {"telegram": TelegramChannel(settings), "email": EmailChannel(settings)}


def escape(value: object) -> str:
    return html.escape(str(value), quote=True)
