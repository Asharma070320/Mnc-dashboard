"""Parser tests for the Phase 3 scrapers, using recorded responses (no live websites)."""

import json
from datetime import date, datetime, timezone
from pathlib import Path


from companies.accenture import AccentureScraper
from companies.adapters.parsing import parse_relative_posted
from companies.adapters.successfactors import parse_job_page, parse_sitemap
from companies.adapters.workday import WorkdayScraper
from companies.base_scraper import CompanyCategory, IntegrationStatus, ScrapeOutcome
from companies.capgemini import API_URL, CapgeminiScraper
from companies.cognizant import FEED_URL, CognizantScraper
from companies.registry import active_scrapers
from companies.wipro import WiproScraper
from tests.helpers import FakeSession, make_client, make_response

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def json_response(data) -> object:
    return make_response(200, json.dumps(data), "application/json")


# --- Workday ------------------------------------------------------------------------


class GenpactLikeScraper(WorkdayScraper):
    key = "workday_test"
    name = "Genpact"
    category = CompanyCategory.IT_SERVICES
    careers_url = "https://example.test"
    workday_host = "genpact.wd108.myworkdayjobs.com"
    tenant = "genpact"
    site = "External_Careers"
    request_interval = 0


def _workday_session(detail_responses: dict[str, object]) -> FakeSession:
    listing = json.loads(fixture_text("workday_list.json"))
    listing["total"] = 3
    base = "https://genpact.wd108.myworkdayjobs.com/wday/cxs/genpact/External_Careers"
    routes = {f"{base}/jobs": [json_response(listing)]}
    for path, response in detail_responses.items():
        routes[base + path] = [response]
    return FakeSession(routes)


def test_workday_india_facets_pick_only_indian_locations():
    listing = json.loads(fixture_text("workday_list.json"))
    applied = WorkdayScraper.india_facets(listing["facets"])
    assert list(applied) == ["locations"]
    descriptors = {
        v["id"]: v["descriptor"]
        for f in listing["facets"]
        for group in f["values"]
        for v in (group.get("values") or [group])
    }
    chosen = [descriptors[i] for i in applied["locations"]]
    assert chosen and all("Romania" not in d for d in chosen)
    assert any("Hyderabad" in d for d in chosen)


def test_workday_listing_and_detail_mapping():
    listing = json.loads(fixture_text("workday_list.json"))
    paths = [p["externalPath"] for p in listing["jobPostings"]]
    detail = json.loads(fixture_text("workday_detail.json"))
    session = _workday_session({paths[0]: json_response(detail), paths[1]: json_response(detail), paths[2]: json_response(detail)})
    result = GenpactLikeScraper(make_client(session)).run()

    assert result.outcome is ScrapeOutcome.SUCCESS, result.message
    assert result.listing_complete
    first = result.jobs[0]
    assert first.job_id == "JR10038639"
    assert first.title == detail["jobPostingInfo"]["title"]
    assert first.country == "India"
    assert first.employment_type == "Full time"
    assert first.date_posted == date(2026, 12, 16)
    assert first.description and "<" in first.description  # original HTML kept
    assert first.extra["description_text"] and "<" not in first.extra["description_text"]
    assert first.apply_url.startswith("https://genpact.wd108.myworkdayjobs.com/")
    assert result.listed_job_ids == {"JR10038639", "JR10041335", "JR10041334"}


def test_workday_block_during_details_keeps_listing_data():
    listing = json.loads(fixture_text("workday_list.json"))
    paths = [p["externalPath"] for p in listing["jobPostings"]]
    detail = json.loads(fixture_text("workday_detail.json"))
    challenge = make_response(429, "<script>window._cf_chl_opt={}</script>")
    session = _workday_session({paths[0]: json_response(detail), paths[1]: challenge})
    result = GenpactLikeScraper(make_client(session)).run()

    assert result.outcome is ScrapeOutcome.PARTIAL
    assert "blocked" in result.message
    assert len(result.jobs) == 3  # the two without details still carry listing data
    assert result.jobs[0].extra["detail_fetched"] is True
    assert result.jobs[1].extra["detail_fetched"] is False
    assert result.jobs[1].description is None  # never invented
    assert result.jobs[1].location  # from the listing


def test_workday_skips_details_for_known_jobs():
    listing = json.loads(fixture_text("workday_list.json"))
    paths = [p["externalPath"] for p in listing["jobPostings"]]
    detail = json.loads(fixture_text("workday_detail.json"))
    session = _workday_session({paths[2]: json_response(detail)})
    known = {"JR10038639": None, "JR10041335": None}
    result = GenpactLikeScraper(make_client(session)).run(known_jobs=known)
    assert [j.job_id for j in result.jobs] == ["JR10041334"]
    assert result.listed_job_ids == {"JR10038639", "JR10041335", "JR10041334"}


def test_relative_posted_dates():
    today = date(2026, 12, 16)
    assert parse_relative_posted("Posted Today", today) == today
    assert parse_relative_posted("Posted Yesterday", today) == date(2026, 12, 15)
    assert parse_relative_posted("Posted 3 Days Ago", today) == date(2026, 12, 13)
    assert parse_relative_posted("Posted 30+ Days Ago", today) is None


def test_accenture_is_configured_for_its_workday_site():
    assert AccentureScraper.status is IntegrationStatus.ACTIVE
    assert AccentureScraper.workday_host == "accenture.wd103.myworkdayjobs.com"
    assert AccentureScraper.site == "AccentureCareers"


# --- Capgemini ----------------------------------------------------------------------


def test_capgemini_mapping():
    page = json.loads(fixture_text("capgemini_page.json"))
    session = FakeSession({API_URL: [json_response(page)]})
    result = CapgeminiScraper(make_client(session)).run()
    assert result.outcome is ScrapeOutcome.SUCCESS
    assert len(result.jobs) == 3
    job = result.jobs[0]
    item = page["data"][0]
    assert job.job_id == item["ref"]
    assert job.title == item["title"]
    assert job.country == "India"
    assert job.apply_url == item["apply_job_url"]
    assert job.extra["experience_level"] == item["experience_level"]
    assert job.date_posted is None  # the API publishes no posting date
    assert job.last_updated.tzinfo is not None
    assert result.listing_complete


# --- Cognizant ----------------------------------------------------------------------


def test_cognizant_feed_parsing():
    content = (FIXTURES / "cognizant_feed.xml").read_bytes()
    session = FakeSession({FEED_URL: [make_response(200, content.decode("utf-8"), "text/xml")]})
    result = CognizantScraper(make_client(session)).run()
    assert result.outcome is ScrapeOutcome.SUCCESS
    assert len(result.jobs) == 4  # the engine, not the scraper, drops the US job
    pune = next(j for j in result.jobs if j.job_id == "20000393890")
    assert pune.city == "Pune" and pune.state == "Maharashtra" and pune.country == "India"
    assert pune.remote is False and pune.extra["remote_type"] == "Hybrid remote"
    assert pune.date_posted == date(2026, 12, 16)
    assert "â" not in (pune.extra["description_text"] or "")  # decoded as UTF-8, no mojibake
    assert next(j for j in result.jobs if j.job_id == "20000328867").remote is True


def test_cognizant_rejects_unexpected_feed():
    session = FakeSession({FEED_URL: [make_response(200, "<html>maintenance</html>", "text/html")]})
    result = CognizantScraper(make_client(session)).run()
    assert result.outcome is ScrapeOutcome.FAILED


# --- Wipro / SuccessFactors ---------------------------------------------------------


def test_sitemap_parsing_and_country_codes():
    entries = parse_sitemap((FIXTURES / "wipro_sitemap.xml").read_bytes())
    assert [e.slug_country for e in entries] == ["IND", "IND", "USA", "PHL"]
    assert entries[0].job_id == "1344020355"
    assert entries[0].lastmod.tzinfo is timezone.utc


def test_csb_job_page_fields():
    page = parse_job_page(fixture_text("wipro_job.html"))
    assert page["title"] == "Infor M3 - Functional Consultant (Finance)" or "Infor M3" in page["title"]
    assert page["fields"]["City"] == "Chennai"
    assert page["fields"]["State/Province"] == "Tamil Nadu"
    assert page["fields"]["Posting Start Date"] == "4/16/26"


def test_wipro_end_to_end_from_sitemap():
    base = "https://careers.wipro.com"
    entries = parse_sitemap((FIXTURES / "wipro_sitemap.xml").read_bytes())
    routes = {
        f"{base}/sitemap.xml": [make_response(200, fixture_text("wipro_sitemap.xml"), "text/xml")],
        entries[0].url: [make_response(200, fixture_text("wipro_job.html"))],
        entries[1].url: [make_response(404)],  # removed since the sitemap was built
    }
    result = WiproScraper(make_client(FakeSession(routes))).run()
    assert result.outcome is ScrapeOutcome.SUCCESS, result.message
    assert result.listed_job_ids == {"1344020355", "1341155655"}  # USA and PHL filtered by slug
    job = result.jobs[0]
    assert job.city == "Chennai" and job.state == "Tamil Nadu" and job.country == "India"
    assert job.date_posted == date(2026, 4, 16)
    assert job.required_skills == ["Infor M3 Functional Finance"]
    assert (job.min_experience_years, job.max_experience_years) == (8.0, 10.0)


def test_wipro_skips_unchanged_known_jobs_and_refetches_updated_ones():
    base = "https://careers.wipro.com"
    entries = parse_sitemap((FIXTURES / "wipro_sitemap.xml").read_bytes())
    routes = {
        f"{base}/sitemap.xml": [make_response(200, fixture_text("wipro_sitemap.xml"), "text/xml")],
        entries[0].url: [make_response(200, fixture_text("wipro_job.html"))],
    }
    known = {
        entries[0].job_id: datetime(2000, 1, 1, tzinfo=timezone.utc),  # stored long ago -> refetch
        entries[1].job_id: datetime(2100, 1, 1, tzinfo=timezone.utc),  # up to date -> skip
    }
    result = WiproScraper(make_client(FakeSession(routes))).run(known_jobs=known)
    assert [j.job_id for j in result.jobs] == [entries[0].job_id]


def test_detail_budget_limits_downloads_and_marks_partial():
    base = "https://careers.wipro.com"
    entries = parse_sitemap((FIXTURES / "wipro_sitemap.xml").read_bytes())
    routes = {
        f"{base}/sitemap.xml": [make_response(200, fixture_text("wipro_sitemap.xml"), "text/xml")],
        entries[0].url: [make_response(200, fixture_text("wipro_job.html"))],
    }
    client = make_client(FakeSession(routes), max_detail_fetches_per_company=1)
    result = WiproScraper(client).run()
    assert len(result.jobs) == 1
    assert result.outcome is ScrapeOutcome.PARTIAL
    assert "budget" in result.message
    assert result.listed_job_ids == {"1344020355", "1341155655"}


def test_phase3_companies_are_active():
    assert {"accenture", "wipro", "capgemini", "cognizant"} <= set(active_scrapers())
