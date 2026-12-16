"""Intel: Workday tenant `intel`, site `External`.

jobs.intel.com answers non-browser clients with an Akamai 403, so we use the Workday site
that its job links point to instead of working around that block."""

from companies.adapters.workday import WorkdayScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus


class IntelScraper(WorkdayScraper):
    key = "intel"
    name = "Intel"
    category = CompanyCategory.PRODUCT
    careers_url = "https://jobs.intel.com"
    source_url = "https://intel.wd1.myworkdayjobs.com/wday/cxs/intel/External/jobs"
    status = IntegrationStatus.ACTIVE
    workday_host = "intel.wd1.myworkdayjobs.com"
    tenant = "intel"
    site = "External"
