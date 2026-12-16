"""Wipro: SuccessFactors career site, read through its sitemap (search results load via
`/services/`, which robots.txt disallows).

Wipro job pages end with a fixed footer such as "Mandatory Skills: Infor M3 Functional Finance"
and "Experience: 8-10 Years". Those are structured fields published by Wipro, so we read them
here. Free-text extraction from other descriptions is the engine's job.
"""

from __future__ import annotations

import re

from companies.adapters.parsing import split_list
from companies.adapters.successfactors import SuccessFactorsSitemapScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus, RawJob

_SKILLS_RE = re.compile(r"Mandatory Skills\s*:\s*(?P<skills>[^\n]+?)\s*(?:\.\s*)?(?:\n|$)", re.I)
_EXPERIENCE_RANGE_RE = re.compile(r"Experience\s*:\s*(?P<min>\d+(?:\.\d+)?)\s*-\s*(?P<max>\d+(?:\.\d+)?)\s*Years?", re.I)
_EXPERIENCE_MIN_RE = re.compile(r"Experience\s*:\s*(?:>|More than\s*)?(?P<min>\d+(?:\.\d+)?)\s*\+?\s*Years?", re.I)


class WiproScraper(SuccessFactorsSitemapScraper):
    key = "wipro"
    name = "Wipro"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://careers.wipro.com"
    source_url = "https://careers.wipro.com/sitemap.xml"
    status = IntegrationStatus.ACTIVE
    base_url = "https://careers.wipro.com"

    def enrich(self, job: RawJob) -> RawJob:
        text = job.extra.get("description_text") or ""
        skills = _SKILLS_RE.search(text)
        if skills:
            job.required_skills = split_list(skills.group("skills"), r"[,;|]")
        exp = _EXPERIENCE_RANGE_RE.search(text)
        if exp:
            job.min_experience_years = float(exp.group("min"))
            job.max_experience_years = float(exp.group("max"))
        else:
            exp = _EXPERIENCE_MIN_RE.search(text)
            if exp:
                job.min_experience_years = float(exp.group("min"))
        return job
