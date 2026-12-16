"""Experience-level and job-category classification.

Experience
----------
* Structured minimum/maximum years from the source win.
* Otherwise years are read from the description, but only phrases tied to experience
  ("3-5 years of experience", "minimum 4 yrs exp", "at least 2 years' experience").
  Values read this way are stored with `experience_source = "description"`.
* "Fresher / Entry Level" needs an explicit signal: fresher, graduate trainee, campus hire,
  intern, entry level, new grad, or "0 years". An unstated requirement is
  "Experience Not Specified", never "fresher".
* Bands go by the minimum required years: <2 -> 0-2, 2-4, 4-6, 6-10, >=10 -> 10+.

Categories
----------
Keyword rules on the title, falling back to listed skills. A job can match several categories;
the first match in priority order is the primary one. Extend `CATEGORY_RULES` to add categories.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FRESHER = "Fresher / Entry Level"
EXP_0_2 = "0-2 Years"
EXP_2_4 = "2-4 Years"
EXP_4_6 = "4-6 Years"
EXP_6_10 = "6-10 Years"
EXP_10_PLUS = "10+ Years"
NOT_SPECIFIED = "Experience Not Specified"
EXPERIENCE_LEVELS = [FRESHER, EXP_0_2, EXP_2_4, EXP_4_6, EXP_6_10, EXP_10_PLUS, NOT_SPECIFIED]

_YEARS = r"(?:years?|yrs?)"
_EXP = r"(?:experience|exp\b|work experience|industry experience|relevant experience)"
_NUM = r"(\d{1,2}(?:\.\d)?)"
_RANGE_RE = re.compile(
    rf"{_NUM}\s*\+?\s*(?:{_YEARS})?\s*(?:-|–|—|to)\s*{_NUM}\s*\+?\s*{_YEARS}(?:'s|')?(?=[^.\n]{{0,40}}?{_EXP})", re.I
)
_RANGE_AFTER_RE = re.compile(rf"{_EXP}[^.\n\d]{{0,25}}?{_NUM}\s*\+?\s*(?:-|–|—|to)\s*{_NUM}\s*\+?\s*{_YEARS}", re.I)
# A line holding only a range ("6–9 Years") is how some feeds state the experience requirement.
_RANGE_LINE_RE = re.compile(rf"^\W*{_NUM}\s*\+?\s*(?:-|–|—|to)\s*{_NUM}\s*{_YEARS}\W*$", re.I | re.M)
# "N+ years" is an experience requirement unless it describes the company itself.
_PLUS_RE = re.compile(rf"\b{_NUM}\s*\+\s*{_YEARS}(?![^.\n]{{0,40}}(?:heritage|history|legacy|in business|of partnership|of innovation|old))", re.I)
_MIN_LATER_RE = re.compile(rf"{_EXP}[^.\n]{{0,60}}?(?:at least|minimum(?: of)?|min\.?)\s*{_NUM}\s*\+?\s*{_YEARS}", re.I)
_MIN_RE = re.compile(
    rf"(?:minimum(?: of)?|min\.?|at least|over|more than|atleast)?\s*{_NUM}\s*\+?\s*(?:\+\s*)?{_YEARS}(?:'s|')?(?=[^.\n]{{0,40}}?{_EXP})",
    re.I,
)
_MIN_AFTER_RE = re.compile(rf"{_EXP}\s*(?:of|:|-)?\s*(?:minimum|at least|min\.?)?\s*{_NUM}\s*\+?\s*{_YEARS}", re.I)
_NO_EXPERIENCE_RE = re.compile(r"\bno (?:prior |previous )?(?:work )?experience (?:is )?(?:required|needed)\b", re.I)
_FRESHER_RE = re.compile(
    r"\bfreshers?\b|\bgraduate (?:trainee|engineer trainee|programme|program)\b|\bcampus (?:hire|hiring|recruit)"
    r"|\bintern(?:ship)?s?\b|\bentry[- ]level\b|\bnew grad(?:uate)?s?\b|\brecent graduates?\b|\btrainee\b"
    r"|\bapprentice(?:ship)?\b|\buniversity graduates?\b",
    re.I,
)
# In a title ("NOC Engineer | 6 to 9yrs | Gurgaon") a years figure needs no "experience" word.
_TITLE_RANGE_RE = re.compile(rf"{_NUM}\s*(?:-|–|—|to)\s*{_NUM}\s*\+?\s*{_YEARS}\b", re.I)
_TITLE_MIN_RE = re.compile(rf"{_NUM}\s*\+\s*{_YEARS}\b|\b(?:min(?:imum)?\.?|at least)\s*{_NUM}\s*{_YEARS}\b", re.I)
_FRESHER_BODY_RE = re.compile(r"\bfreshers?\b|\bnew grad(?:uate)?s?\b|\bcampus (?:hire|hiring|recruit)", re.I)
_NOT_FRESHER_RE = re.compile(r"\bnot (?:for|suitable for|open to) freshers\b|\bno freshers\b|\bfreshers need not\b", re.I)
_MAX_SANE_YEARS = 30


@dataclass
class ExperienceResult:
    level: str
    min_years: float | None
    max_years: float | None
    source: str | None  # "source" | "description" | None
    fresher_signal: bool = False


def _years_from_text(text: str) -> tuple[float | None, float | None]:
    """Largest stated minimum (and its maximum) among experience phrases in the text."""
    best: tuple[float, float | None] | None = None

    def consider(lo: float, hi: float | None) -> None:
        nonlocal best
        if lo > _MAX_SANE_YEARS or (hi is not None and (hi > _MAX_SANE_YEARS or hi < lo)):
            return
        if best is None or lo > best[0]:
            best = (lo, hi)

    range_spans: list[tuple[int, int]] = []
    for regex in (_RANGE_RE, _RANGE_AFTER_RE, _RANGE_LINE_RE):
        for m in regex.finditer(text):
            range_spans.append(m.span())
            consider(float(m.group(1)), float(m.group(2)))
    for regex in (_MIN_RE, _MIN_AFTER_RE, _MIN_LATER_RE, _PLUS_RE):
        for m in regex.finditer(text):
            start = m.start(1)
            if any(lo <= start < hi for lo, hi in range_spans):
                continue  # the upper bound of a range ("3-5 years") is not a minimum
            consider(float(m.group(1)), None)
    return (best[0], best[1]) if best else (None, None)


def _years_from_title(title: str) -> tuple[float | None, float | None]:
    m = _TITLE_RANGE_RE.search(title or "")
    if m and float(m.group(1)) <= float(m.group(2)) <= _MAX_SANE_YEARS:
        return float(m.group(1)), float(m.group(2))
    m = _TITLE_MIN_RE.search(title or "")
    if m:
        value = float(m.group(1) or m.group(2))
        if value <= _MAX_SANE_YEARS:
            return value, None
    return None, None


def band(min_years: float) -> str:
    if min_years < 2:
        return EXP_0_2
    if min_years < 4:
        return EXP_2_4
    if min_years < 6:
        return EXP_4_6
    if min_years < 10:
        return EXP_6_10
    return EXP_10_PLUS


def classify_experience(
    title: str,
    description: str | None,
    min_years: float | None = None,
    max_years: float | None = None,
    fresher_hint: bool = False,
) -> ExperienceResult:
    """`fresher_hint`: a structured source flag such as Amazon's `university_job` or an intern worker type."""
    text = description or ""
    fresher = fresher_hint or bool(_FRESHER_RE.search(title)) or bool(_NO_EXPERIENCE_RE.search(text))
    # In the body only unambiguous wording counts ("mentor interns" in a senior role must not).
    fresher_body = bool(_FRESHER_BODY_RE.search(text)) and not _NOT_FRESHER_RE.search(text)

    source = "source" if min_years is not None else None
    if min_years is None:
        min_years, extracted_max = _years_from_title(title)
        if min_years is None:
            min_years, extracted_max = _years_from_text(text)
        if min_years is not None:
            source = "description"
            max_years = max_years if max_years is not None else extracted_max

    if min_years is not None:
        if min_years == 0 and (fresher or fresher_body):
            return ExperienceResult(FRESHER, min_years, max_years, source, True)
        return ExperienceResult(band(min_years), min_years, max_years, source, fresher)
    if fresher or fresher_body:
        return ExperienceResult(FRESHER, None, None, None, True)
    return ExperienceResult(NOT_SPECIFIED, None, None, None, False)


# --- categories -------------------------------------------------------------------------

CATEGORY_RULES: dict[str, str] = {
    "SAP": r"\bsap\b|\babap\b|\bs/?4 ?hana\b",
    "Salesforce": r"salesforce|\bsfdc\b",
    "Cybersecurity": r"secur|cyber|\bsoc\b|penetration|\biam\b|\bsiem\b|vulnerab|threat|forensic",
    "AI / ML Engineer": r"machine learning|\bml\b|\bai\b|artificial intelligence|deep learning|\bnlp\b|computer vision|\bllm|gen ?ai|mlops",
    "Data Scientist": r"data scien",
    "Data Engineer": r"data engineer|\betl\b|big data|\bspark\b|databricks|snowflake|data warehous|data platform|data pipeline",
    "Data Analyst": r"data analy|business intelligence|\bbi\b|power ?bi|tableau|analytics",
    "Database Administrator": r"\bdba\b|database admin|database engineer",
    "DevOps Engineer": r"devops|\bsre\b|site reliability|ci/cd|kubernetes|platform engineer",
    "Cloud Engineer": r"\bcloud\b|\baws\b|azure|\bgcp\b",
    "Network Engineer": r"network",
    "QA / Software Testing": r"\bqa\b|quality assurance|\btest|\bsdet\b|quality engineer",
    "Full Stack Developer": r"full ?-?stack",
    "Frontend Developer": r"front ?-?end|\breact\b|angular|\bui developer|\bui engineer",
    "Backend Developer": r"back ?-?end",
    "Java Developer": r"\bjava\b(?!script)",
    "Python Developer": r"python",
    "Business Analyst": r"business analy|\bba\b|functional analyst",
    "Project Manager": r"project manag|program manag|scrum master|delivery manag|\bpmo\b",
    "Technical Support": r"support|service desk|help ?desk|\bl[123] engineer",
    "Software Developer": r"develop|software engineer|programmer|\bsde\b|application engineer|\bcoder\b",
}
JOB_CATEGORIES = list(CATEGORY_RULES)
_COMPILED = {name: re.compile(pattern, re.I) for name, pattern in CATEGORY_RULES.items()}


@dataclass
class CategoryResult:
    primary: str | None
    all: list[str] = field(default_factory=list)


def classify_category(title: str, skills: list[str] | None = None) -> CategoryResult:
    matches = [name for name, rx in _COMPILED.items() if rx.search(title or "")]
    if not matches and skills:
        joined = " | ".join(skills)
        matches = [name for name, rx in _COMPILED.items() if rx.search(joined)]
    return CategoryResult(matches[0] if matches else None, matches)
