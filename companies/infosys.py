"""Infosys integration.

Status: unavailable. career.infosys.com returns Akamai 'Access Denied' (403) to automated clients, including robots.txt. Not bypassed by design.
"""

from companies.base_scraper import CompanyCategory, IntegrationStatus, StatusOnlyScraper


class InfosysScraper(StatusOnlyScraper):
    key = "infosys"
    name = "Infosys"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://career.infosys.com"
    platform = ""
    source_url = ""
    status = IntegrationStatus.UNAVAILABLE
    status_reason = (
        "career.infosys.com returned Akamai 'Access Denied' (403) in Phase 1; in Phase 7 it serves a browser-rendered app with no server-side job data, and no permitted job API was identified. Not bypassed by design."
    )
