"""KPMG India: Oracle Recruiting Cloud sites `CX_3` (experienced) and `CX_3001` (campus), linked from
kpmg.com/in careers. Both sites list India jobs only; locations are still checked per job."""

from companies.adapters.oracle_recruiting import OracleRecruitingScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus


class KpmgScraper(OracleRecruitingScraper):
    key = "kpmg"
    name = "KPMG"
    category = CompanyCategory.CONSULTING
    careers_url = "https://kpmg.com/in/en/careers.html"
    source_url = "https://ejgk.fa.em2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
    status = IntegrationStatus.ACTIVE
    host = "ejgk.fa.em2.oraclecloud.com"
    site_numbers = ("CX_3", "CX_3001")
