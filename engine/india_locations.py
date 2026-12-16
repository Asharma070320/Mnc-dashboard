"""Reference data for Indian locations (used by scrapers to request India-only results and,
from Phase 5, by the India filter).

Names are lower-case; alternate spellings map to one canonical city name.
"""

from __future__ import annotations

import re

# alias -> canonical city
CITY_ALIASES: dict[str, str] = {
    "bangalore": "Bengaluru", "bengaluru": "Bengaluru", "bengalore": "Bengaluru",
    "hyderabad": "Hyderabad", "secunderabad": "Hyderabad",
    "pune": "Pune", "chennai": "Chennai", "madras": "Chennai",
    "mumbai": "Mumbai", "bombay": "Mumbai", "navi mumbai": "Navi Mumbai", "thane": "Thane",
    "delhi": "Delhi", "new delhi": "Delhi", "delhi ncr": "Delhi NCR", "ncr": "Delhi NCR",
    "noida": "Noida", "greater noida": "Greater Noida",
    "gurgaon": "Gurugram", "gurugram": "Gurugram", "faridabad": "Faridabad", "ghaziabad": "Ghaziabad",
    "kolkata": "Kolkata", "calcutta": "Kolkata",
    "jaipur": "Jaipur", "ahmedabad": "Ahmedabad", "gandhinagar": "Gandhinagar", "vadodara": "Vadodara",
    "surat": "Surat", "kochi": "Kochi", "cochin": "Kochi", "trivandrum": "Thiruvananthapuram",
    "thiruvananthapuram": "Thiruvananthapuram", "coimbatore": "Coimbatore", "madurai": "Madurai",
    "indore": "Indore", "bhopal": "Bhopal", "chandigarh": "Chandigarh", "mohali": "Mohali",
    "lucknow": "Lucknow", "nagpur": "Nagpur", "nashik": "Nashik", "bhubaneswar": "Bhubaneswar",
    "visakhapatnam": "Visakhapatnam", "vizag": "Visakhapatnam", "vijayawada": "Vijayawada",
    "mysore": "Mysuru", "mysuru": "Mysuru", "mangalore": "Mangaluru", "mangaluru": "Mangaluru",
    "hubli": "Hubballi", "trichy": "Tiruchirappalli", "tiruchirappalli": "Tiruchirappalli",
    "kanchipuram": "Kanchipuram", "guwahati": "Guwahati", "patna": "Patna", "ranchi": "Ranchi",
    "dehradun": "Dehradun", "goa": "Goa", "pondicherry": "Puducherry", "puducherry": "Puducherry",
    "warangal": "Warangal", "raipur": "Raipur", "jamshedpur": "Jamshedpur",
    "kolhapur": "Kolhapur", "aurangabad": "Aurangabad", "udaipur": "Udaipur", "ludhiana": "Ludhiana",
}

STATES: set[str] = {
    "andhra pradesh", "arunachal pradesh", "assam", "bihar", "chhattisgarh", "goa", "gujarat",
    "haryana", "himachal pradesh", "jharkhand", "karnataka", "kerala", "madhya pradesh",
    "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland", "odisha", "orissa", "punjab",
    "rajasthan", "sikkim", "tamil nadu", "telangana", "tripura", "uttar pradesh", "uttarakhand",
    "west bengal", "delhi", "chandigarh", "puducherry", "jammu and kashmir", "ladakh",
}

_COUNTRY_RE = re.compile(r"\b(india|ind)\b", re.I)
_CITY_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, CITY_ALIASES), key=len, reverse=True)) + r")\b", re.I)
_STATE_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, STATES), key=len, reverse=True)) + r")\b", re.I)


def mentions_india(text: str | None) -> bool:
    """True if the text names India or an Indian city/state (e.g. a location facet label)."""
    if not text:
        return False
    return bool(_COUNTRY_RE.search(text) or _CITY_RE.search(text) or _STATE_RE.search(text))


def find_cities(text: str | None) -> list[str]:
    """Canonical Indian city names mentioned in the text, in order, without duplicates."""
    if not text:
        return []
    seen: list[str] = []
    for match in _CITY_RE.finditer(text):
        city = CITY_ALIASES[match.group(1).lower()]
        if city not in seen:
            seen.append(city)
    return seen


def find_states(text: str | None) -> list[str]:
    """Indian state / union-territory names written in the text, title-cased, in order, without duplicates."""
    if not text:
        return []
    seen: list[str] = []
    for match in _STATE_RE.finditer(text):
        state = match.group(1).title()
        if state not in seen:
            seen.append(state)
    return seen


def state_from_location(location: str | None) -> str | None:
    """The state named in a location string, only when exactly one is named (never guessed from a city)."""
    states = find_states(location)
    return states[0] if len(states) == 1 else None


# Official two-letter codes (vehicle-registration / ISO 3166-2:IN style) as some sources publish them.
# Only applied to jobs whose country is India: "TN" is also Tennessee.
STATE_CODES = {
    "AN": "Andaman And Nicobar Islands", "AP": "Andhra Pradesh", "AR": "Arunachal Pradesh", "AS": "Assam",
    "BR": "Bihar", "CG": "Chhattisgarh", "CT": "Chhattisgarh", "CH": "Chandigarh", "DL": "Delhi", "GA": "Goa",
    "GJ": "Gujarat", "HP": "Himachal Pradesh", "HR": "Haryana", "JH": "Jharkhand", "JK": "Jammu And Kashmir",
    "KA": "Karnataka", "KL": "Kerala", "LA": "Ladakh", "MH": "Maharashtra", "ML": "Meghalaya", "MN": "Manipur",
    "MP": "Madhya Pradesh", "MZ": "Mizoram", "NL": "Nagaland", "OD": "Odisha", "OR": "Odisha", "PB": "Punjab",
    "PY": "Puducherry", "RJ": "Rajasthan", "SK": "Sikkim", "TG": "Telangana", "TS": "Telangana", "TN": "Tamil Nadu",
    "TR": "Tripura", "UK": "Uttarakhand", "UT": "Uttarakhand", "UP": "Uttar Pradesh", "WB": "West Bengal",
}


def expand_state_code(state: str | None, country: str | None) -> str | None:
    """'KA' -> 'Karnataka' for jobs in India; anything else is returned unchanged."""
    if state and country == "India":
        return STATE_CODES.get(state.strip().upper(), state)
    return state
