"""Duplicate handling.

1. Exact duplicates: the same job (same `job_uid`) appearing more than once in one run, e.g.
   Workday listing it under two location facets. `dedupe_batch` keeps the most complete copy.
2. Probable duplicates: a different job ID with the same company, title, location and an
   identical description, i.e. the same opening posted twice or reposted under a new ID. These
   are *flagged* (`duplicate_of_id`) rather than deleted. Openings that share only a title and
   city (bulk hiring under separate requisitions) are real separate jobs and are not flagged.
"""

from __future__ import annotations

from typing import Iterable

from engine.job_normalizer import TRACKED_FIELDS, NormalizedJob


def _completeness(job: NormalizedJob) -> tuple[int, int]:
    return (int(job.detail_complete), sum(getattr(job, f) is not None for f in TRACKED_FIELDS))


def dedupe_batch(jobs: Iterable[NormalizedJob]) -> tuple[list[NormalizedJob], int]:
    """Return one record per job_uid (the most complete) and how many copies were dropped."""
    best: dict[str, NormalizedJob] = {}
    order: list[str] = []
    dropped = 0
    for job in jobs:
        current = best.get(job.job_uid)
        if current is None:
            best[job.job_uid] = job
            order.append(job.job_uid)
            continue
        dropped += 1
        if _completeness(job) > _completeness(current):
            best[job.job_uid] = job
    return [best[uid] for uid in order], dropped


def _place(city: str | None, location: str | None) -> str:
    return (city or location or "").strip().lower()


def is_probable_duplicate(
    title_normalized: str,
    city: str | None,
    location: str | None,
    description_text: str | None,
    other_title_normalized: str,
    other_city: str | None,
    other_location: str | None,
    other_description_text: str | None,
) -> bool:
    if not description_text or not other_description_text:
        return False  # without a description we can't tell a repost from a parallel opening
    return (
        title_normalized == other_title_normalized
        and _place(city, location) == _place(other_city, other_location)
        and description_text.strip() == other_description_text.strip()
    )
