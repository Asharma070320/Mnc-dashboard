from datetime import date

from companies.base_scraper import RawJob
from engine.job_normalizer import make_uid, normalize, normalize_title


def raw(**kw) -> RawJob:
    base = dict(company="Acme", title="  Senior  Java Developer ", job_id="R1", apply_url="https://x/job/1")
    base.update(kw)
    return RawJob(**base)


def test_uid_prefers_company_and_job_id():
    assert normalize(raw(), "acme").job_uid == "acme:R1"


def test_uid_falls_back_to_stable_hash_without_job_id():
    a = normalize(raw(job_id=None, location="Pune"), "acme")
    b = normalize(raw(job_id=None, location="Pune", title="Senior Java Developer"), "acme")
    c = normalize(raw(job_id=None, location="Chennai"), "acme")
    assert a.job_uid.startswith("h:") and a.job_uid == b.job_uid != c.job_uid
    assert make_uid("acme", None, "t", "Pune", "https://x/1/") == make_uid("acme", None, "t", "pune", "https://x/1")


def test_whitespace_and_title_normalization():
    job = normalize(raw(), "acme")
    assert job.title == "Senior Java Developer"
    assert job.title_normalized == "senior java developer"
    assert normalize_title("C++ & C# Dev (SDE-2)") == "c++ and c# dev sde-2"


def test_city_canonicalization_and_multi_city():
    job = normalize(raw(city="BANGALORE", country="IND"), "acme")
    assert job.city == "Bengaluru" and job.country == "India"

    assert normalize(raw(city="Chennai (ex Madras)"), "acme").city == "Chennai"
    assert normalize(raw(city="Mumbai (ex Bombay)"), "acme").city == "Mumbai"
    assert normalize(raw(city="Louisville"), "acme").city == "Louisville"

    multi = normalize(raw(location="Bangalore, Chennai (ex Madras), Gurgaon"), "acme")
    assert multi.city == "Bengaluru"
    assert multi.cities == ["Bengaluru", "Chennai", "Gurugram"]


def test_missing_values_stay_missing():
    job = normalize(raw(), "acme")
    assert job.country is None and job.city is None and job.min_experience_years is None
    assert job.date_posted is None and job.description_text is None


def test_description_kept_raw_and_as_text():
    job = normalize(raw(description="<p>Build <b>APIs</b></p><ul><li>Java</li></ul>"), "acme")
    assert job.description_raw.startswith("<p>")
    assert job.description_text == "Build\nAPIs\nJava"


def test_content_hash_changes_only_with_tracked_fields():
    a = normalize(raw(date_posted=date(2026, 12, 1)), "acme")
    b = normalize(raw(date_posted=date(2026, 12, 1), posted_text="Posted Today", extra={"x": 1}), "acme")
    c = normalize(raw(date_posted=date(2026, 12, 2)), "acme")
    assert a.content_hash == b.content_hash != c.content_hash


def test_listing_only_jobs_are_marked_incomplete():
    assert normalize(raw(extra={"detail_fetched": False}), "acme").detail_complete is False
    assert normalize(raw(), "acme").detail_complete is True
