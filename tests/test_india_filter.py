import pytest

from engine.india_filter import decide


@pytest.mark.parametrize(
    "location,country",
    [
        ("Bengaluru, Karnataka, India", None),
        ("PUNE, Maharashtra, India", "India"),
        ("1401-GIPL: Prestige Technology Park IV, Bangalore", "India"),
        ("Remote India", None),
        ("India, Multiple Locations, Multiple Locations", None),
        ("Gurgaon", "IN"),
        ("Austin, TX; Bengaluru, India", "United States"),  # multi-location including India
    ],
)
def test_included(location, country):
    assert decide(location, country).include


@pytest.mark.parametrize(
    "location,country,expected_reason",
    [
        ("New York, NY-550 W 34th St, United States", "United States", "country is United States"),
        ("Hyderabad, Sindh", "Pakistan", "country is Pakistan"),  # Indian city name, other country
        ("Delhi, NY", "United States", "country is United States"),
        ("Manila", None, "no Indian location"),
        ("Remote", None, "without explicit India eligibility"),
        (None, None, "without explicit India eligibility"),
    ],
)
def test_excluded(location, country, expected_reason):
    decision = decide(location, country)
    assert not decision.include
    assert expected_reason in decision.reason


def test_cities_and_states_without_country():
    assert decide("Noida", None).include
    assert decide("Kochi / Coimbatore", None).include
    assert "state" in decide("Karnataka", None).reason


@pytest.mark.parametrize(
    "description",
    [
        "This is a remote role open to candidates based in India.",
        "Work from home anywhere in India.",
        "Remote - India",
        "We are hiring India-based engineers.",
    ],
)
def test_remote_included_only_with_explicit_india_eligibility(description):
    assert decide("Remote", None, description, is_remote=True).include


def test_remote_without_india_confirmation_is_excluded():
    assert not decide("Remote", None, "Remote role, US time zones. Our India office is growing.", True).include
    assert not decide("Remote", None, "Fully remote across EMEA.", True).include
