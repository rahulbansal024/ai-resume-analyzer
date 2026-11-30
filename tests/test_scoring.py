"""Tests for transparent ATS compatibility and Job Match scoring."""

from __future__ import annotations

from src.analysis.ats_analyzer import build_instant_ats_summary, evaluate_ats
from src.analysis.job_matcher import analyze_job_match
from src.models import ContactInfo, ParsedJobDescription, ParsedResume, ResumeLayoutStats


def _build_resume(
    *,
    bullets: list[str],
    headings: list[str],
    cleaned_text: str,
    table_count: int = 0,
    sections: dict[str, list[str]] | None = None,
) -> ParsedResume:
    return ParsedResume(
        filename="sample.docx",
        file_type="docx",
        raw_text=cleaned_text,
        cleaned_text=cleaned_text,
        lines=[ln.strip() for ln in cleaned_text.splitlines() if ln.strip()],
        bullets=bullets,
        sections=sections or {},
        detected_headings=headings,
        contact=ContactInfo(
            name="Priya Patel",
            emails=["priya@example.com"],
            phones=["9876543210"],
            linkedin_urls=["linkedin.com/in/priyapatel"],
        ),
        layout=ResumeLayoutStats(
            page_count=1,
            word_count=len(cleaned_text.split()),
            bullet_count=len(bullets),
            table_count=table_count,
        ),
    )


def test_ats_score_rewards_clean_structure_and_penalizes_risks() -> None:
    clean_bullets = [
        "Built automated ETL pipelines reducing manual reporting by 40%.",
        "Analyzed 25,000 customer records using Python and Pandas.",
        "Developed SQL dashboards tracking 12 weekly KPIs.",
        "Automated unit tests using pytest across 4 modules.",
        "Optimized database queries cutting runtime from 12s to 3s.",
        "Deployed Streamlit reporting app for 30 internal stakeholders.",
    ]
    summary_text = (
        "Data Analyst with hands-on SQL, Python, Excel, and Power BI experience "
        "building automated KPI dashboards and actionable business insights."
    )
    clean_text = (
        "Priya Patel\npriya@example.com\n"
        f"Summary\n{summary_text}\n"
        "Skills\nPython, SQL, Pandas, Excel, Power BI, Data Visualization, Reporting\n"
        "Experience\n"
        + "\n".join(f"• {b}" for b in clean_bullets)
        + "\nProjects\nBuilt sales forecasting dashboard for retail datasets across 12 regions.\n"
        + "Education\nB.Tech Computer Science, 2025\n"
        + " ".join(f"item{i}" for i in range(60))
    )
    clean_resume = _build_resume(
        bullets=clean_bullets,
        headings=["summary", "skills", "experience", "projects", "education"],
        cleaned_text=clean_text,
        table_count=0,
        sections={
            "summary": [summary_text],
            "skills": ["Python, SQL, Pandas, Excel, Power BI"],
            "experience": clean_bullets,
        },
    )
    risky_resume = _build_resume(
        bullets=["I worked on tasks"],
        headings=["education"],
        cleaned_text=clean_text + "\nReferences available upon request.",
        table_count=2,
    )

    clean_audit = evaluate_ats(clean_resume, target_role="Data Analyst")
    risky_audit = evaluate_ats(risky_resume, target_role="Data Analyst")
    assert clean_audit.total_score >= 85.0
    assert risky_audit.total_score < clean_audit.total_score
    assert "ATS scores are transparent estimates" in clean_audit.ats_disclaimer
    assert any("table" in r.lower() for r in risky_audit.formatting_risks)
    assert any("references" in u.lower() for u in risky_audit.unnecessary_content)


def test_job_match_handles_exact_partial_missing_and_weight_redistribution() -> None:
    resume_text = (
        "Priya Patel\n"
        "Skills: Python, Postgres, Tableau, Git\n"
        "Experience:\n"
        "- Built data cleaning pipelines in Python and Postgres.\n"
        "- Created executive dashboards in Tableau."
    )
    resume = _build_resume(
        bullets=[
            "Built data cleaning pipelines in Python and Postgres.",
            "Created executive dashboards in Tableau.",
        ],
        headings=["skills", "experience"],
        cleaned_text=resume_text,
    )
    jd = ParsedJobDescription(
        raw_text="Required: Python, PostgreSQL, Docker. Preferred: Power BI.",
        job_title="Data Analyst",
        required_skills=["Python", "PostgreSQL", "Docker"],
        preferred_skills=["Power BI"],
        responsibilities=["Build data cleaning pipelines in Python"],
        qualifications=["Bachelor's degree"],
        keywords=["Python", "PostgreSQL", "Docker", "Power BI"],
    )

    match = analyze_job_match(resume, jd)
    matched_names = {s.skill.lower() for s in match.matched_skills}
    partial_names = {s.skill.lower() for s in match.partial_skills}
    missing_names = {s.skill.lower() for s in match.missing_skills}

    assert "python" in matched_names
    assert "postgresql" in matched_names  # alias match via Postgres
    assert "power bi" in partial_names    # partial match via Tableau
    assert "docker" in missing_names
    assert 0.0 < match.total_score < 100.0
    assert match.required_max == 45.0
    assert match.preferred_max == 15.0

    # Without preferred skills, weight redistributes cleanly to 55/0/25/20.
    jd_no_pref = ParsedJobDescription(
        raw_text="Required: Python, PostgreSQL.",
        job_title="Python Dev",
        required_skills=["Python", "PostgreSQL"],
        preferred_skills=[],
        keywords=["Python", "PostgreSQL"],
    )
    match_no_pref = analyze_job_match(resume, jd_no_pref)
    assert match_no_pref.required_max == 55.0
    assert match_no_pref.preferred_max == 0.0


def test_instant_ats_summary_breakdown_badges_and_top_3_fixes() -> None:
    clean_bullets = [
        "Built automated ETL pipelines reducing manual reporting by 40%.",
        "Analyzed 25,000 customer records using Python and Pandas.",
        "Developed SQL dashboards tracking 12 weekly KPIs.",
        "Automated unit tests using pytest across 4 modules.",
        "Optimized database queries cutting runtime from 12s to 3s.",
        "Deployed Streamlit reporting app for 30 internal stakeholders.",
    ]
    summary_text = (
        "Data Analyst with hands-on SQL, Python, Excel, and Power BI experience "
        "building automated KPI dashboards and actionable business insights."
    )
    clean_text = (
        "Priya Patel\npriya@example.com\n"
        f"Summary\n{summary_text}\n"
        "Skills\nPython, SQL, Pandas, Excel, Power BI, Data Visualization, Reporting, Data Cleaning, Data Analysis, Dashboard Development, Business Insights\n"
        "Experience\n"
        + "\n".join(f"• {b}" for b in clean_bullets)
        + "\nProjects\nBuilt sales forecasting dashboard for retail datasets across 12 regions.\n"
        + "Education\nB.Tech Computer Science, 2025\n"
        + " ".join(f"item{i}" for i in range(60))
    )
    strong_resume = _build_resume(
        bullets=clean_bullets,
        headings=["summary", "skills", "experience", "projects", "education"],
        cleaned_text=clean_text,
        sections={
            "summary": [summary_text],
            "skills": ["Python, SQL, Pandas, Excel, Power BI, Data Cleaning, Data Visualization, Data Analysis, Dashboard Development, Business Insights, Reporting"],
            "experience": clean_bullets,
        },
    )
    strong_audit = evaluate_ats(strong_resume, target_role="Data Analyst")
    strong_summary = build_instant_ats_summary(strong_audit)
    assert strong_summary.overall_score >= 90.0
    assert strong_summary.status_label == "90+ ATS Ready"
    assert [label for label, _, _ in strong_summary.breakdown] == [
        "Formatting & Parsing",
        "Keyword Match",
        "Quantification & Impact",
        "Section Completeness",
    ]
    assert len(strong_summary.quick_fixes) <= 3

    weak_resume = _build_resume(
        bullets=["I worked on tasks"],
        headings=["education"],
        cleaned_text="Priya Patel\nEducation\nB.Tech",
        table_count=2,
    )
    weak_audit = evaluate_ats(weak_resume, target_role="Data Analyst")
    weak_summary = build_instant_ats_summary(weak_audit)
    assert weak_summary.overall_score < 70.0
    assert weak_summary.status_label == "Needs Work"
    assert len(weak_summary.quick_fixes) == 3
