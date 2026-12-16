"""Avature career sites (server-rendered): Deloitte USI (usijobs.deloitte.com).

Search pages list 10 jobs as `article.article--result` (with `data-total`), paged by `jobOffset`.
Job pages hold the description in `.article__content` blocks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup


@dataclass(frozen=True)
class AvatureRow:
    job_id: str
    url: str
    title: str
    subtitle: list[str]  # e.g. ["Deloitte I Deloitte US – India Offices", "<legal entity>", "Hyderabad, Telangana, India"]

    @property
    def location(self) -> str | None:
        return self.subtitle[-1] if self.subtitle else None


def parse_search(html: str) -> tuple[list[AvatureRow], int | None]:
    soup = BeautifulSoup(html, "lxml")
    rows: list[AvatureRow] = []
    total = None
    for article in soup.select("article.article--result"):
        if total is None and article.get("data-total", "").isdigit():
            total = int(article["data-total"])
        link = article.select_one(".article__header__text__title a[href]")
        if link is None:
            continue
        match = re.search(r"/(\d+)/?$", link["href"])
        if not match:
            continue
        subtitle = [s.get_text(" ", strip=True) for s in article.select(".article__header__text__subtitle span")]
        rows.append(AvatureRow(match.group(1), link["href"], link.get_text(" ", strip=True), [s for s in subtitle if s]))
    return rows, total


_SKIP_BLOCK = re.compile(r"^(apply now|share this job|requisition code)", re.I)


def parse_job(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    title = soup.select_one(".article__header__text__title")
    blocks = [
        b for b in soup.select(".article__content")
        if b.get_text(strip=True) and not _SKIP_BLOCK.match(b.get_text(" ", strip=True))
    ]
    main = max(blocks, key=lambda b: len(b.get_text()), default=None)
    code = re.search(r"Requisition code:\s*(\S+)", soup.get_text(" ", strip=True))
    return {
        "title": title.get_text(" ", strip=True) if title else None,
        "description_html": str(main) if main else None,
        "requisition_code": code.group(1) if code else None,
    }
