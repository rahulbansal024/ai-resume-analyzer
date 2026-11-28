"""Tests for end-to-end resume optimization, re-scoring, and before/after comparison."""

from __future__ import annotations

import io

import docx

from src.analysis.ats_analyzer import evaluate_ats
from src.analysis.comparison import build_optimization_comparison
from src.analysis.job_matcher import analyze_job_match
from src.analysis.resume_improver import (
    check_grammar_and_style,
    generate_bullet_rewrites,
    generate_smart_questions,
    suggest_keyword_placements,
)
from src.generators.report_builder import assemble_optimization_report, report_to_markdown
from src.generators.resume_builder import build_optimized_resume_content, generate_ats_docx
from src.models import UserConfirmations
from src.parsers.jd_parser import parse_job_description
from src.parsers.resume_parser import parse_resume


def _make_flawed_docx_bytes() -> bytes:
    doc = docx.Document()
    doc.sections[0].header.paragraphs[0].text = "Rahul Resume Header"
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Python"
    table.cell(0, 1).text = "SQL"

    for line in [
        "Rahul Bansal",
        "rahul@example.com | +91-9876543210 | linkedin.com/in/rahulbansal",
        "Skills",
        "Python, SQL, Pandas",
        "Projects",
        "• Worked on databse scripts in Python for internal reporting.",
        "Education",
        "B.Tech in Computer Science, 2025",
    ]:
        doc.add_paragraph(line)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


SAMPLE_JD = """Job Title: Python Backend & Data Developer

Responsibilities:
- Build backend data scripts and REST API services using Python and SQL.
- Containerize services with Docker and write automated tests using Pytest.

Required Skills:
- Python, SQL, Docker, Pytest

Preferred Skills:
- Pandas, REST API

Qualifications:
- Bachelor's degree in Computer Science.
- 2+ years of production Kubernetes architecture experience.
"""


def test_before_and_after_comparison_measures_real_improvements_without_fake_inflation() -> None:
    original_resume = parse_resume("flawed.docx", _make_flawed_docx_bytes())
    jd = parse_job_description(SAMPLE_JD)

    orig_ats = evaluate_ats(original_resume)
    orig_match = analyze_job_match(original_resume, jd)

    # Weak bullet and qualification gap detected before optimization.
    assert len(orig_ats.weak_bullets) >= 1
    assert any("kubernetes" in q.lower() for q in orig_match.qualification_gaps)

    grammar = check_grammar_and_style(original_resume)
    rewrites = generate_bullet_rewrites(original_resume, jd=jd)
    placements = suggest_keyword_placements(original_resume, jd, orig_match)
    assert any(p.keyword.lower() == "docker" for p in placements)

    # Approve bullet rewrite with a verified user metric, accept summary, and confirm ONLY Docker (not Pytest).
    confirmations = UserConfirmations(
        confirmed_skills=["Docker"],
        custom_summary="Python and SQL developer with hands-on project work in Pandas and Docker.",
        accepted_summary=True,
        accepted_bullet_ids=[rw.id for rw in rewrites],
        accepted_grammar_originals=[g.original_text for g in grammar],
        metric_inputs={rewrites[0].id: "processing 5,000 rows daily"} if rewrites else {},
    )

    optimized_content = build_optimized_resume_content(
        resume=original_resume,
        jd=jd,
        job_match=orig_match,
        rewrites=rewrites,
        confirmations=confirmations,
        grammar_issues=grammar,
    )
    optimized_docx_bytes = generate_ats_docx(optimized_content)

    comp = build_optimization_comparison(
        original_resume=original_resume,
        original_ats=orig_ats,
        original_match=orig_match,
        optimized_docx_bytes=optimized_docx_bytes,
        jd=jd,
    )

    assert comp.ats_delta > 0
    assert comp.optimized_ats.total_score > comp.original_ats.total_score
    assert comp.match_delta > 0
    assert comp.optimized_match is not None
    assert comp.optimized_match.total_score > comp.original_match.total_score

    # Docker was confirmed -> newly matched; Pytest was NOT confirmed -> still missing.
    assert any(k.lower() == "docker" for k in comp.newly_matched_skills)
    assert any(k.lower() == "pytest" for k in comp.still_missing_skills)
    assert any("tables removed" in c.lower() for c in comp.formatting_changes)
    assert len(comp.improvement_drivers) >= 1
    assert len(comp.still_needs_improvement) >= 1

    # Also test that a clean single-column resume with weak openers/missing summary/typos
    # gets a real ATS score increase when optimized (regression check for 88 -> 88 bug).
    doc_clean_weak = docx.Document()
    for line in [
        "Rohan Mehta",
        "rohan@example.com | 9876543210 | linkedin.com/in/rohanmehta",
        "Skills",
        "Python, SQL, Excel",
        "Projects",
        "• Worked on building databse queries in order to track weekly sales.",
        "• Responsible for creating charts using Excel.",
        "Education",
        "B.Tech Computer Science, 2025",
    ]:
        doc_clean_weak.add_paragraph(line)
    buf2 = io.BytesIO()
    doc_clean_weak.save(buf2)
    orig_res2 = parse_resume("rohan.docx", buf2.getvalue())
    orig_ats2 = evaluate_ats(orig_res2, target_role="Data Analyst", jd=jd)
    orig_match2 = analyze_job_match(orig_res2, jd)
    g2 = check_grammar_and_style(orig_res2)
    for g in g2:
        g.accepted = True
    rw2 = generate_bullet_rewrites(orig_res2, jd=jd)
    conf2 = UserConfirmations(
        custom_summary="Data Analyst candidate with hands-on SQL, Python, and Excel reporting projects.",
        accepted_summary=True,
        accepted_bullet_ids=[rw.id for rw in rw2],
        accepted_grammar_originals=[g.original_text for g in g2],
    )
    opt_c2 = build_optimized_resume_content(
        resume=orig_res2,
        jd=jd,
        job_match=orig_match2,
        rewrites=rw2,
        confirmations=conf2,
        grammar_issues=g2,
    )
    comp2 = build_optimization_comparison(
        original_resume=orig_res2,
        original_ats=orig_ats2,
        original_match=orig_match2,
        optimized_docx_bytes=generate_ats_docx(opt_c2),
        jd=jd,
        target_role="Data Analyst",
    )
    assert comp2.optimized_ats.total_score > comp2.original_ats.total_score
    assert comp2.ats_delta > 0

    report = assemble_optimization_report(
        resume=original_resume,
        jd=jd,
        ats_audit=orig_ats,
        job_match=orig_match,
        grammar_issues=grammar,
        bullet_rewrites=rewrites,
        confirmations=confirmations,
        comparison=comp,
    )
    md = report_to_markdown(report)
    assert "Before vs. After Optimization Comparison" in md
    assert "Newly Matched Keywords" in md


def test_rejecting_summary_preserves_original_and_skips_unconfirmed_skills() -> None:
    doc = docx.Document()
    for line in [
        "Alex Kumar",
        "alex@example.com | 9876543210",
        "Summary",
        "Original factual summary line.",
        "Skills",
        "Python, SQL",
    ]:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)

    resume = parse_resume("alex.docx", buf.getvalue())
    jd = parse_job_description("Required Skills: Python, SQL, Docker, Kubernetes")
    match = analyze_job_match(resume, jd)

    content = build_optimized_resume_content(
        resume=resume,
        jd=jd,
        job_match=match,
        rewrites=[],
        confirmations=UserConfirmations(
            accepted_summary=False,
            custom_summary="Rewritten AI summary that user rejected.",
            confirmed_skills=[],
        ),
    )
    assert content.summary == "Original factual summary line."
    assert "Docker" not in content.skills
    assert "Kubernetes" not in content.skills


def test_smart_questions_collect_factual_details_without_invention() -> None:
    doc = docx.Document()
    for line in [
        "Maya Verma",
        "maya@example.com | 9876543210",
        "Projects",
        "• Built an internal analytics dashboard in Python.",
        "Skills",
        "Python, SQL",
    ]:
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)

    resume = parse_resume("maya.docx", buf.getvalue())
    jd = parse_job_description("Job Title: Data Analyst\nRequired Skills: Python, SQL, Docker\nQualifications:\n- Bachelor's degree in CS")
    ats = evaluate_ats(resume)
    match = analyze_job_match(resume, jd)
    rewrites = generate_bullet_rewrites(resume, jd=jd)

    questions = generate_smart_questions(resume, jd, ats, match, rewrites)
    categories = {q.category for q in questions}
    assert "contact" in categories
    assert "metric" in categories
    assert "skill" in categories

    confirmations = UserConfirmations(
        smart_question_answers={
            "sq_contact_links": "linkedin.com/in/mayaverma",
            "sq_qualification_1": "B.Tech in Computer Science (2025)",
            "sq_certifications": "Google Data Analytics Certificate",
            "sq_achievements": "Winner of Campus Analytics Challenge 2025",
            "sq_skill_1_docker": "No experience with Docker yet",
            "sq_skill_2_power bi": "Built an interactive Power BI sales dashboard tracking 12 KPIs across 30,000 rows",
        }
    )
    content = build_optimized_resume_content(
        resume=resume,
        jd=jd,
        job_match=match,
        rewrites=rewrites,
        confirmations=confirmations,
    )
    assert "LinkedIn" in content.contact_line
    assert content.contact_links.get("LinkedIn") == "https://linkedin.com/in/mayaverma"
    assert "B.Tech in Computer Science (2025)" in content.education_lines
    assert any("Google Data Analytics Certificate" in c for c in content.certifications_lines)
    assert any("Campus Analytics Challenge 2025" in a for a in content.additional_sections.get("ACHIEVEMENTS", []))
    assert any("12 Key Performance Indicators (KPIs) across 30,000 rows" in p for p in content.project_bullets)
    assert "Docker" not in content.skills

