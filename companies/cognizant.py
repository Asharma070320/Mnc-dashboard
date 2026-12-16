"""Cognizant: the official XML job feed published at careers.cognizant.com (robots.txt: Allow /).

The feed contains Cognizant jobs worldwide in one document; the engine keeps the Indian ones.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Iterator

from companies.adapters.parsing import clean, html_to_text, parse_datetime
from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import ParseError

FEED_URL = "https://careers.cognizant.com/india-en/jobs/xml/?rss=true"


class CognizantScraper(BaseScraper):
    key = "cognizant"
    name = "Cognizant"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://careers.cognizant.com/india-en/jobs/"
    platform = "Radancy XML feed"
    source_url = FEED_URL
    status = IntegrationStatus.ACTIVE

    def parse_feed(self, content: bytes) -> Iterator[RawJob]:
        try:
            root = ET.fromstring(content)  # bytes, so the XML declaration's encoding is honoured
        except ET.ParseError as exc:
            raise ParseError(f"cognizant: feed is not valid XML ({exc})") from exc
        jobs = root.findall("job")
        if root.tag != "source":
            raise ParseError(f"cognizant: unexpected feed root <{root.tag}>")
        for node in jobs:
            def text(tag: str, node: ET.Element = node) -> str | None:
                return clean(node.findtext(tag))

            city, state, country = text("city"), text("state"), text("country")
            remote_type = text("remotetype")
            posted = parse_datetime(text("date"))
            description_html = node.findtext("description")
            yield RawJob(
                company=self.name,
                title=text("title") or "",
                job_id=text("requisitionid") or text("referencenumber"),
                location=", ".join(part for part in (city, state, country) if part) or None,
                city=city.title() if city and city.isupper() else city,
                state=state,
                country=country,
                description=description_html,
                employment_type=text("jobtype"),
                date_posted=posted.date() if posted else None,
                apply_url=text("url"),
                source_url=text("url"),
                last_updated=parse_datetime(text("lastactivitydate")),
                remote=(remote_type.lower() == "fully remote") if remote_type else None,
                extra={
                    "remote_type": remote_type,
                    "category": text("category"),
                    "description_text": html_to_text(description_html),
                },
            )

    def fetch_jobs(self) -> Iterator[RawJob]:
        response = self.http.get(FEED_URL, headers={"Accept": "application/xml, text/xml"})
        for job in self.parse_feed(response.content):
            if job.job_id:
                self.mark_listed(job.job_id)
            yield job
        self.listing_complete = True
