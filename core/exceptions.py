"""Exception hierarchy shared by the HTTP layer and the scrapers."""

from __future__ import annotations


class ScraperError(Exception):
    """Base class for all scraping errors."""


class RobotsDisallowedError(ScraperError):
    """robots.txt does not allow us to fetch this URL."""

    def __init__(self, url: str, unreachable: bool = False):
        if unreachable:
            message = f"robots.txt could not be fetched (network or server error), so nothing is fetched from this site for now: {url}"
        else:
            message = f"robots.txt disallows {url}"
        super().__init__(message)
        self.url = url
        self.unreachable = unreachable


class AccessBlockedError(ScraperError):
    """The site refused automated access (HTTP 401/403, bot challenge, CAPTCHA).

    We never try to get around this: the scraper stops for this run and records it.
    """

    def __init__(self, url: str, reason: str):
        super().__init__(f"access blocked for {url}: {reason}")
        self.url = url
        self.reason = reason


class FetchError(ScraperError):
    """A request failed after all retries, or returned a non-retryable error status."""

    def __init__(self, url: str, message: str, status_code: int | None = None):
        super().__init__(f"{message} ({url})")
        self.url = url
        self.status_code = status_code


class ParseError(ScraperError):
    """The response did not have the structure the scraper expects (the source probably changed)."""
