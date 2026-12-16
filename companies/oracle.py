"""Oracle: Oracle Recruiting Cloud site `CX_45001` (careers.oracle.com), India location facet."""

from companies.adapters.oracle_recruiting import OracleRecruitingScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus


class OracleScraper(OracleRecruitingScraper):
    key = "oracle"
    name = "Oracle"
    category = CompanyCategory.PRODUCT
    careers_url = "https://careers.oracle.com/jobs/#en/sites/jobsearch"
    source_url = "https://eeho.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
    status = IntegrationStatus.ACTIVE
    host = "eeho.fa.us2.oraclecloud.com"
    site_numbers = ("CX_45001",)
    location_id = "300000000106947"  # "India" in the site's location facet

    def job_url(self, site: str, req_id: str) -> str:
        return f"https://careers.oracle.com/jobs/#en/sites/jobsearch/job/{req_id}"
