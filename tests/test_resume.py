"""Resume upload: skill vocabulary, reading PDF/Word/text, experience and titles, job scoring."""

import io
from dataclasses import replace
from datetime import date

import pytest

from database.search import JobRow
from engine.resume import (
    MAX_RESUME_BYTES, ResumeError, date_ranges, estimate_years, extract_text, job_titles, months_covered, parse_resume,
)
from engine.resume_match import Candidate, experience_score, job_skills, rank_jobs, score_job, skill_score, title_score
from engine.skills import extract_skills

TODAY = date(2026, 12, 16)

RESUME = """Priya Sharma
Pune, Maharashtra | priya@example.com

Summary
Backend developer building Java microservices.

Work Experience
Senior Software Engineer | Acme Tech, Bengaluru
Jan 2021 - Present
- Built Spring Boot microservices with Kafka and PostgreSQL on AWS (EKS).

Software Engineer, Beta Systems
07/2018 – 12/2020
- REST APIs in Java, CI/CD with Jenkins, Docker.

Education
B.Tech Computer Science, XYZ Institute of Technology
2014 - 2018

Skills
Java, Spring Boot, Kafka, PostgreSQL, Docker, Kubernetes, Git, Agile
"""


# --- skill vocabulary ---------------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("Java and JavaScript", ["Java", "JavaScript"]),
    ("C++, C# and .NET Core", ["C++", "C#", ".NET"]),
    ("Spring Boot microservices", ["Spring Boot", "Microservices"]),
    ("spring season, go to market, R&D", []),  # ambiguous words alone are not skills
    ("Golang and R programming", ["Go", "R"]),
    ("React.js, Node.js; CI/CD; S/4HANA; scikit-learn.", ["React", "Node.js", "CI/CD", "SAP HANA", "scikit-learn"]),
])
def test_skill_extraction(text, expected):
    assert extract_skills(text) == expected


def test_skills_are_ordered_by_mentions():
    assert extract_skills("Python. Java. Python, python!") == ["Python", "Java"]


# --- reading files ------------------------------------------------------------------


def _pdf(lines):
    """A minimal one-page PDF with real text (no extra library needed)."""
    content = "BT /F1 11 Tf 50 800 Td 14 TL " + " ".join(
        "(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1"))
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def _docx(paragraphs, table=None):
    from docx import Document

    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    if table:
        grid = document.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, value in enumerate(row):
                grid.cell(r, c).text = value
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_reads_pdf():
    profile = parse_resume("cv.pdf", _pdf(RESUME.replace("–", "-").splitlines()), today=TODAY)
    assert {"Java", "Spring Boot", "Kafka"} <= set(profile.skills)
    assert profile.years == 8.5 and profile.years_basis == "dates"


def test_reads_docx_including_tables():
    data = _docx(["Work Experience", "Data Analyst | Gamma Ltd", "Mar 2022 - Present", "Python and SQL dashboards"],
                 table=[["Tools", "Power BI, Tableau"]])
    profile = parse_resume("cv.docx", data, today=TODAY)
    assert {"Python", "SQL", "Power BI", "Tableau"} <= set(profile.skills)
    assert profile.titles == ["Data Analyst"]


@pytest.mark.parametrize("name, data, message", [
    ("cv.png", b"x" * 100, "PDF, Word"),
    ("cv.txt", b"  \n ", "no readable text"),
    ("cv.pdf", b"not a pdf at all " * 10, "could not be read"),
    ("cv.docx", b"not a zip " * 10, "Word file could not be read"),
    ("cv.txt", b"a" * (MAX_RESUME_BYTES + 1), "larger than 5 MB"),
])
def test_unreadable_files_are_reported(name, data, message):
    with pytest.raises(ResumeError, match=message):
        extract_text(name, data)


def test_image_only_pdf_is_reported_not_guessed():
    with pytest.raises(ResumeError, match="scanned"):
        extract_text("cv.pdf", _pdf([]))


# --- experience and titles ----------------------------------------------------------


def test_stated_total_wins_over_dates():
    text = RESUME.replace("Summary\n", "Summary\nOver 6+ years of professional experience.\n")
    assert estimate_years(text, TODAY) == (6.0, "stated")


def test_dates_skip_education_and_merge_overlaps():
    text = "Experience\nEngineer, A\nJan 2020 - Dec 2021\nConsultant, B (part-time)\nJun 2021 - Jun 2022\n" \
           "Education\nB.E., Some University\n2016 - 2020\n"
    ranges = date_ranges(text, TODAY)
    assert ((2016, 1), (2020, 12)) not in ranges
    assert months_covered(ranges) == 30  # Jan 2020 - Jun 2022, overlap counted once
    assert estimate_years(text, TODAY) == (2.5, "dates")


def test_no_experience_is_left_unknown():
    assert estimate_years("Final-year student. Skills: Python, SQL.", TODAY) == (None, "")


def test_future_and_nonsense_dates_are_ignored():
    assert date_ranges("Experience\nEngineer\nJan 2030 - Present\n13/2020 - 01/2021", TODAY) == []


def test_titles_come_from_the_experience_section():
    assert job_titles(RESUME) == ["Senior Software Engineer", "Software Engineer"]


# --- scoring ------------------------------------------------------------------------


def row(job_id=1, title="Java Developer", description="", company_key="capgemini", lo=None, hi=None,
        level="Experience Not Specified", **kw):
    return JobRow(id=job_id, company_key=company_key, company=company_key.title(), title=title, source_job_id=str(job_id),
                  location="Pune", city="Pune", state=None, country="India", is_remote=False, experience_level=level,
                  min_experience_years=lo, max_experience_years=hi, job_category=None, description_text=description, **kw)


ME = Candidate(skills=["Java", "Spring Boot", "Kafka", "Docker", "Communication"], years=5, titles=["Software Engineer"])


def test_experience_fit():
    assert experience_score(5, row(lo=4, hi=6)) == 1.0
    assert experience_score(2, row(lo=5, hi=8)) == 0.0
    assert experience_score(4, row(lo=5, hi=8)) == pytest.approx(2 / 3)
    assert experience_score(15, row(lo=3, hi=5)) == 0.2  # over-qualified: lower, not zero
    assert experience_score(5, row()) == 0.5  # job publishes no requirement
    assert experience_score(0, row(level="Fresher / Entry Level")) == 1.0
    assert experience_score(None, row(lo=4, hi=6)) is None


def test_one_shared_skill_is_not_a_perfect_match():
    score, matched, _ = skill_score({"Java"}, ["Java"])
    assert matched == ["Java"] and score == pytest.approx(1 / 3)


def test_generic_skills_count_less():
    specific, _, _ = skill_score({"Kafka"}, ["Kafka", "Python", "SQL"])
    generic, _, _ = skill_score({"Communication"}, ["Communication", "Python", "SQL"])
    assert generic < specific


def test_company_platform_counts_only_when_in_title():
    boiler = "At Amazon Web Services (AWS) we build... Civil engineering, AutoCAD."
    assert "AWS" not in job_skills(row(company_key="amazon", title="Civil Engineer", description=boiler))
    assert "AWS" in job_skills(row(company_key="amazon", title="AWS Solutions Architect", description=boiler))
    assert "AWS" in job_skills(row(company_key="capgemini", title="Developer", description=boiler))


def test_title_similarity_ignores_seniority():
    assert title_score("Senior Software Engineer II", ["Software Engineer"]) == 1.0
    assert title_score("Sales Manager", ["Software Engineer"]) == 0.0


def test_ranking_order_and_relevance():
    good = row(1, "Java Kafka Developer", "Java, Spring Boot, Kafka, Docker microservices.", lo=4, hi=6)
    partial = row(2, "Backend Engineer", "Java and Python, AWS, Terraform, Go language, Rust lang.", lo=8, hi=12)
    unrelated = row(3, "Accountant", "Accounting, GST, communication skills.", lo=4, hi=6)
    ranked = rank_jobs(ME, [unrelated, partial, good])
    assert [m.job.id for m in ranked] == [1, 2]  # only "Communication" in common: not shown
    assert ranked[0].score > 70 and ranked[0].missing == ["Microservices"]


def test_without_years_experience_is_not_scored():
    job = row(1, "Java Developer", "Java, Spring Boot, Kafka", lo=10, hi=12)
    with_years, without = score_job(ME, job), score_job(replace(ME, years=None), job)
    assert with_years.experience_score == 0.0 and without.experience_score is None
    assert without.score > with_years.score


def test_min_score_filter():
    job = row(1, "Java Developer", "Java, Python, Go language, Rust lang, Scala, Terraform, Ansible", lo=4, hi=6)
    assert rank_jobs(ME, [job], min_score=95) == []


# --- dashboard page -----------------------------------------------------------------


def test_resume_page_renders_without_upload(app_env):
    at = app_env("resume")
    at.run()
    assert not at.exception
    assert any("Upload your resume" in c.value for c in at.caption)
