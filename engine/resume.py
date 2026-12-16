"""Read a resume (PDF, Word or text) and pull out what job matching needs.

Everything happens in memory on this computer: the file is never written to disk, logged or sent
anywhere. The results are suggestions the user reviews and corrects on the dashboard.

What is extracted:
* text: from PDF (pypdf), DOCX (python-docx, including tables) or plain text. Scanned PDFs have no
  text layer; they are reported as unreadable rather than guessed at.
* skills: via the shared vocabulary in engine/skills.py.
* years of experience: a stated total ("6+ years of experience") if there is one, otherwise the
  date ranges in the experience section ("Jan 2019 – Present"), overlaps merged. Education dates are
  excluded. When neither is found, it is left empty (not assumed to be zero).
* job titles: short lines in the experience section that name a role (engineer, analyst, ...).
* cities: Indian cities mentioned, as a suggestion for the location filter.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date

from engine.india_locations import find_cities
from engine.skills import extract_skills

MAX_RESUME_BYTES = 5 * 1024 * 1024
SUPPORTED = (".pdf", ".docx", ".txt")


class ResumeError(ValueError):
    """The file can't be read as a resume (wrong type, too large, encrypted, or no text)."""


@dataclass
class ResumeProfile:
    text: str
    skills: list[str] = field(default_factory=list)
    years: float | None = None
    years_basis: str = ""  # "stated" | "dates" | ""
    titles: list[str] = field(default_factory=list)
    cities: list[str] = field(default_factory=list)


# --- text extraction ----------------------------------------------------------------


def extract_text(filename: str, data: bytes) -> str:
    name = (filename or "").lower()
    if len(data) > MAX_RESUME_BYTES:
        raise ResumeError("the file is larger than 5 MB")
    if name.endswith(".pdf"):
        text = _pdf_text(data)
    elif name.endswith(".docx"):
        text = _docx_text(data)
    elif name.endswith(".txt"):
        text = data.decode("utf-8", errors="replace")
    else:
        raise ResumeError("upload a PDF, Word (.docx) or text file")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    if len(re.sub(r"\W", "", text)) < 50:
        raise ResumeError("no readable text found (a scanned or image-only PDF needs text recognition first)")
    return text


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:  # noqa: BLE001 - any failure here means a password is needed
                raise ResumeError("the PDF is password-protected") from None
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except PdfReadError as exc:
        raise ResumeError(f"the PDF could not be read ({exc})") from None


def _docx_text(data: bytes) -> str:
    from docx import Document

    try:
        document = Document(io.BytesIO(data))
    except Exception:  # noqa: BLE001 - python-docx raises several types for corrupt files
        raise ResumeError("the Word file could not be read") from None
    lines = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(lines)


# --- sections -----------------------------------------------------------------------

_HEADING_RE = re.compile(
    r"^\s*(?P<name>(?:professional |work |relevant |employment |career )?(?:experience|employment history|work history)"
    r"|education(?:al)? (?:qualifications?|background)?|education|academics?|academic (?:details|qualifications?)"
    r"|projects?|academic projects|personal projects|skills|technical skills|key skills|core competencies"
    r"|certifications?|achievements|awards|publications|summary|profile|professional summary|objective"
    r"|languages|interests|hobbies|personal details|declaration|internships?|training)\s*:?\s*$",
    re.I | re.M,
)
_EXPERIENCE_HEADINGS = re.compile(r"experience|employment|work history|internship", re.I)


def sections(text: str) -> dict[str, str]:
    """Heading (lower-case) -> text under it. Text before the first heading is under ''."""
    found: dict[str, str] = {}
    matches = list(_HEADING_RE.finditer(text))
    found[""] = text[: matches[0].start()] if matches else text
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        name = match.group("name").strip().lower()
        found[name] = found.get(name, "") + "\n" + text[match.end():end]
    return found


def experience_text(text: str) -> str | None:
    parts = [body for name, body in sections(text).items() if name and _EXPERIENCE_HEADINGS.search(name)]
    return "\n".join(parts) if parts else None


# --- experience ---------------------------------------------------------------------

_STATED_RE = re.compile(
    r"(?<![\d.])(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)(?:\s+and\s+\d{1,2}\s+months?)?"
    r"(?:\s+of)?\s+(?:total\s+|overall\s+|professional\s+|relevant\s+|industry\s+|it\s+|work\s+|hands[- ]on\s+)*"
    r"(?:experience|exp\b)",
    re.I,
)
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"


def _point_pattern(p: str) -> str:
    """One end of a date range: "Jan 2019", "Jan '19", "07/2018" or "2018". Groups are prefixed with p."""
    return (rf"(?:(?P<{p}m>{_MONTH})\.?,?\s*'?(?P<{p}y>(?:19|20)?\d{{2}})"
            rf"|(?P<{p}n>\d{{1,2}})\s*[/.-]\s*(?P<{p}ny>(?:19|20)\d{{2}})"
            rf"|(?P<{p}yo>(?:19|20)\d{{2}}))")


_RANGE_RE = re.compile(
    _point_pattern("a") + r"\s*(?:-|–|—|to|till|until)\s*"
    + rf"(?:(?P<present>present|current|now|till date|to date|ongoing|date)|{_point_pattern('b')})",
    re.I,
)
_EDUCATION_WORDS = re.compile(r"\b(?:b\.?\s?tech|m\.?\s?tech|b\.?e\b|b\.?sc|m\.?sc|bca|mca|mba|b\.?com|university|college|"
                              r"school|institute|cgpa|gpa|degree|bachelor|master|class (?:x|xii)|hsc|ssc|10th|12th)", re.I)


def _point(match: re.Match, p: str) -> tuple[int, int] | None:
    get = match.group
    if get(f"{p}m"):
        year = int(get(f"{p}y"))
        year += 2000 if year < 100 else 0
        return year, _MONTHS[get(f"{p}m")[:3].lower()]
    if get(f"{p}n"):
        month = int(get(f"{p}n"))
        return (int(get(f"{p}ny")), month) if 1 <= month <= 12 else None
    if get(f"{p}yo"):
        return int(get(f"{p}yo")), 1
    return None


def date_ranges(text: str, today: date | None = None) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """(start, end) as (year, month) for each employment-looking date range, education lines skipped."""
    today = today or date.today()
    ranges = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        context = " ".join(lines[max(0, index - 1): index + 2])
        if _EDUCATION_WORDS.search(context):
            continue
        for match in _RANGE_RE.finditer(line):
            start = _point(match, "a")
            end = (today.year, today.month) if match.group("present") else _point(match, "b")
            if not start or not end:
                continue
            if match.group("byo") and not match.group("present"):
                end = (end[0], 12)  # "2018 - 2021": count to the end of the final year
            if start <= end and 1970 <= start[0] <= today.year and end <= (today.year, today.month):
                ranges.append((start, end))
    return ranges


def months_covered(ranges: list[tuple[tuple[int, int], tuple[int, int]]]) -> int:
    """Total months across the ranges, counting overlapping jobs once."""
    months: set[int] = set()
    for (sy, sm), (ey, em) in ranges:
        months.update(range(sy * 12 + sm, ey * 12 + em + 1))
    return len(months)


def estimate_years(text: str, today: date | None = None) -> tuple[float | None, str]:
    stated = [float(m.group(1)) for m in _STATED_RE.finditer(text) if 0 < float(m.group(1)) <= 45]
    if stated:
        return max(stated), "stated"
    body = experience_text(text)
    ranges = date_ranges(body if body is not None else text, today)
    if not ranges:
        return None, ""
    return round(months_covered(ranges) / 12, 1), "dates"


# --- titles -------------------------------------------------------------------------

_ROLE_RE = re.compile(
    r"\b(?:engineer|developer|consultant|analyst|architect|manager|lead|scientist|specialist|administrator|"
    r"designer|tester|programmer|associate|intern|trainee|executive|officer|accountant|auditor|director|"
    r"head|recruiter|advisor|devops|sre)\b",
    re.I,
)
_SPLIT_RE = re.compile(r"\s+(?:[|@–—]|-\s|at\s)\s*|,\s+(?=[A-Z])")


def job_titles(text: str, limit: int = 5) -> list[str]:
    body = experience_text(text) or ""
    titles: list[str] = []
    for line in body.splitlines():
        line = _RANGE_RE.sub("", line).strip(" •·*-–—|,\t")
        if not line or len(line) > 80 or line.endswith("."):
            continue
        for part in _SPLIT_RE.split(line):
            part = part.strip(" •·*-–—|,()")
            if _ROLE_RE.search(part) and 2 <= len(part) <= 60 and len(part.split()) <= 7:
                if part.lower() not in {t.lower() for t in titles}:
                    titles.append(part)
                break
        if len(titles) >= limit:
            break
    return titles


# --- all together -------------------------------------------------------------------


def parse_resume(filename: str, data: bytes, today: date | None = None) -> ResumeProfile:
    text = extract_text(filename, data)
    years, basis = estimate_years(text, today)
    return ResumeProfile(
        text=text,
        skills=extract_skills(text),
        years=years,
        years_basis=basis,
        titles=job_titles(text),
        cities=find_cities(text),
    )
