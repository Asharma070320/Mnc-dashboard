"""Phenom People career sites: data is embedded in each page as `phApp.ddo = {...};`."""

from __future__ import annotations

import json
import re
from typing import Any

from core.exceptions import ParseError

_DDO_RE = re.compile(r"phApp\.ddo\s*=\s*(\{.*?\});\s*phApp", re.S)


def extract_ddo(html: str) -> dict[str, Any]:
    match = _DDO_RE.search(html)
    if not match:
        raise ParseError("phenom: page has no phApp.ddo data")
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise ParseError(f"phenom: phApp.ddo is not valid JSON ({exc})") from exc


def search_results(ddo: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    block = ddo.get("eagerLoadRefineSearch") or {}
    jobs = (block.get("data") or {}).get("jobs")
    if not isinstance(jobs, list):
        raise ParseError("phenom: search data has no jobs list")
    return jobs, int(block.get("totalHits") or 0)


def job_detail(ddo: dict[str, Any]) -> dict[str, Any] | None:
    job = ((ddo.get("jobDetail") or {}).get("data") or {}).get("job")
    return job if isinstance(job, dict) else None
