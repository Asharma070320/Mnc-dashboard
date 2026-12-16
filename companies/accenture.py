"""Accenture: Workday tenant `accenture`, site `AccentureCareers` (linked from accenture.com/in-en/careers).

accenture.com's own job search (`*/careers/jobsearch?`) is disallowed by robots.txt, so we use the
Workday site that Accenture's careers pages send applicants to.
"""

from companies.adapters.workday import WorkdayScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus


class AccentureScraper(WorkdayScraper):
    key = "accenture"
    name = "Accenture"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://www.accenture.com/in-en/careers"
    source_url = "https://accenture.wd103.myworkdayjobs.com/wday/cxs/accenture/AccentureCareers/jobs"
    status = IntegrationStatus.ACTIVE
    workday_host = "accenture.wd103.myworkdayjobs.com"
    tenant = "accenture"
    site = "AccentureCareers"
