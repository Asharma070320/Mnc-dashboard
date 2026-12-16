import pytest
import requests

from core.exceptions import AccessBlockedError, FetchError, RobotsDisallowedError
from tests.helpers import FakeClock, FakeSession, make_client, make_response

URL = "https://jobs.example.com/api/jobs"
ROBOTS = {"https://jobs.example.com/robots.txt": "User-agent: *\nDisallow: /private\n"}


def test_successful_get_returns_response_and_json():
    session = FakeSession({URL: [make_response(200, '{"total": 2}', "application/json")]}, ROBOTS)
    client = make_client(session)
    assert client.get_json(URL) == {"total": 2}


def test_robots_disallowed_url_is_never_requested():
    session = FakeSession({}, ROBOTS)
    client = make_client(session)
    with pytest.raises(RobotsDisallowedError):
        client.get("https://jobs.example.com/private/list")
    assert [url for _, url in session.calls] == ["https://jobs.example.com/robots.txt"]


def test_retries_transient_errors_with_backoff_then_succeeds():
    session = FakeSession(
        {URL: [requests.ConnectionError("reset"), make_response(503), make_response(200, "ok")]}, ROBOTS
    )
    clock = FakeClock()
    client = make_client(session, clock)
    assert client.get(URL).text == "ok"
    assert len([c for c in session.calls if c[1] == URL]) == 3
    assert any(s >= 0.8 for s in clock.sleeps)  # backoff happened


def test_gives_up_after_max_retries():
    session = FakeSession({URL: [requests.Timeout("slow")]}, ROBOTS)
    client = make_client(session)
    with pytest.raises(FetchError, match="gave up after 3 attempts"):
        client.get(URL)
    assert len([c for c in session.calls if c[1] == URL]) == 3


def test_retry_after_header_is_honoured_for_plain_429():
    session = FakeSession({URL: [make_response(429, "slow down", headers={"Retry-After": "7"}), make_response(200, "ok")]}, ROBOTS)
    clock = FakeClock()
    client = make_client(session, clock)
    assert client.get(URL).text == "ok"
    assert 7 in clock.sleeps


def test_cloudflare_challenge_is_not_retried_and_host_fails_fast_afterwards():
    challenge = make_response(429, "<script>window._cf_chl_opt={}</script>")
    session = FakeSession({URL: [challenge]}, ROBOTS)
    client = make_client(session)
    with pytest.raises(AccessBlockedError, match="bot challenge"):
        client.get(URL)
    with pytest.raises(AccessBlockedError, match="blocked earlier"):
        client.get(URL + "?page=2")
    assert len([c for c in session.calls if c[1].startswith(URL)]) == 1
    assert "jobs.example.com" in client.blocked_hosts()


def test_akamai_403_is_an_access_block():
    page = make_response(403, "<H1>Access Denied</H1> https://errors.edgesuite.net/18.x")
    session = FakeSession({URL: [page]}, ROBOTS)
    with pytest.raises(AccessBlockedError):
        make_client(session).get(URL)


def test_normal_page_with_cloudflare_script_is_not_treated_as_blocked():
    page = make_response(200, '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script><div class="g-recaptcha"></div>')
    session = FakeSession({URL: [page]}, ROBOTS)
    assert make_client(session).get(URL).status_code == 200


def test_404_is_not_retried():
    session = FakeSession({URL: [make_response(404)]}, ROBOTS)
    client = make_client(session)
    with pytest.raises(FetchError) as info:
        client.get(URL)
    assert info.value.status_code == 404
    assert len([c for c in session.calls if c[1] == URL]) == 1


def test_requests_to_same_host_are_spaced_out():
    session = FakeSession({URL: [make_response(200, "ok")]}, ROBOTS)
    clock = FakeClock()
    client = make_client(session, clock)
    client.get(URL)
    client.get(URL)
    client.get(URL)
    # robots.txt + 3 requests on one host, 1 second minimum interval, no time passing otherwise.
    assert sum(clock.sleeps) == pytest.approx(3.0)


def test_crawl_delay_raises_the_interval():
    robots = {"https://jobs.example.com/robots.txt": "User-agent: *\nCrawl-delay: 5\n"}
    session = FakeSession({URL: [make_response(200, "ok")]}, robots)
    clock = FakeClock()
    client = make_client(session, clock)
    client.get(URL)
    client.get(URL)
    assert 5 in clock.sleeps


def test_user_agent_is_set_from_settings():
    session = FakeSession({URL: [make_response(200, "ok")]}, ROBOTS)
    client = make_client(session, user_agent="TestAgent/1.0")
    assert client.session.headers["User-Agent"] == "TestAgent/1.0"
