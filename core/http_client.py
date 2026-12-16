"""A polite HTTP client shared by every scraper.

Responsibilities:
* check robots.txt before every request (RFC 9309 matching, see `core.robots`);
* rate-limit per host (minimum interval, or the site's Crawl-delay if larger);
* time out every request;
* retry transient failures (timeouts, connection errors, 5xx, plain 429) with exponential
  backoff and jitter, honouring Retry-After;
* detect access blocks (401/403, Cloudflare/Akamai bot challenges, JavaScript interstitials)
  and stop immediately: no retries, no workarounds. Once a host has blocked us, further
  requests to it in the same client fail fast.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any, Callable
from urllib.parse import urlsplit

import requests

from config.settings import Settings, get_settings
from core.exceptions import AccessBlockedError, FetchError, RobotsDisallowedError
from core.robots import RobotsCache

logger = logging.getLogger(__name__)

MAX_CRAWL_DELAY = 60.0
MAX_RETRY_AFTER = 120.0

# Markers that only appear on challenge/interstitial pages, so they count even on HTTP 200.
# Matched case-insensitively.
STRONG_CHALLENGE_MARKERS = (
    "_cf_chl_opt",  # Cloudflare managed challenge
    "since your browser does not support javascript, you must press the continue",  # JS interstitial
)
# Markers that also appear on normal pages (Cloudflare injects its challenge-platform script
# into ordinary pages; apply forms embed reCAPTCHA), so they only count on an error status.
ERROR_CHALLENGE_MARKERS = (
    "cf-chl-",
    "/cdn-cgi/challenge-platform/",
    "errors.edgesuite.net",  # Akamai "Access Denied" page
    "g-recaptcha",
    "h-captcha",
    "px-captcha",
)


def detect_block(response: requests.Response) -> str | None:
    """Return a reason string when the response is an access block, else None."""
    content_type = response.headers.get("content-type", "")
    body = ""
    if "html" in content_type or "text" in content_type or not content_type:
        body = response.text[:200_000].lower()
    markers = STRONG_CHALLENGE_MARKERS
    if response.status_code >= 400:
        markers = markers + ERROR_CHALLENGE_MARKERS
    for marker in markers:
        if marker in body:
            return f"bot challenge detected (HTTP {response.status_code}, marker {marker!r})"
    if response.status_code in (401, 403):
        return f"HTTP {response.status_code}"
    return None


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower()


class HttpClient:
    def __init__(
        self,
        settings: Settings | None = None,
        session: requests.Session | None = None,
        *,
        respect_robots: bool = True,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.settings = settings or get_settings()
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", self.settings.user_agent)
        self.session.headers["User-Agent"] = self.settings.user_agent
        self.respect_robots = respect_robots
        self._sleep = sleep
        self._clock = clock
        self._lock = threading.Lock()
        self._last_request: dict[str, float] = {}
        self._host_intervals: dict[str, float] = {}
        self._blocked_hosts: dict[str, str] = {}
        self.request_count = 0
        self.robots = RobotsCache(self._fetch_robots, ttl=self.settings.robots_cache_ttl, clock=clock)

    # robots.txt -----------------------------------------------------------------------

    def _fetch_robots(self, url: str) -> tuple[int | None, str]:
        try:
            self._wait_for_slot(url, crawl_delay=None)
            response = self.session.get(url, timeout=self.settings.request_timeout)
            self.request_count += 1
            return response.status_code, response.text
        except requests.RequestException as exc:
            logger.warning("robots.txt fetch failed", extra={"url": url, "error": str(exc)})
            return None, ""

    def is_allowed(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        return self.robots.policy_for(url).can_fetch(url, self.settings.user_agent)

    # Rate limiting --------------------------------------------------------------------

    def set_host_interval(self, host_or_url: str, seconds: float) -> None:
        """Use a slower pace for one host (for sites known to rate-limit aggressively)."""
        host = _host(host_or_url) if "://" in host_or_url else host_or_url.lower()
        self._host_intervals[host] = max(seconds, self.settings.min_request_interval)

    def _wait_for_slot(self, url: str, crawl_delay: float | None) -> None:
        host = _host(url)
        interval = self._host_intervals.get(host, self.settings.min_request_interval)
        if crawl_delay:
            interval = max(interval, min(crawl_delay, MAX_CRAWL_DELAY))
        with self._lock:
            last = self._last_request.get(host)
            now = self._clock()
            wait = 0.0 if last is None else max(0.0, last + interval - now)
            # Reserve the slot before sleeping so concurrent callers queue up behind us.
            self._last_request[host] = now + wait
        if wait > 0:
            self._sleep(wait)

    def _backoff(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(float(retry_after), MAX_RETRY_AFTER)
            except ValueError:
                pass
        delay = self.settings.backoff_base * (2 ** attempt)
        return min(delay, self.settings.max_backoff) * (0.8 + random.random() * 0.4)

    # Requests -------------------------------------------------------------------------

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        host = _host(url)
        if host in self._blocked_hosts:
            raise AccessBlockedError(url, f"host blocked earlier in this run: {self._blocked_hosts[host]}")
        if not self.is_allowed(url):
            raise RobotsDisallowedError(url, unreachable=self.robots.policy_for(url).unreachable)

        crawl_delay = None
        if self.respect_robots:
            crawl_delay = self.robots.policy_for(url).crawl_delay(self.settings.user_agent)
        kwargs.setdefault("timeout", self.settings.request_timeout)

        attempts = self.settings.max_retries + 1
        last_error: str = ""
        for attempt in range(attempts):
            self._wait_for_slot(url, crawl_delay)
            try:
                response = self.session.request(method, url, **kwargs)
                self.request_count += 1
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning("transient network error", extra={"url": url, "attempt": attempt + 1, "error": last_error})
                if attempt + 1 < attempts:
                    self._sleep(self._backoff(attempt, None))
                continue

            block_reason = detect_block(response)
            if block_reason:
                self._blocked_hosts[host] = block_reason
                logger.warning("access blocked; not retrying", extra={"url": url, "reason": block_reason})
                raise AccessBlockedError(url, block_reason)

            if response.status_code == 429 or response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                logger.warning("retryable HTTP status", extra={"url": url, "attempt": attempt + 1, "status": response.status_code})
                if attempt + 1 < attempts:
                    self._sleep(self._backoff(attempt, response.headers.get("Retry-After")))
                continue

            if response.status_code >= 400:
                raise FetchError(url, f"HTTP {response.status_code}", status_code=response.status_code)
            return response

        raise FetchError(url, f"gave up after {attempts} attempts: {last_error}")

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> requests.Response:
        return self.request("POST", url, **kwargs)

    def get_json(self, url: str, **kwargs: Any) -> Any:
        return self._json(self.get(url, **kwargs))

    def post_json(self, url: str, **kwargs: Any) -> Any:
        return self._json(self.post(url, **kwargs))

    @staticmethod
    def _json(response: requests.Response) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise FetchError(response.url, "expected JSON but got something else", response.status_code) from exc

    def blocked_hosts(self) -> dict[str, str]:
        return dict(self._blocked_hosts)

    def close(self) -> None:
        self.session.close()
