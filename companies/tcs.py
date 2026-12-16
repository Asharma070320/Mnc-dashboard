"""Tata Consultancy Services (TCS) integration.

Status: unavailable. tcs.com returns Akamai 'Access Denied' (403) to automated clients, including robots.txt; the old ibegin.tcs.com host no longer resolves. Not bypassed by design.
"""

from companies.base_scraper import CompanyCategory, IntegrationStatus, StatusOnlyScraper


class TCSScraper(StatusOnlyScraper):
    key = "tcs"
    name = "Tata Consultancy Services (TCS)"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://www.tcs.com/careers"
    platform = ""
    source_url = ""
    status = IntegrationStatus.UNAVAILABLE
    status_reason = (
        "tcs.com returned Akamai 'Access Denied' (403) to automated clients in Phase 1 and the old ibegin.tcs.com host no longer resolves. In Phase 7 robots.txt became reachable, but no permitted job-listing source was identified. Not bypassed by design."
    )
