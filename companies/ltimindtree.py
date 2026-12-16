"""LTIMindtree (now "LTM"): SuccessFactors CSB site careers.ltm.com.

The site lists few jobs in total (41 worldwide when integrated, 2 of them in India), so the whole
listing is read and India rows are kept. If LTM moves its India hiring to another official portal,
this integration will under-report; the count is shown in every run's log.
"""

from companies.adapters.successfactors import SuccessFactorsSearchScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus


class LtimindtreeScraper(SuccessFactorsSearchScraper):
    key = "ltimindtree"
    name = "LTIMindtree"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://careers.ltm.com"
    source_url = "https://careers.ltm.com/search/"
    status = IntegrationStatus.ACTIVE
    base_url = "https://careers.ltm.com"
    location_query = None
