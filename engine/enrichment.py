"""Applies the India filter and the classifiers to a normalized job (new or already stored)."""

from __future__ import annotations

import re
from typing import Any

from engine.india_filter import IndiaDecision, decide
from engine.job_classifier import classify_category, classify_experience
from engine.job_normalizer import NormalizedJob, content_hash

_FRESHER_LABEL = re.compile(r"fresher|graduate|intern|entry|campus|student|apprentice", re.I)


def fresher_hint(extra: dict[str, Any] | None) -> bool:
    """Structured source flags that mark entry-level roles (never free text)."""
    extra = extra or {}
    if extra.get("university_job") is True or extra.get("is_intern") is True:
        return True
    label = extra.get("experience_level") or extra.get("worker_sub_type") or ""
    return bool(isinstance(label, str) and _FRESHER_LABEL.search(label))


def classify(job: NormalizedJob) -> NormalizedJob:
    """Fill experience level, categories, and description-derived experience years."""
    experience = classify_experience(
        job.title,
        job.description_text,
        job.min_experience_years,
        job.max_experience_years,
        fresher_hint=fresher_hint(job.extra),
    )
    job.experience_level = experience.level
    job.experience_source = experience.source
    if experience.source == "description":
        job.min_experience_years = experience.min_years
        job.max_experience_years = experience.max_years
    category = classify_category(job.title, job.required_skills)
    job.job_category = category.primary
    job.job_categories = category.all or None
    job.content_hash = content_hash(job.tracked_values())
    return job


def india_decision(job: NormalizedJob) -> IndiaDecision:
    return decide(job.location_raw, job.country, job.description_text, job.is_remote)


def reclassify_stored(session) -> dict[str, int]:
    """Re-run the India filter and classifiers over every stored job (after rule changes).

    Jobs that turn out not to be in India are deleted; they should never have been stored.
    """
    from sqlalchemy import select

    from database.models import Job
    from engine.job_normalizer import TRACKED_FIELDS

    counts = {"checked": 0, "removed_non_india": 0, "changed": 0}
    for job in session.scalars(select(Job)).all():
        counts["checked"] += 1
        decision = decide(job.location_raw, job.country, job.description_text, job.is_remote)
        if not decision.include:
            session.delete(job)
            counts["removed_non_india"] += 1
            continue
        from_description = job.experience_source == "description"
        experience = classify_experience(
            job.title,
            job.description_text,
            None if from_description else job.min_experience_years,
            None if from_description else job.max_experience_years,
            fresher_hint=fresher_hint(job.extra),
        )
        category = classify_category(job.title, job.required_skills)
        before = (job.experience_level, job.job_category, job.min_experience_years, job.max_experience_years)
        job.experience_level = experience.level
        job.experience_source = experience.source
        if experience.source == "description" or from_description:
            job.min_experience_years = experience.min_years
            job.max_experience_years = experience.max_years
        job.job_category = category.primary
        job.job_categories = category.all or None
        job.india_reason = decision.reason
        job.content_hash = content_hash({name: getattr(job, name) for name in TRACKED_FIELDS})
        if before != (job.experience_level, job.job_category, job.min_experience_years, job.max_experience_years):
            counts["changed"] += 1
    session.flush()
    return counts
