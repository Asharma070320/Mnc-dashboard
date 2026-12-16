"""Phase 7 scrapers, run against recorded responses (no live websites)."""

import json
import re
from datetime import date
from pathlib import Path


from companies.adapters import avature, phenom
from companies.adapters.successfactors import parse_search_page, split_csb_location
from companies.amazon import API_URL as AMAZON_URL, AmazonScraper
from companies.base_scraper import IntegrationStatus, ScrapeOutcome
from companies.cisco import CiscoScraper
from companies.deloitte import USI_SEARCH, DeloitteScraper
from companies.dxc import API_URL as DXC_URL, DxcScraper
from companies.ey import EyScraper
from companies.google import RESULTS_URL, GoogleScraper
from companies.ibm import API_URL as IBM_URL, IbmScraper
from companies.kpmg import KpmgScraper
from companies.ltimindtree import LtimindtreeScraper
from companies.microsoft import DETAIL_URL, SEARCH_URL, MicrosoftScraper
from companies.oracle import OracleScraper
from companies.registry import all_scrapers
from companies.tech_mahindra import URL as TECHM_URL, TechMahindraScraper, parse_cards
from engine.india_filter import decide
from tests.helpers import FakeSession, make_client, make_response

FIXTURES = Path(__file__).parent / "fixtures"


def text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def json_response(data):
    return make_response(200, json.dumps(data), "application/json")


def html(body: str):
    return make_response(200, body, "text/html")


def run(scraper_cls, routes, **kw):
    scraper = scraper_cls(make_client(FakeSession(routes)))
    return scraper.run(**kw)


# --- Oracle Recruiting Cloud --------------------------------------------------------

ORACLE_API = "https://eeho.fa.us2.oraclecloud.com/hcmRestApi/resources/latest"


def test_oracle_lists_india_facet_and_downloads_details():
    result = run(OracleScraper, {
        f"{ORACLE_API}/recruitingCEJobRequisitions": [json_response(json.loads(text("oracle_list.json")))],
        f"{ORACLE_API}/recruitingCEJobRequisitionDetails": [json_response(json.loads(text("oracle_detail.json")))],
    })
    assert result.outcome is ScrapeOutcome.SUCCESS and result.listing_complete
    assert len(result.jobs) == 3
    job = result.jobs[0]
    assert job.job_id == "349838" and job.country == "India" and job.city == "Bengaluru"
    assert job.date_posted == date(2026, 12, 14)
    assert job.description and job.extra["detail_fetched"] is True
    assert job.apply_url.endswith("/job/349838")


def test_oracle_keeps_listing_when_detail_budget_is_used_up():
    scraper = OracleScraper(make_client(FakeSession({
        f"{ORACLE_API}/recruitingCEJobRequisitions": [json_response(json.loads(text("oracle_list.json")))],
    }), max_detail_fetches_per_company=0))
    result = scraper.run()
    assert result.outcome is ScrapeOutcome.PARTIAL and len(result.jobs) == 3
    assert all(j.extra["detail_fetched"] is False and j.description is None for j in result.jobs)
    assert result.listing_complete  # the listing itself was read completely


def test_oracle_skips_known_jobs():
    result = run(OracleScraper, {
        f"{ORACLE_API}/recruitingCEJobRequisitions": [json_response(json.loads(text("oracle_list.json")))],
        f"{ORACLE_API}/recruitingCEJobRequisitionDetails": [json_response(json.loads(text("oracle_detail.json")))],
    }, known_jobs={"349838": None, "351822": None, "353129": None})
    assert result.jobs == [] and len(result.listed_job_ids) == 3


def test_kpmg_reads_both_sites():
    listing = json_response(json.loads(text("oracle_list.json")))
    api = "https://ejgk.fa.em2.oraclecloud.com/hcmRestApi/resources/latest"
    result = run(KpmgScraper, {
        f"{api}/recruitingCEJobRequisitions": [listing],
        f"{api}/recruitingCEJobRequisitionDetails": [json_response(json.loads(text("oracle_detail.json")))],
    })
    assert result.listing_complete and {j.extra["site"] for j in result.jobs} == {"CX_3", "CX_3001"}


# --- Amazon, Microsoft, IBM, DXC ----------------------------------------------------


def test_amazon_listing_has_full_description_and_dates():
    result = run(AmazonScraper, {AMAZON_URL: [json_response(json.loads(text("amazon_page.json")))]})
    assert result.outcome is ScrapeOutcome.SUCCESS and result.listing_complete
    job = result.jobs[0]
    assert job.job_id == "10435882" and job.city == "Bengaluru" and job.state == "Karnataka"
    assert job.country == "India" and job.date_posted == date(2026, 6, 1)
    assert "Basic qualifications" in job.description and "3+ years" in job.description


def test_microsoft_search_then_detail():
    result = run(MicrosoftScraper, {
        SEARCH_URL: [json_response(json.loads(text("msft_list.json")))],
        DETAIL_URL: [json_response(json.loads(text("msft_detail.json")))],
    })
    assert result.outcome is ScrapeOutcome.SUCCESS and len(result.jobs) == 3
    intern = next(j for j in result.jobs if j.job_id == "200041777")
    assert intern.country == "India" and intern.city is None  # "Multiple Locations" is not a city
    assert intern.employment_type == "Internship" and intern.extra["is_intern"] is True
    assert intern.description and intern.apply_url.startswith("https://apply.careers.microsoft.com/careers/job/")


def test_ibm_uses_list_fields_without_inventing_a_description():
    result = run(IbmScraper, {IBM_URL: [json_response(json.loads(text("ibm_list.json")))]})
    assert result.listing_complete and len(result.jobs) == 3
    job = result.jobs[0]
    assert job.job_id == "143530" and job.city == "Kolkata" and job.country == "India"
    assert job.description is None and job.extra["description_snippet"]
    assert job.extra["experience_level"] == "Professional"


def test_dxc_keeps_only_india_from_worldwide_listing():
    data = json.loads(text("dxc_list.json"))
    assert not any(DxcScraper.is_india(item) for item in data["queryResult"])  # recorded page: no India rows
    india = dict(data["queryResult"][0], primary_country="IN", primary_city="Bangalore", primary_state="KA")
    data["queryResult"].append(india)
    data["totalHits"] = 4
    result = run(DxcScraper, {DXC_URL: [json_response(data)]})
    assert [j.country for j in result.jobs] == ["India"] and result.listed_job_ids == {result.jobs[0].job_id}


# --- SuccessFactors search pages, Avature -------------------------------------------


def test_csb_search_page_parsing():
    rows, total = parse_search_page(text("p7_dsa_search.html"), "https://southasiacareers.deloitte.com")
    assert total == 2452 and len(rows) == 25
    assert rows[0].url.startswith("https://southasiacareers.deloitte.com/job/") and rows[0].date_text
    assert split_csb_location("Chennai, TN, IN, 600113") == ("Chennai", "TN", "India")
    assert split_csb_location("Melbourne, VIC, AU") == ("Melbourne", "VIC", "AU")


def test_ey_search_and_job_page():
    page = text("p7_ey_in.html").replace("of 4306", "of 25")
    rows, _ = parse_search_page(page, "https://careers.ey.com")
    routes = {"https://careers.ey.com/ey/search/": [html(page)]}
    for row in rows:
        routes[row.url] = [html(text("p7_ey_job.html"))]
    result = run(EyScraper, routes)
    assert result.outcome is ScrapeOutcome.SUCCESS and result.listing_complete and len(result.jobs) == 25
    job = result.jobs[0]
    assert job.country == "India" and job.description
    assert job.date_posted == date(2026, 11, 18) and job.application_deadline == date(2027, 6, 30)


def test_ltimindtree_filters_rows_by_country():
    page = text("p7_ltm_search.html")
    rows, _ = parse_search_page(page, "https://careers.ltm.com")
    result = run(LtimindtreeScraper, {"https://careers.ltm.com/search/": [html(page)]},
                 known_jobs={r.job_id: None for r in rows})  # known: no job pages needed
    assert result.listing_complete and result.listed_job_ids == {r.job_id for r in rows}


def test_avature_parsing():
    rows, total = avature.parse_search(text("p7_usi.html"))
    assert total == 690 and len(rows) == 10
    assert rows[0].location == "Hyderabad, Telangana, India" and rows[0].job_id == "378575"
    job = avature.parse_job(text("p7_usi_job.html"))
    assert job["requisition_code"] == "378575" and "Cyber" in job["description_html"]


def test_deloitte_combines_south_asia_and_usi():
    south_asia = text("p7_dsa_search.html").replace("of 2452", "of 25")
    usi = text("p7_usi.html").replace('data-total="690"', 'data-total="10"')
    sa_rows, _ = parse_search_page(south_asia, "https://southasiacareers.deloitte.com")
    usi_rows, _ = avature.parse_search(usi)
    routes = {"https://southasiacareers.deloitte.com/search/": [html(south_asia)], USI_SEARCH: [html(usi)]}
    routes.update({r.url: [html(text("p7_dsa_job.html"))] for r in sa_rows})
    routes.update({r.url: [html(text("p7_usi_job.html"))] for r in usi_rows})
    result = run(DeloitteScraper, routes)
    assert result.outcome is ScrapeOutcome.SUCCESS and result.listing_complete
    usi_jobs = [j for j in result.jobs if j.job_id.startswith("usi-")]
    assert len(usi_jobs) == 10 and len(result.jobs) == 35
    assert usi_jobs[0].city == "Hyderabad" and usi_jobs[0].description
    multi = [j for j in usi_jobs if j.location == "Multiple Locations"]
    assert multi and all(j.country == "India" and j.city is None for j in multi)  # site: "Deloitte US – India Offices"


# --- Cisco (Phenom), Google, Tech Mahindra ------------------------------------------


def test_cisco_phenom_search_and_detail():
    ddo = phenom.extract_ddo(text("p7_cisco.html"))
    jobs, total = phenom.search_results(ddo)
    assert total == 368 and len(jobs) == 10
    page = text("p7_cisco.html").replace('"totalHits":368', '"totalHits":10')
    routes = {"https://careers.cisco.com/global/en/search-results": [html(page)]}
    routes.update({f"https://careers.cisco.com/global/en/job/{j['jobId']}": [html(text("p7_cisco_job.html"))] for j in jobs})
    result = run(CiscoScraper, routes)
    assert result.listing_complete and len(result.jobs) == 10
    job = result.jobs[0]
    assert job.country == "India" and job.location == "Gurgaon, India; New Delhi, Delhi, India"
    assert job.description and job.date_posted == date(2026, 11, 28)


def test_google_embedded_results():
    result = run(GoogleScraper, {RESULTS_URL: [html(text("google_results.html"))]})
    assert result.outcome is ScrapeOutcome.SUCCESS and len(result.jobs) == 2
    job = result.jobs[0]
    assert job.job_id == "85820010680722118" and job.city == "Bengaluru" and job.country == "India"
    assert "Minimum qualifications" in job.description and job.date_posted is None


def test_google_structure_change_is_reported():
    result = run(GoogleScraper, {RESULTS_URL: [html("<html>new layout</html>")]})
    assert result.outcome is ScrapeOutcome.FAILED and "structure" in result.message


def test_tech_mahindra_cards_and_postback_paging():
    page1 = text("p7_techm_cur.html")
    cards = parse_cards(page1)
    assert len(cards) == 12 and cards[0]["Experience"] == "5 - 10 Years"
    last_page = re.sub(r'<a [^>]*rptPager_ctl0[2-6]_lnkPage.*?</a>', "", page1, flags=re.S)  # no page 3
    for i, card in enumerate(cards):
        last_page = last_page.replace(f'value="{card["job_code"]}"', f'value="9{i:04d}"')
    result = run(TechMahindraScraper, {TECHM_URL: [html(page1), html(last_page)]})
    assert result.listing_complete and len(result.jobs) == 24
    first = result.jobs[0]
    assert (first.title, first.city, first.min_experience_years, first.max_experience_years) == (
        "Module Lead", "Mumbai", 5.0, 10.0)
    dallas = [j for j in result.jobs if j.city == "Dallas"]
    assert dallas and not decide(dallas[0].location, None, None, None).include


# --- registry -----------------------------------------------------------------------


def test_every_company_has_an_explicit_status():
    statuses = {key: cls.status for key, cls in all_scrapers().items()}
    assert len(statuses) == 25
    unavailable = {k for k, v in statuses.items() if v is IntegrationStatus.UNAVAILABLE}
    assert unavailable == {"tcs", "infosys", "mphasis", "pwc", "hcltech", "sap"}
    assert not [k for k, v in statuses.items() if v is IntegrationStatus.PLANNED]
