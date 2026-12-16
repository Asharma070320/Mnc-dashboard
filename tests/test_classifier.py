import pytest

from engine.job_classifier import (
    EXP_0_2,
    EXP_2_4,
    EXP_4_6,
    EXP_6_10,
    EXP_10_PLUS,
    FRESHER,
    NOT_SPECIFIED,
    classify_category,
    classify_experience,
)


@pytest.mark.parametrize(
    "description,level,lo,hi",
    [
        ("Requires 3-5 years of experience in Java.", EXP_2_4, 3, 5),
        ("Minimum 4 yrs exp in SAP MM.", EXP_4_6, 4, None),
        ("At least 2 years' experience with React.", EXP_2_4, 2, None),
        ("• 10+ years of experience in PLM implementations", EXP_10_PLUS, 10, None),
        ("Experience: 6 to 8 years", EXP_6_10, 6, 8),
        ("0-2 years of experience in testing", EXP_0_2, 0, 2),
        ("Total experience 1.5 years", EXP_0_2, 1.5, None),
        ("Minimum 0 years-13 Years related banking, compliance, audit experience.", EXP_0_2, 0, 13),
        ("Sr. Product Test Specialist\n6–9 Years\nSkills: Selenium", EXP_6_10, 6, 9),
        ("Experience : 5+ to 13 Years", EXP_4_6, 5, 13),
        ("relevant work experience in Agile projects for at least 3 years.", EXP_2_4, 3, None),
        ("Your Profile\n6+ Years Strong expertise in Data Modeling", EXP_6_10, 6, None),
        # several phrases: the overall (largest) minimum wins
        ("5+ years of experience overall, including 2+ years experience with AWS.", EXP_4_6, 5, None),
    ],
)
def test_years_from_description(description, level, lo, hi):
    result = classify_experience("Engineer", description)
    assert (result.level, result.min_years, result.max_years, result.source) == (level, lo, hi, "description")


@pytest.mark.parametrize(
    "title,level,lo,hi",
    [("NOC Engineer | 6 to 9yrs | Gurgaon", EXP_6_10, 6, 9), ("Java Developer (5+ years)", EXP_4_6, 5, None)],
)
def test_years_from_title(title, level, lo, hi):
    result = classify_experience(title, "Needs 2 years of experience.")
    assert (result.level, result.min_years, result.max_years) == (level, lo, hi)


def test_years_without_experience_context_are_ignored():
    result = classify_experience(
        "Engineer",
        "Our company has 25 years of history. 401k after 2 years. Nearly 60 years of heritage. 20+ years of innovation.",
    )
    assert result.level == NOT_SPECIFIED and result.min_years is None


def test_structured_source_years_win():
    result = classify_experience("Engineer", "needs 10+ years of experience", min_years=8, max_years=10)
    assert (result.level, result.min_years, result.source) == (EXP_6_10, 8, "source")


@pytest.mark.parametrize(
    "title,description",
    [
        ("Graduate Engineer Trainee", ""),
        ("Software Engineering Intern", ""),
        ("Associate - Freshers 2026", ""),
        ("Analyst", "Freshers can apply. No prior experience required."),
        ("Entry-Level Developer", ""),
    ],
)
def test_fresher_needs_explicit_signal(title, description):
    assert classify_experience(title, description).level == FRESHER


def test_unspecified_experience_is_not_treated_as_fresher():
    assert classify_experience("Developer", "Build APIs in Python.").level == NOT_SPECIFIED
    # senior role that mentions interns must not become fresher
    assert classify_experience("Senior Architect", "You will mentor interns and trainees.").level == NOT_SPECIFIED
    assert classify_experience("Engineer", "This role is not suitable for freshers.").level == NOT_SPECIFIED


def test_fresher_hint_from_source():
    assert classify_experience("SDE", "", fresher_hint=True).level == FRESHER


@pytest.mark.parametrize(
    "title,primary,also",
    [
        ("SAP ABAP Consultant", "SAP", []),
        ("Java Full Stack Developer", "Full Stack Developer", ["Java Developer"]),
        ("Senior Python Developer", "Python Developer", ["Software Developer"]),
        ("JavaScript Developer", "Software Developer", []),
        ("Data Engineer - Databricks", "Data Engineer", []),
        ("Power BI Analyst", "Data Analyst", []),
        ("Machine Learning Engineer", "AI / ML Engineer", []),
        ("Cloud DevOps Engineer (AWS)", "DevOps Engineer", ["Cloud Engineer"]),
        ("Service Desk Analyst - L3", "Technical Support", []),
        ("Automation Test Engineer", "QA / Software Testing", []),
        ("Salesforce Developer", "Salesforce", ["Software Developer"]),
        ("Scrum Master", "Project Manager", []),
        ("Network Security Engineer", "Cybersecurity", ["Network Engineer"]),
    ],
)
def test_categories(title, primary, also):
    result = classify_category(title)
    assert result.primary == primary
    for name in also:
        assert name in result.all
    if primary == "Software Developer" and title.startswith("JavaScript"):
        assert "Java Developer" not in result.all


def test_category_falls_back_to_skills_and_can_be_none():
    assert classify_category("Consultant", ["Infor M3 Functional Finance"]).primary is None
    assert classify_category("Consultant", ["Python", "Django"]).primary == "Python Developer"
