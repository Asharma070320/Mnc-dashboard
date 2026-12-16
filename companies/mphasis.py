"""Mphasis integration.

Status: unavailable. mphasis.ripplehire.com serves a JavaScript bot interstitial to automated clients. Not bypassed by design; rechecked in Phase 7.
"""

from companies.base_scraper import CompanyCategory, IntegrationStatus, StatusOnlyScraper


class MphasisScraper(StatusOnlyScraper):
    key = "mphasis"
    name = "Mphasis"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://careers.mphasis.com"
    platform = "RippleHire"
    source_url = ""
    status = IntegrationStatus.UNAVAILABLE
    status_reason = (
        "mphasis.ripplehire.com serves a JavaScript bot interstitial to automated clients (Phase 1 and Phase 7). Not bypassed by design."
    )
