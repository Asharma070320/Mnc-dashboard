from companies.base_scraper import CompanyCategory, IntegrationStatus
from companies.registry import all_scrapers, get_scraper

EXPECTED = {
    "accenture", "tcs", "infosys", "wipro", "capgemini", "cognizant", "hcltech", "tech_mahindra",
    "ltimindtree", "mphasis", "genpact", "ibm", "dxc", "deloitte", "ey", "pwc", "kpmg",
    "microsoft", "amazon", "google", "oracle", "adobe", "cisco", "sap", "intel",
}


def test_all_25_companies_are_registered():
    assert set(all_scrapers()) == EXPECTED


def test_every_company_has_complete_metadata():
    for key, cls in all_scrapers().items():
        assert cls.name, key
        assert isinstance(cls.category, CompanyCategory), key
        assert cls.careers_url.startswith("https://"), key
        if cls.status is not IntegrationStatus.ACTIVE:
            assert cls.status_reason, f"{key} must explain why it is not active"
        if cls.status in (IntegrationStatus.ACTIVE, IntegrationStatus.PLANNED):
            assert cls.source_url.startswith("https://"), f"{key} needs its verified source URL"


def test_blocked_companies_are_marked_unavailable():
    for key in ("tcs", "infosys", "mphasis", "pwc"):
        assert get_scraper(key).status is IntegrationStatus.UNAVAILABLE


def test_unknown_key_gives_helpful_error():
    try:
        get_scraper("nope")
    except KeyError as exc:
        assert "accenture" in str(exc)
    else:
        raise AssertionError("expected KeyError")
