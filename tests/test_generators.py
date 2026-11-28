"""Tests for ATS-friendly DOCX resume and multi-format report generation."""

from __future__ import annotations

import io
import json

import docx

from src.analysis.ats_analyzer import evaluate_ats
from src.analysis.job_matcher import analyze_job_match
from src.generators.report_builder import (
    assemble_optimization_report,
    report_to_csv_bytes,
    report_to_docx_bytes,
    report_to_json,
    report_to_markdown,
)
from src.generators.resume_builder import generate_ats_docx, generate_ats_pdf
from src.parsers.resume_parser import parse_resume
from src.models import (
    ContactInfo,
    OptimizedResumeContent,
    ParsedJobDescription,
    ParsedResume,
    ResumeLayoutStats,
    UserConfirmations,
)


def test_generated_docx_is_single_column_with_zero_tables_images_or_headers() -> None:
    content = OptimizedResumeContent(
        header_name="Rahul Bansal",
        contact_line="rahul@example.com | +91-9876543210 | linkedin.com/in/rahul",
        summary="Python and Data Science candidate skilled in SQL, Pandas, and Streamlit.",
        skills=["Python", "SQL", "Pandas", "Streamlit"],
        experience_bullets=[
            "Data Analyst Intern | TechCorp (2025)",
            "• Automated weekly SQL reports in Python, reducing manual work.",
        ],
        project_bullets=[
            "Resume Optimizer App",
            "• Built a local Streamlit dashboard using PyMuPDF and python-docx.",
        ],
        education_lines=["B.Tech in Computer Science (2022 - 2026)"],
    )

    docx_bytes = generate_ats_docx(content)
    doc = docx.Document(io.BytesIO(docx_bytes))

    assert len(doc.tables) == 0
    assert len(doc.inline_shapes) == 0
    for sec in doc.sections:
        assert not any(p.text.strip() for p in sec.header.paragraphs)
        assert not any(p.text.strip() for p in sec.footer.paragraphs)

    full_text = "\n".join(p.text for p in doc.paragraphs)
    assert "Rahul Bansal" in full_text
    assert "PROFESSIONAL SUMMARY" in full_text
    assert "SKILLS" in full_text
    assert "EXPERIENCE" in full_text
    assert "PROJECTS" in full_text
    assert "EDUCATION" in full_text

    # Also validate ATS PDF generation stays on 1 single page with round-trip text parsing.
    pdf_bytes = generate_ats_pdf(content)
    parsed_pdf = parse_resume("optimized.pdf", pdf_bytes)
    assert parsed_pdf.file_type == "pdf"
    assert parsed_pdf.layout.page_count == 1
    assert parsed_pdf.layout.multi_column_suspected is False
    assert parsed_pdf.layout.image_count == 0
    assert "Rahul Bansal" in parsed_pdf.cleaned_text
    assert "Python" in parsed_pdf.cleaned_text

    # Stress test a dense full resume (~480 words) -> must still fit on 1 PDF page.
    dense_bullets = [
        f"• Built automated analytics workflow #{i} in Python and SQL processing 25,000 weekly records for reporting."
        for i in range(1, 13)
    ]
    dense_content = OptimizedResumeContent(
        header_name="Rahul Bansal",
        contact_line="rahul@example.com | +91-9876543210 | linkedin.com/in/rahul | github.com/rahul",
        summary="Data Analyst skilled in SQL, Excel, Power BI, Python, Data Cleaning, and Reporting with strong project delivery.",
        skills=["SQL", "Excel", "Power BI", "Python", "Data Cleaning", "Data Visualization", "Reporting", "Pandas"],
        experience_bullets=dense_bullets[:5],
        internship_bullets=dense_bullets[5:8],
        project_bullets=dense_bullets[8:],
        education_lines=["B.Tech in Computer Science & Engineering (2022 - 2026)"],
        certifications_lines=["• Google Data Analytics Certificate", "• Microsoft Power BI Data Analyst"],
    )
    dense_pdf = generate_ats_pdf(dense_content)
    parsed_dense_pdf = parse_resume("dense_optimized.pdf", dense_pdf)
    assert parsed_dense_pdf.layout.page_count == 1


def test_report_exports_all_formats_validly() -> None:
    resume = ParsedResume(
        filename="resume.pdf",
        file_type="pdf",
        raw_text="Rahul\nrahul@example.com\nSkills\nPython, SQL",
        cleaned_text="Rahul\nrahul@example.com\nSkills\nPython, SQL",
        lines=["Rahul", "rahul@example.com", "Skills", "Python, SQL"],
        bullets=[],
        sections={"skills": ["Python, SQL"]},
        detected_headings=["skills"],
        contact=ContactInfo(name="Rahul", emails=["rahul@example.com"]),
        layout=ResumeLayoutStats(page_count=1, word_count=60),
    )
    jd = ParsedJobDescription(
        raw_text="Required: Python, SQL, Docker",
        job_title="Python Developer",
        required_skills=["Python", "SQL", "Docker"],
        keywords=["Python", "SQL", "Docker"],
    )
    ats = evaluate_ats(resume)
    match = analyze_job_match(resume, jd)
    report = assemble_optimization_report(
        resume=resume,
        jd=jd,
        ats_audit=ats,
        job_match=match,
        grammar_issues=[],
        bullet_rewrites=[],
        confirmations=UserConfirmations(),
    )

    md = report_to_markdown(report)
    assert "Overall Job Match Score" in md
    assert "ATS Compatibility Estimate" in md

    parsed_json = json.loads(report_to_json(report))
    assert parsed_json["job_title"] == "Python Developer"

    csv_text = report_to_csv_bytes(report).decode("utf-8")
    assert "Skill,Requirement Type,Status,Evidence" in csv_text
    assert "Docker" in csv_text

    docx_report_bytes = report_to_docx_bytes(report)
    report_doc = docx.Document(io.BytesIO(docx_report_bytes))
    assert len(report_doc.paragraphs) > 5


def test_exported_pdf_and_docx_contain_real_clickable_hyperlinks() -> None:
    import pymupdf
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.oxml.ns import qn

    from src.generators.resume_builder import build_optimized_resume_content

    resume = ParsedResume(
        filename="resume.pdf",
        file_type="pdf",
        raw_text="",
        cleaned_text="",
        sections={
            "summary": ["Data Analyst skilled in SQL and Power BI."],
            "skills": ["SQL, Power BI, Python"],
            "projects": [
                "Sales Data Analysis (MySQL) | Link",
                "github.com/alex/sales-analysis-mysql",
                "• Built normalized schema tracking 52,097 orders.",
                "Movie Recommendation System",
                "https://movie-recommendation-system.streamlit.app | Link",
                "• Deployed interactive analytics app for 27K users.",
            ],
        },
        detected_headings=["summary", "skills", "projects"],
        contact=ContactInfo(
            name="Alex Rivera",
            emails=["alex@example.com"],
            phones=["9876543210"],
            linkedin_urls=["linkedin.com/in/alexrivera"],
            github_urls=["github.com/alex", "https://github.com/alex/sales-analysis-mysql"],
            portfolio_urls=["alexrivera.streamlit.app", "https://alexrivera.dev"],
        ),
        layout=ResumeLayoutStats(page_count=1, word_count=75, bullet_count=2),
    )

    content = build_optimized_resume_content(
        resume=resume,
        jd=None,
        job_match=None,
        rewrites=[],
        confirmations=UserConfirmations(),
    )

    # Clean header: short clickable labels, personal profile URLs only, zero project URLs
    assert content.contact_line == "alex@example.com | 9876543210 | LinkedIn | GitHub | Portfolio"
    assert content.contact_links == {
        "alex@example.com": "mailto:alex@example.com",
        "LinkedIn": "https://linkedin.com/in/alexrivera",
        "GitHub": "https://github.com/alex",
        "Portfolio": "https://alexrivera.dev",
    }

    # Project blocks: keyword-rich "Title - Domain | Tools | Link" line, no duplicate URL line
    assert "Sales Data Analysis - Retail & E-Commerce | MySQL | Link" in content.project_bullets
    assert "Movie Recommendation System - Media & Recommendations | Link" in content.project_bullets
    assert not any("github.com/alex/sales-analysis-mysql" in ln for ln in content.project_bullets)
    assert not any("streamlit.app" in ln for ln in content.project_bullets)
    assert content.project_links["Sales Data Analysis - Retail & E-Commerce | MySQL | Link"] == "https://github.com/alex/sales-analysis-mysql"
    assert content.project_links["Movie Recommendation System - Media & Recommendations | Link"] == "https://movie-recommendation-system.streamlit.app"

    # 1. Verify genuine /Subtype /Link & /URI annotations in exported PDF
    pdf_bytes = generate_ats_pdf(content)
    assert b"/Subtype/Link" in pdf_bytes or b"/Subtype /Link" in pdf_bytes
    assert b"/URI" in pdf_bytes

    pdf_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        links = pdf_doc[0].get_links()
        pdf_text = pdf_doc[0].get_text()
    finally:
        pdf_doc.close()

    assert "alex@example.com | 9876543210 | LinkedIn | GitHub | Portfolio" in pdf_text
    assert "Sales Data Analysis - Retail & E-Commerce | MySQL | Link" in pdf_text
    assert "Movie Recommendation System - Media & Recommendations | Link" in pdf_text
    assert "github.com/alex/sales-analysis-mysql" not in pdf_text
    assert "movie-recommendation-system.streamlit.app" not in pdf_text

    uris = {lnk.get("uri") for lnk in links if lnk.get("uri")}
    assert "mailto:alex@example.com" in uris
    assert "https://linkedin.com/in/alexrivera" in uris
    assert "https://github.com/alex" in uris
    assert "https://alexrivera.dev" in uris
    assert "https://github.com/alex/sales-analysis-mysql" in uris
    assert "https://movie-recommendation-system.streamlit.app" in uris

    # 2. Verify genuine OpenXML w:hyperlink relationships in exported DOCX
    docx_bytes = generate_ats_docx(content)
    doc = docx.Document(io.BytesIO(docx_bytes))
    hyperlink_targets: set[str] = set()
    for rel in doc.part.rels.values():
        if rel.reltype == RT.HYPERLINK:
            hyperlink_targets.add(str(rel.target_ref))
    assert "mailto:alex@example.com" in hyperlink_targets
    assert "https://linkedin.com/in/alexrivera" in hyperlink_targets
    assert "https://github.com/alex" in hyperlink_targets
    assert "https://alexrivera.dev" in hyperlink_targets
    assert "https://github.com/alex/sales-analysis-mysql" in hyperlink_targets
    assert "https://movie-recommendation-system.streamlit.app" in hyperlink_targets

    # Ensure at least one <w:hyperlink> XML element exists in paragraphs
    assert any(p._p.findall(qn("w:hyperlink")) for p in doc.paragraphs)

