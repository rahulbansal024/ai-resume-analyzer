"""Tests for target job role profiles, role alignment, and concise bullet rewrites."""

from __future__ import annotations

from src.analysis.resume_improver import generate_bullet_rewrites
from src.analysis.role_profiles import (
    build_default_role_jd,
    evaluate_role_alignment,
    get_role_profile,
)
from src.models import ContactInfo, ParsedResume, ResumeLayoutStats
from src.parsers.jd_parser import parse_job_description


def test_role_profiles_and_target_role_override() -> None:
    for role in ("Data Analyst", "Business Analyst", "Data Scientist", "AI Engineer", "Java Developer", "Software Developer"):
        profile = get_role_profile(role)
        assert profile.role_name == role
        assert len(profile.core_skills) >= 5
        parsed_jd = parse_job_description(profile.sample_jd, target_role=role)
        assert parsed_jd.job_title == role

    da_profile = get_role_profile("Data Analyst")
    for expected in ("SQL", "Excel", "Power BI", "Python", "Data Cleaning", "Data Visualization", "Data Analysis", "Dashboard Development", "Business Insights", "Reporting"):
        assert expected in da_profile.core_skills

    default_jd = build_default_role_jd("Data Analyst")
    assert default_jd.extraction_method == "default_role"
    assert "SQL" in default_jd.required_skills
    assert "Data Cleaning" in default_jd.required_skills

    custom_profile = get_role_profile("Cloud Security Analyst")
    assert custom_profile.role_name == "Cloud Security Analyst"


def test_role_alignment_reports_core_coverage_without_hallucination() -> None:
    resume = ParsedResume(
        filename="java.docx",
        file_type="docx",
        raw_text="Java Developer\nSkills: Java, Spring Boot, SQL, Git",
        cleaned_text="Java Developer\nSkills: Java, Spring Boot, SQL, Git",
        lines=["Java Developer", "Skills: Java, Spring Boot, SQL, Git"],
        bullets=[],
        sections={"skills": ["Java, Spring Boot, SQL, Git"]},
        detected_headings=["skills"],
        contact=ContactInfo(name="Dev"),
        layout=ResumeLayoutStats(),
    )
    alignment = evaluate_role_alignment(resume, "Java Developer")
    assert alignment["role_title_mentioned"] is True
    assert "Java" in alignment["matched_core_skills"]
    assert "Spring Boot" in alignment["matched_core_skills"]
    assert "Docker" in alignment["missing_core_skills"]
    assert 0.0 < alignment["core_coverage_pct"] < 100.0


def test_rule_based_bullet_rewrite_shortens_filler_and_uses_strong_verb() -> None:
    resume = ParsedResume(
        filename="r.docx",
        file_type="docx",
        raw_text=(
            "Experience\n"
            "- Worked on building SQL reports in order to successfully track various weekly sales."
        ),
        cleaned_text=(
            "Experience\n"
            "- Worked on building SQL reports in order to successfully track various weekly sales."
        ),
        lines=[
            "Experience",
            "- Worked on building SQL reports in order to successfully track various weekly sales.",
        ],
        bullets=["Worked on building SQL reports in order to successfully track various weekly sales."],
        sections={
            "experience": [
                "• Worked on building SQL reports in order to successfully track various weekly sales."
            ]
        },
        detected_headings=["experience"],
        contact=ContactInfo(name="Alex"),
        layout=ResumeLayoutStats(),
    )
    rewrites = generate_bullet_rewrites(resume)
    assert len(rewrites) == 1
    improved = rewrites[0].improved
    assert improved.startswith("Built ")
    assert "in order to" not in improved.lower()
    assert "successfully" not in improved.lower()
    assert "various" not in improved.lower()
