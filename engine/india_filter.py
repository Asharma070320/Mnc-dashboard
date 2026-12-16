"""Decides whether a job is located in India. Every decision carries a reason.

Rules, in order:
1. The location or country names India ("India", "IND"; "IN" only as the country field) -> include.
2. The source states a country that is not India -> exclude, even if a city name matches,
   so "Hyderabad, Sindh, Pakistan" and "Delhi, NY" stay out.
3. No country stated:
   * the location names an Indian city or state -> include;
   * remote/unspecified location -> include only if the description explicitly says
     candidates in India are eligible;
   * otherwise -> exclude (no evidence it is in India).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from engine.india_locations import find_cities, mentions_india

_INDIA_WORD = re.compile(r"\b(india|ind)\b", re.I)
_REMOTE_WORD = re.compile(r"\b(remote|anywhere|virtual|work from home|wfh)\b", re.I)
_REMOTE_INDIA = re.compile(
    r"(remote|work from home|wfh|anywhere)[^.\n]{0,40}\b(in|within|across|from)\s+india\b"
    r"|\bindia[- ]based\b"
    r"|\bbased (?:anywhere )?in india\b"
    r"|\b(?:candidates|applicants|residents)\s+(?:located |residing |based )?(?:in|within)\s+india\b"
    r"|\bremote\s*[-(,:/]\s*india\b",
    re.I,
)


@dataclass(frozen=True)
class IndiaDecision:
    include: bool
    reason: str


def decide(
    location: str | None,
    country: str | None,
    description: str | None = None,
    is_remote: bool | None = None,
) -> IndiaDecision:
    location = location or ""
    country_clean = (country or "").strip()

    if country_clean.lower() in ("india", "in", "ind") or _INDIA_WORD.search(location):
        return IndiaDecision(True, "country/location states India")

    if country_clean:
        return IndiaDecision(False, f"country is {country_clean}")

    cities = find_cities(location)
    if cities:
        return IndiaDecision(True, f"Indian city in location: {', '.join(cities)}")
    if mentions_india(location):
        return IndiaDecision(True, "Indian state in location")

    remote = bool(is_remote) or not location.strip() or bool(_REMOTE_WORD.search(location))
    if remote and description and _REMOTE_INDIA.search(description):
        return IndiaDecision(True, "remote role; description confirms India eligibility")
    if remote:
        return IndiaDecision(False, "remote/unspecified location without explicit India eligibility")
    return IndiaDecision(False, f"no Indian location found in {location!r}")
