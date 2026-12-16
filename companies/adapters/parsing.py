"""Small parsing helpers shared by scrapers. None of them guess: unparseable input gives None."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from bs4 import BeautifulSoup


def html_to_text(html: str | None) -> str | None:
    """Plain text from an HTML fragment, keeping line breaks between blocks."""
    if not html:
        return None
    soup = BeautifulSoup(html, "lxml")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    text = soup.get_text("\n")
    lines = [re.sub(r"[ \t\xa0]+", " ", line).strip() for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    return cleaned or None


def clean(value) -> str | None:
    """Strip a scalar value; empty strings and the literal 'None' become None."""
    if value is None:
        return None
    text = str(value).strip()
    return None if text in ("", "None", "null") else text


_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%y", "%m/%d/%Y", "%d/%m/%Y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d-%b-%Y")


def parse_date(value: str | None, formats: tuple[str, ...] = _DATE_FORMATS) -> date | None:
    """Parse a date in one of the given formats (order matters for ambiguous ones)."""
    value = clean(value)
    if not value:
        return None
    value = value.split("T")[0] if re.match(r"\d{4}-\d{2}-\d{2}T", value) else value
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def parse_datetime(value: str | None) -> datetime | None:
    """ISO-8601 or RFC-822 timestamps (as used by JSON APIs and RSS feeds), returned in UTC."""
    value = clean(value)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


_RELATIVE_RE = re.compile(r"posted\s+(today|yesterday|(\d+)\s+days?\s+ago)", re.I)


def parse_relative_posted(text: str | None, today: date | None = None) -> date | None:
    """'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago' -> date.

    Open-ended values such as 'Posted 30+ Days Ago' return None because the exact date is unknown.
    """
    if not text:
        return None
    match = _RELATIVE_RE.search(text)
    if not match or "+" in text:
        return None
    today = today or datetime.now(timezone.utc).date()
    word = match.group(1).lower()
    if word == "today":
        return today
    if word == "yesterday":
        return today - timedelta(days=1)
    return today - timedelta(days=int(match.group(2)))


def split_list(text: str | None, separators: str = r"[,;|/]") -> list[str] | None:
    """Split a delimited list into trimmed items; None when nothing is left."""
    if not text:
        return None
    items = [item.strip(" .\t") for item in re.split(separators, text)]
    items = [item for item in items if item]
    return items or None
