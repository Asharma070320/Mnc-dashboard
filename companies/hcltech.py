"""HCLTech: unavailable.

careers.hcltech.com (SuccessFactors CSB) publishes a sitemap of ~13,800 job pages, but the job pages
carry no location at all, and the search results that do show locations are rendered by browser-side
calls under /services/, which robots.txt disallows. Without a location we cannot tell India jobs from
others, and we will not guess. Recheck if the job pages start publishing a location.
"""

from companies.base_scraper import CompanyCategory, IntegrationStatus, StatusOnlyScraper


class HcltechScraper(StatusOnlyScraper):
    key = "hcltech"
    name = "HCLTech"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://careers.hcltech.com"
    platform = "SAP SuccessFactors CSB"
    source_url = "https://careers.hcltech.com/sitemap.xml"
    status = IntegrationStatus.UNAVAILABLE
    status_reason = (
        "Job pages publish no location and the location-aware search API (/services/) is disallowed by "
        "robots.txt, so India jobs cannot be identified."
    )
