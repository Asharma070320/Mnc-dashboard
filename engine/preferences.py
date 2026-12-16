"""User preferences ("watch lists"): which jobs a user cares about. Used by the dashboard's
"My watch lists" page and by notifications.

A job matches a preference when every criterion that is set matches (empty = no restriction):
* companies: the job's company key is listed;
* keywords / skills: at least one keyword or skill appears as a whole word or phrase in the title,
  skills or description (case-insensitive). Keywords and skills are pooled: either is enough;
* categories: the job has one of them (primary or secondary category);
* cities: the job is in one of them; "Remote" matches remote jobs the India filter kept;
* experience_levels: the job's level is listed;
* include_freshers=False drops "Fresher / Entry Level" jobs even when no levels are listed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import UserPreference
from database.search import JobRow
from engine.job_classifier import FRESHER


@dataclass
class Preference:
    name: str
    keywords: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    cities: list[str] = field(default_factory=list)
    companies: list[str] = field(default_factory=list)
    experience_levels: list[str] = field(default_factory=list)
    include_freshers: bool = True
    active: bool = True
    notify_telegram: bool = False
    notify_email: bool = False
    id: int | None = None

    def is_empty(self) -> bool:
        return not any((self.keywords, self.skills, self.categories, self.cities, self.companies,
                        self.experience_levels)) and self.include_freshers


@lru_cache(maxsize=512)
def _term_pattern(term: str) -> re.Pattern:
    # \b fails next to symbols ("C++", ".NET"), so use explicit non-word lookarounds
    return re.compile(rf"(?<![\w]){re.escape(term.strip())}(?![\w])", re.I)


def _contains(term: str, *texts: str | None) -> bool:
    pattern = _term_pattern(term)
    return any(text and pattern.search(text) for text in texts)


def matches(job: JobRow, pref: Preference) -> bool:
    if pref.companies and job.company_key not in pref.companies:
        return False
    if not pref.include_freshers and job.experience_level == FRESHER:
        return False
    if pref.experience_levels and job.experience_level not in pref.experience_levels:
        return False
    if pref.categories and not ({job.job_category, *job.job_categories} & set(pref.categories)):
        return False
    if pref.cities:
        wanted = {c.lower() for c in pref.cities}
        places = {c.lower() for c in (job.city,) if c}
        if not (places & wanted) and not ("remote" in wanted and job.is_remote):
            location = job.location or ""
            if not any(_contains(c, location) for c in pref.cities if c.lower() != "remote"):
                return False
    terms = [t for t in [*pref.keywords, *pref.skills] if t.strip()]
    if terms:
        skills = ", ".join([*job.required_skills, *job.preferred_skills])
        if not any(_contains(t, job.title, skills, job.description_text) for t in terms):
            return False
    return True


def matching_terms(job: JobRow, pref: Preference) -> list[str]:
    """Which keywords/skills a matching job contains (for display and alert text)."""
    skills = ", ".join([*job.required_skills, *job.preferred_skills])
    return [t for t in [*pref.keywords, *pref.skills] if t.strip() and _contains(t, job.title, skills, job.description_text)]


# --- storage ------------------------------------------------------------------------


def _clean_list(values: Iterable[str] | None) -> list[str]:
    seen, result = set(), []
    for value in values or []:
        value = (value or "").strip()
        if value and value.lower() not in seen:
            seen.add(value.lower())
            result.append(value)
    return result


def _to_pref(model: UserPreference) -> Preference:
    return Preference(
        id=model.id, name=model.name, active=model.active,
        keywords=list(model.keywords or []), skills=list(model.skills or []),
        categories=list(model.categories or []), cities=list(model.cities or []),
        companies=list(model.companies or []), experience_levels=list(model.experience_levels or []),
        include_freshers=model.include_freshers, notify_telegram=model.notify_telegram,
        notify_email=model.notify_email,
    )


def list_preferences(session: Session, active_only: bool = False) -> list[Preference]:
    query = select(UserPreference).order_by(UserPreference.name)
    if active_only:
        query = query.where(UserPreference.active.is_(True))
    return [_to_pref(m) for m in session.scalars(query)]


def save_preference(session: Session, pref: Preference) -> Preference:
    name = pref.name.strip()
    if not name:
        raise ValueError("a watch list needs a name")
    model = session.get(UserPreference, pref.id) if pref.id else None
    clash = session.scalar(select(UserPreference).where(UserPreference.name == name))
    if clash is not None and (model is None or clash.id != model.id):
        raise ValueError(f"a watch list named {name!r} already exists")
    if model is None:
        model = UserPreference(name=name)
        session.add(model)
    model.name = name
    model.active = pref.active
    model.keywords = _clean_list(pref.keywords)
    model.skills = _clean_list(pref.skills)
    model.categories = _clean_list(pref.categories)
    model.cities = _clean_list(pref.cities)
    model.companies = _clean_list(pref.companies)
    model.experience_levels = _clean_list(pref.experience_levels)
    model.include_freshers = pref.include_freshers
    model.notify_telegram = pref.notify_telegram
    model.notify_email = pref.notify_email
    session.flush()
    return _to_pref(model)


def delete_preference(session: Session, pref_id: int) -> None:
    model = session.get(UserPreference, pref_id)
    if model is not None:
        session.delete(model)
        session.flush()
