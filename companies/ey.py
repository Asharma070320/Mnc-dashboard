"""EY: SuccessFactors CSB site careers.ey.com. The search page is filtered with the location text "IN";
rows are then kept only when their location's country code is IN (e.g. "Chennai, TN, IN, 600113")."""

from companies.adapters.successfactors import SuccessFactorsSearchScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus


class EyScraper(SuccessFactorsSearchScraper):
    key = "ey"
    name = "EY"
    category = CompanyCategory.CONSULTING
    careers_url = "https://careers.ey.com/ey/search/?locationsearch=India"
    source_url = "https://careers.ey.com/ey/search/?q=&locationsearch=IN"
    status = IntegrationStatus.ACTIVE
    base_url = "https://careers.ey.com"
    search_path = "/ey/search/"
    location_query = "IN"
