"""robots.txt parsing and matching per RFC 9309.

The standard library's `urllib.robotparser` ignores `*` and `$` wildcards, which several of
our target sites use (for example Accenture's `*/careers/jobsearch?` and SAP's `/*?q=`),
so we implement matching ourselves:

* Groups are selected by user-agent product token (case-insensitive); fall back to `*`.
* The longest matching rule wins; on a tie, `Allow` wins.
* `*` matches any sequence of characters; a trailing `$` anchors the end of the URL.
* HTTP 4xx for robots.txt means "no restrictions"; 5xx or a network failure means
  "assume everything is disallowed" (we retry later).
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass
class _Rule:
    allow: bool
    pattern: str
    regex: re.Pattern[str]


@dataclass
class _Group:
    agents: list[str] = field(default_factory=list)
    rules: list[_Rule] = field(default_factory=list)
    crawl_delay: float | None = None


def _compile(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    regex = "".join(".*" if ch == "*" else re.escape(ch) for ch in pattern)
    return re.compile(regex + ("$" if anchored else ""))


class RobotsPolicy:
    """Parsed robots.txt for one host."""

    def __init__(self, groups: list[_Group], allow_all: bool = False, disallow_all: bool = False,
                 unreachable: bool = False):
        self._groups = groups
        self.allow_all = allow_all
        self.disallow_all = disallow_all
        self.unreachable = unreachable  # robots.txt could not be fetched; everything is off-limits for now

    # Constructors -----------------------------------------------------------------

    @classmethod
    def allow_everything(cls) -> "RobotsPolicy":
        return cls([], allow_all=True)

    @classmethod
    def disallow_everything(cls) -> "RobotsPolicy":
        return cls([], disallow_all=True)

    @classmethod
    def parse(cls, text: str) -> "RobotsPolicy":
        groups: list[_Group] = []
        current: _Group | None = None
        last_was_agent = False
        for raw_line in text.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            key, value = (part.strip() for part in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if current is None or not last_was_agent:
                    current = _Group()
                    groups.append(current)
                current.agents.append(value.lower())
                last_was_agent = True
                continue
            last_was_agent = False
            if current is None:
                continue  # rules before any user-agent line are ignored
            if key in ("allow", "disallow"):
                if not value:
                    continue  # empty Disallow means "allow everything" for this group
                current.rules.append(_Rule(key == "allow", value, _compile(value)))
            elif key == "crawl-delay":
                try:
                    current.crawl_delay = float(value)
                except ValueError:
                    pass
        return cls(groups)

    # Queries ----------------------------------------------------------------------

    def _groups_for(self, user_agent: str) -> list[_Group]:
        token = re.split(r"[/\s]", user_agent.strip(), maxsplit=1)[0].lower()
        specific = [g for g in self._groups if any(a and a != "*" and a in token for a in g.agents)]
        if specific:
            return specific
        return [g for g in self._groups if "*" in g.agents]

    def can_fetch(self, url: str, user_agent: str) -> bool:
        if self.allow_all:
            return True
        if self.disallow_all:
            return False
        parts = urlsplit(url)
        path = parts.path or "/"
        if path == "/robots.txt":
            return True
        target = path + (f"?{parts.query}" if parts.query else "")
        best: _Rule | None = None
        for group in self._groups_for(user_agent):
            for rule in group.rules:
                if rule.regex.match(target):
                    if (
                        best is None
                        or len(rule.pattern) > len(best.pattern)
                        or (len(rule.pattern) == len(best.pattern) and rule.allow and not best.allow)
                    ):
                        best = rule
        return True if best is None else best.allow

    def crawl_delay(self, user_agent: str) -> float | None:
        delays = [g.crawl_delay for g in self._groups_for(user_agent) if g.crawl_delay is not None]
        return max(delays) if delays else None


class RobotsCache:
    """Fetches and caches robots.txt per scheme+host."""

    ERROR_TTL = 15 * 60  # retry an unreachable robots.txt after 15 minutes

    def __init__(self, fetch, ttl: int, clock=time.monotonic):
        """`fetch(url) -> (status_code | None, text)`; status None means a network failure."""
        self._fetch = fetch
        self._ttl = ttl
        self._clock = clock
        self._cache: dict[str, tuple[float, RobotsPolicy]] = {}
        self._lock = threading.Lock()

    def policy_for(self, url: str) -> RobotsPolicy:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        now = self._clock()
        with self._lock:
            cached = self._cache.get(origin)
            if cached and cached[0] > now:
                return cached[1]
        status, text = self._fetch(origin + "/robots.txt")
        if status is not None and 200 <= status < 300:
            policy, ttl = RobotsPolicy.parse(text), self._ttl
        elif status is not None and 400 <= status < 500:
            policy, ttl = RobotsPolicy.allow_everything(), self._ttl
        else:
            policy, ttl = RobotsPolicy([], disallow_all=True, unreachable=True), self.ERROR_TTL
        with self._lock:
            self._cache[origin] = (now + ttl, policy)
        return policy
