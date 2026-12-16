"""SAP integration.

Status: pending. jobs.sap.com robots.txt disallows search query URLs, its sitemap lists no jobs, and no public API was found yet. Re-investigated in Phase 7.
"""

from companies.base_scraper import CompanyCategory, IntegrationStatus, StatusOnlyScraper


class SAPScraper(StatusOnlyScraper):
    key = "sap"
    name = "SAP"
    category = CompanyCategory.PRODUCT
    careers_url = "https://jobs.sap.com"
    platform = "Unknown"
    source_url = ""
    status = IntegrationStatus.UNAVAILABLE
    status_reason = (
        "Rechecked in Phase 7: jobs.sap.com robots.txt disallows keyword/query URLs (?q=, ?search=, ?keyword=), "
        "and its location-only search page renders results in the browser with no server-side job data; the "
        "sitemap lists no job pages. No permitted machine-readable source found."
    )
