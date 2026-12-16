"""Turns a scraper's RawJob into the normalized record we store.

Normalization only tidies and standardizes what the source published:
* whitespace;
* canonical Indian city names (Bangalore -> Bengaluru) and the list of every city named;
* "IN"/"IND" -> "India";
* plain-text description next to the original;
* a stable unique ID and a content hash for change detection.

It never fills a field the source did not provide.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from companies.adapters.parsing import html_to_text
from companies.base_scraper import RawJob
from engine.india_locations import CITY_ALIASES, STATES, expand_state_code, find_cities, state_from_location

# Fields whose change counts as a modification of the posting (see change detection).
TRACKED_FIELDS = (
    "title",
    "location_raw",
    "city",
    "state",
    "country",
    "is_remote",
    "description_text",
    "required_skills",
    "preferred_skills",
    "min_experience_years",
    "max_experience_years",
    "education",
    "employment_type",
    "date_posted",
    "application_deadline",
    "apply_url",
)

# Derived by our own classifiers; refreshed on every save, never recorded as source changes.
DERIVED_FIELDS = ("experience_level", "experience_source", "job_category", "job_categories", "india_reason")

_COUNTRY_ALIASES = {"in": "India", "ind": "India", "india": "India", "bharat": "India"}


@dataclass
class NormalizedJob:
    company_key: str
    job_uid: str
    source_job_id: str | None
    title: str
    title_normalized: str
    location_raw: str | None
    city: str | None
    cities: list[str] | None
    state: str | None
    country: str | None
    is_remote: bool | None
    description_raw: str | None
    description_text: str | None
    required_skills: list[str] | None
    preferred_skills: list[str] | None
    min_experience_years: float | None
    max_experience_years: float | None
    education: str | None
    employment_type: str | None
    date_posted: date | None
    posted_text: str | None
    application_deadline: date | None
    apply_url: str | None
    source_url: str | None
    source_last_updated: datetime | None
    detail_complete: bool
    content_hash: str = ""
    # Filled by engine.enrichment (classifier and India filter), not by the source.
    experience_level: str | None = None
    experience_source: str | None = None
    job_category: str | None = None
    job_categories: list[str] | None = None
    india_reason: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def tracked_values(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in TRACKED_FIELDS}


def collapse_ws(text: str | None) -> str | None:
    if text is None:
        return None
    collapsed = re.sub(r"\s+", " ", str(text)).strip()
    return collapsed or None


def normalize_title(title: str) -> str:
    """Lower-case, punctuation-free form used for search and fallback identity."""
    lowered = title.lower().replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[^\w+#./ -]+", " ", lowered)).strip()


def canonical_country(country: str | None) -> str | None:
    country = collapse_ws(country)
    if not country:
        return None
    return _COUNTRY_ALIASES.get(country.lower(), country)


def canonical_city(city: str | None) -> str | None:
    city = collapse_ws(city)
    if not city:
        return None
    alias = CITY_ALIASES.get(city.lower())
    if alias:
        return alias
    named = find_cities(city)  # e.g. "Chennai (ex Madras)" -> ["Chennai"]
    if len(named) == 1:
        return named[0]
    return city.title() if city.isupper() else city


def canonical_state(state: str | None) -> str | None:
    state = collapse_ws(state)
    if not state:
        return None
    return state.title() if state.lower() in STATES else state


def make_uid(company_key: str, job_id: str | None, title_norm: str, location: str | None, url: str | None) -> str:
    if job_id:
        return f"{company_key}:{job_id.strip()}"
    basis = "|".join([company_key, title_norm, (location or "").lower(), (url or "").lower().rstrip("/")])
    return "h:" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:40]


def _hash_value(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def content_hash(values: dict[str, Any]) -> str:
    payload = json.dumps({k: _hash_value(v) for k, v in sorted(values.items())}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def normalize(raw: RawJob, company_key: str) -> NormalizedJob:
    title = collapse_ws(raw.title) or ""
    title_norm = normalize_title(title)
    location = collapse_ws(raw.location)

    city = canonical_city(raw.city)
    named_cities = find_cities(" ; ".join(filter(None, [raw.city, location])))
    if city is None and len(named_cities) == 1:
        city = named_cities[0]
    elif city is None and len(named_cities) > 1:
        city = named_cities[0]  # primary = first listed; all of them are kept in `cities`

    description_text = raw.extra.get("description_text") or html_to_text(raw.description)
    extra = {k: v for k, v in raw.extra.items() if k != "description_text"}

    job = NormalizedJob(
        company_key=company_key,
        job_uid=make_uid(company_key, raw.job_id, title_norm, location, raw.apply_url or raw.source_url),
        source_job_id=collapse_ws(raw.job_id),
        title=title,
        title_normalized=title_norm,
        location_raw=location,
        city=city,
        cities=named_cities or None,
        state=expand_state_code(canonical_state(raw.state), canonical_country(raw.country))
        or state_from_location(location),
        country=canonical_country(raw.country),
        is_remote=raw.remote,
        description_raw=raw.description,
        description_text=description_text,
        required_skills=raw.required_skills or None,
        preferred_skills=raw.preferred_skills or None,
        min_experience_years=raw.min_experience_years,
        max_experience_years=raw.max_experience_years,
        education=collapse_ws(raw.education),
        employment_type=collapse_ws(raw.employment_type),
        date_posted=raw.date_posted,
        posted_text=collapse_ws(raw.posted_text),
        application_deadline=raw.application_deadline,
        apply_url=raw.apply_url,
        source_url=raw.source_url,
        source_last_updated=raw.last_updated,
        detail_complete=raw.extra.get("detail_fetched", True) is not False,
        extra=extra,
    )
    job.content_hash = content_hash(job.tracked_values())
    return job
