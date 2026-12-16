"""Rank jobs against a resume profile.

Score (0-100) = 60% skills + 25% experience fit + 15% title similarity.

* Skills: the share of the job's skills the candidate has, out of at most 8 (so a description
  listing 30 technologies doesn't make every job unreachable) and at least 3 (so one shared skill
  isn't a perfect match). A company's own platform (AWS at Amazon, Azure at Microsoft) counts only
  when the job title names it, because it appears in every one of its descriptions. Broad skills such as
  "Communication" count a third as much as specific ones. Jobs with no recognisable skills (thin
  sources such as Tech Mahindra) get a skill score of 0 and are matched on title alone.
* Experience: 1.0 inside the job's published range; falls off by a third per missing year below it
  and more gently above it. A job that publishes no experience requirement scores 0.5 (unknown,
  neither a match nor a mismatch). Without the candidate's years, experience is not scored.
* Title: word overlap between the job title and the candidate's past titles (seniority words such as
  "Senior" ignored).

A job is shown only if it shares at least one specific skill with the resume, or its title closely
matches a past title.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from database.search import JobRow
from engine.skills import GENERIC_SKILLS, extract_skills

WEIGHTS = {"skills": 0.60, "experience": 0.25, "title": 0.15}
SKILL_CAP = 8
SKILL_FLOOR = 3  # full skill marks need at least this many matched skills
# A company's own platform appears in its boilerplate ("Amazon Web Services", "Microsoft Azure"), so for
# that company it counts as a required skill only when the job title names it.
BRAND_SKILLS = {
    "amazon": {"AWS"}, "microsoft": {"Azure", "Azure DevOps", "Power BI", "Dynamics 365", "SharePoint", "Power Apps"},
    "google": {"GCP", "BigQuery", "Android"}, "oracle": {"Oracle Database", "Oracle Fusion", "Java"},
    "sap": {"SAP", "SAP FICO", "SAP MM", "SAP SD", "SAP HANA", "SAP BASIS"}, "ibm": {"Mainframe"},
}
GENERIC_WEIGHT = 1 / 3
_TITLE_STOPWORDS = {
    "senior", "sr", "junior", "jr", "lead", "principal", "staff", "associate", "assistant", "trainee", "intern",
    "i", "ii", "iii", "iv", "1", "2", "3", "and", "of", "the", "for", "in", "with", "&", "-", "/",
}


@dataclass
class Candidate:
    skills: list[str]
    years: float | None = None
    titles: list[str] = field(default_factory=list)


@dataclass
class Match:
    job: JobRow
    score: int
    matched: list[str]
    missing: list[str]
    skills_score: float
    experience_score: float | None
    title_score: float


def job_skills(job: JobRow) -> list[str]:
    """Skills the job asks for: what the source published plus what its title/description mention."""
    published = extract_skills(" ; ".join(job.required_skills + job.preferred_skills))
    found = extract_skills(job.title, job.description_text)
    brand = BRAND_SKILLS.get(job.company_key, set())
    if brand:
        in_title = set(extract_skills(job.title))
        found = [s for s in found if s not in brand or s in in_title]
    return published + [s for s in found if s not in published]


def _weight(skill: str) -> float:
    return GENERIC_WEIGHT if skill in GENERIC_SKILLS else 1.0


def skill_score(candidate: set[str], wanted: list[str]) -> tuple[float, list[str], list[str]]:
    considered = wanted[:SKILL_CAP * 2]  # most-mentioned first, so the tail is incidental
    matched = [s for s in considered if s in candidate]
    missing = [s for s in considered if s not in candidate]
    if not considered:
        return 0.0, [], []
    total = sum(_weight(s) for s in considered)
    cap = max(SKILL_FLOOR, min(total, sum(sorted((_weight(s) for s in considered), reverse=True)[:SKILL_CAP])))
    return min(1.0, sum(_weight(s) for s in matched) / cap), matched, missing


def experience_score(years: float | None, job: JobRow) -> float | None:
    if years is None:
        return None
    lo, hi = job.min_experience_years, job.max_experience_years
    if lo is None and hi is None:
        if job.experience_level and job.experience_level.startswith("Fresher"):
            lo, hi = 0.0, 1.0
        else:
            return 0.5
    lo = lo if lo is not None else 0.0
    hi = hi if hi is not None else lo + 4
    if lo <= years <= hi:
        return 1.0
    if years < lo:
        return max(0.0, 1 - (lo - years) / 3)
    return max(0.2, 1 - (years - hi) / 6)


def _title_words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9+#.]+", title.lower()) if w not in _TITLE_STOPWORDS}


def title_score(job_title: str, titles: list[str]) -> float:
    words = _title_words(job_title)
    best = 0.0
    for title in titles:
        mine = _title_words(title)
        if words and mine:
            best = max(best, len(words & mine) / len(words | mine))
    return best


def score_job(candidate: Candidate, job: JobRow, wanted: list[str] | None = None) -> Match:
    wanted = job_skills(job) if wanted is None else wanted
    s, matched, missing = skill_score(set(candidate.skills), wanted)
    e = experience_score(candidate.years, job)
    t = title_score(job.title, candidate.titles)
    if e is None:  # experience unknown: share its weight between skills and title
        total = (s * WEIGHTS["skills"] + t * WEIGHTS["title"]) / (WEIGHTS["skills"] + WEIGHTS["title"])
    else:
        total = s * WEIGHTS["skills"] + e * WEIGHTS["experience"] + t * WEIGHTS["title"]
    return Match(job, round(total * 100), matched, missing, s, e, t)


def is_relevant(match: Match) -> bool:
    return any(s not in GENERIC_SKILLS for s in match.matched) or match.title_score >= 0.5


def rank_jobs(candidate: Candidate, jobs: list[JobRow], skills_by_job: dict[int, list[str]] | None = None,
              min_score: int = 0) -> list[Match]:
    """Relevant jobs with score >= min_score, best first (then newest)."""
    matches = []
    for job in jobs:
        wanted = skills_by_job.get(job.id) if skills_by_job is not None else None
        match = score_job(candidate, job, wanted)
        if match.score >= min_score and is_relevant(match):
            matches.append(match)
    matches.sort(key=lambda m: (-m.score, -(m.job.first_discovered_at.timestamp() if m.job.first_discovered_at else 0)))
    return matches
