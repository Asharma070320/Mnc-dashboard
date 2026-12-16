"""Test doubles that keep tests independent of live websites."""

from __future__ import annotations

from collections import deque
from dataclasses import replace

import requests
from requests.structures import CaseInsensitiveDict

from config.settings import Settings
from core.http_client import HttpClient


def make_response(status: int = 200, body: str = "", content_type: str = "text/html", url: str = "", headers=None):
    response = requests.Response()
    response.status_code = status
    response._content = body.encode("utf-8")
    response.headers = CaseInsensitiveDict({"content-type": content_type, **(headers or {})})
    response.url = url
    response.encoding = "utf-8"
    return response


class FakeSession(requests.Session):
    """Returns queued responses (or raises queued exceptions) per URL; records every call."""

    def __init__(self, routes: dict[str, list] | None = None, robots: dict[str, str] | None = None):
        super().__init__()
        self.routes = {url: deque(items) for url, items in (routes or {}).items()}
        self.robots = robots or {}
        self.calls: list[tuple[str, str]] = []

    def request(self, method, url, **kwargs):  # noqa: D401 - mimics requests.Session.request
        self.calls.append((method, url))
        if url.endswith("/robots.txt"):
            text = self.robots.get(url)
            return make_response(404, "", url=url) if text is None else make_response(200, text, "text/plain", url)
        queue = self.routes.get(url)
        if not queue:
            raise AssertionError(f"unexpected request {method} {url}")
        item = queue.popleft() if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        item.url = url
        return item

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)


class FakeClock:
    def __init__(self):
        self.now = 1000.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(session: FakeSession, clock: FakeClock | None = None, **overrides) -> HttpClient:
    clock = clock or FakeClock()
    settings = replace(Settings(), min_request_interval=1.0, max_retries=2, backoff_base=1.0, **overrides)
    return HttpClient(settings, session=session, sleep=clock.sleep, clock=clock.time)
