"""PwC integration.

Status: unavailable. pwc.in returns Akamai 403; PwC's Workday tenant returned a Cloudflare challenge on every Phase 1 attempt. Not bypassed by design; rechecked in Phase 7.
"""

from companies.base_scraper import CompanyCategory, IntegrationStatus, StatusOnlyScraper


class PwCScraper(StatusOnlyScraper):
    key = "pwc"
    name = "PwC"
    category = CompanyCategory.CONSULTING
    careers_url = "https://www.pwc.in/careers.html"
    platform = "Workday"
    source_url = ""
    status = IntegrationStatus.UNAVAILABLE
    status_reason = (
        "pwc.in returns Akamai 403 and PwC's Workday tenant answers with a Cloudflare challenge (HTTP 429), "
        "rechecked in Phase 7 with the same result. Not bypassed by design."
    )
