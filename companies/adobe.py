"""Adobe: Workday tenant `adobe`, site `external_experienced` (where careers.adobe.com sends applicants)."""

from companies.adapters.workday import WorkdayScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus


class AdobeScraper(WorkdayScraper):
    key = "adobe"
    name = "Adobe"
    category = CompanyCategory.PRODUCT
    careers_url = "https://careers.adobe.com/us/en"
    source_url = "https://adobe.wd5.myworkdayjobs.com/wday/cxs/adobe/external_experienced/jobs"
    status = IntegrationStatus.ACTIVE
    workday_host = "adobe.wd5.myworkdayjobs.com"
    tenant = "adobe"
    site = "external_experienced"
