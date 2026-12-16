"""Genpact: Workday tenant `genpact`, site `External_Careers` (genpact.com/careers links here)."""

from companies.adapters.workday import WorkdayScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus


class GenpactScraper(WorkdayScraper):
    key = "genpact"
    name = "Genpact"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://www.genpact.com/careers"
    source_url = "https://genpact.wd108.myworkdayjobs.com/wday/cxs/genpact/External_Careers/jobs"
    status = IntegrationStatus.ACTIVE
    workday_host = "genpact.wd108.myworkdayjobs.com"
    tenant = "genpact"
    site = "External_Careers"
