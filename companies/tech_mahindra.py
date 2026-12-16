"""Tech Mahindra: careers.techmahindra.com/CurrentOpportunity.aspx (server-rendered ASP.NET).

Each page shows 12 openings as cards (job code, business, role, skill set, experience range, city);
further pages are reached with the page's own pager, which posts the form back (ASP.NET
`__doPostBack`). robots.txt is absent (404), which permits crawling. Cards carry no description and
no country, so the India filter decides from the city name; "Apply/Shortlist" needs a candidate login
and is not used. Every job links to the opportunities page, since jobs have no public URL of their own.
"""

from __future__ import annotations

import re
from typing import Any, Iterator

from bs4 import BeautifulSoup

from companies.adapters.parsing import clean, split_list
from companies.base_scraper import BaseScraper, CompanyCategory, IntegrationStatus, RawJob
from core.exceptions import ParseError

URL = "https://careers.techmahindra.com/CurrentOpportunity.aspx"
MAX_PAGES = 400
_EXPERIENCE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*Years?", re.I)


def parse_cards(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    cards = []
    for code in soup.select('input[id$="_HdnJobCode"]'):
        box = code.parent
        business = box.find("span")
        role = box.find("div")
        details = box.find("p")
        fields: dict[str, str] = {}
        if details:
            for label in details.find_all("b"):
                value = label.next_sibling
                text = value.strip() if isinstance(value, str) else ""
                fields[label.get_text(strip=True)] = text.lstrip(":").strip()
        cards.append(
            {
                "job_code": code.get("value", "").strip(),
                "business": business.get_text(" ", strip=True) if business else None,
                "role": role.get_text(" ", strip=True) if role else None,
                **fields,
            }
        )
    return cards


def pager_targets(html: str) -> dict[str, str]:
    """Pager label ("2", ">>", "Last") -> postback event target."""
    soup = BeautifulSoup(html, "lxml")
    targets = {}
    for link in soup.select('a[href^="javascript:__doPostBack"]'):
        match = re.search(r"__doPostBack\('([^']+)'", link["href"])
        if match and "rptPager" in match.group(1):
            targets[link.get_text(strip=True)] = match.group(1)
    return targets


def form_fields(html: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "lxml")
    return {i["name"]: i.get("value", "") for i in soup.select("form input[type=hidden]") if i.get("name")}


class TechMahindraScraper(BaseScraper):
    key = "tech_mahindra"
    name = "Tech Mahindra"
    category = CompanyCategory.IT_SERVICES
    careers_url = URL
    platform = "Custom ASP.NET"
    source_url = URL
    status = IntegrationStatus.ACTIVE

    def to_raw_job(self, card: dict[str, Any]) -> RawJob:
        experience = _EXPERIENCE_RE.search(card.get("Experience") or "")
        location = clean(card.get("Location"))
        city = location.title() if location and "," not in location else None
        return RawJob(
            company=self.name,
            title=clean(card.get("role")) or "",
            job_id=card.get("job_code") or None,
            location=location.title() if location else None,
            city=city,
            required_skills=split_list(card.get("Skill Set"), r"[,;/|]"),
            min_experience_years=float(experience.group(1)) if experience else None,
            max_experience_years=float(experience.group(2)) if experience else None,
            apply_url=URL,
            source_url=URL,
            extra={"business": clean(card.get("business")), "experience_text": clean(card.get("Experience"))},
        )

    def fetch_jobs(self) -> Iterator[RawJob]:
        html = self.http.get(URL, headers={"Accept": "text/html"}).text
        seen: set[str] = set()
        page = 1
        while True:
            cards = parse_cards(html)
            if page == 1 and not cards:
                raise ParseError("tech_mahindra: opportunities page has no job cards")
            fresh = [c for c in cards if c["job_code"] and c["job_code"] not in seen]
            for card in fresh:
                seen.add(card["job_code"])
                self.mark_listed(card["job_code"])
                yield self.to_raw_job(card)
            target = pager_targets(html).get(str(page + 1))
            if target is None:
                break  # no next page: the listing is complete
            if not fresh or page >= MAX_PAGES:
                self.degrade(f"pagination stopped at page {page} before the last page")
                return
            form = form_fields(html)
            form.update({"__EVENTTARGET": target, "__EVENTARGUMENT": ""})
            html = self.http.post(URL, data=form, headers={"Accept": "text/html"}).text
            page += 1
        self.listing_complete = True
