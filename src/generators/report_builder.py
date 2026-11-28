"""Assembles and exports full optimization reports in DOCX, Markdown, JSON, and CSV."""

from __future__ import annotations

import io
import json
from dataclasses import asdict
from datetime import datetime

import docx
import pandas as pd
from docx.shared import Pt

from src.models import (
    ATSAudit,
    BulletRewrite,
    GrammarIssue,
    JobMatchResult,
    OptimizationComparison,
    OptimizationReport,
    ParsedJobDescription,
    ParsedResume,
    UserConfirmations,
)


def assemble_optimization_report(
    resume: ParsedResume,
    jd: ParsedJobDescription,
    ats_audit: ATSAudit,
    job_match: JobMatchResult,
    grammar_issues: list[GrammarIssue],
    bullet_rewrites: list[BulletRewrite],
    confirmations: UserConfirmations,
    comparison: OptimizationComparison | None = None,
) -> OptimizationReport:
    """Combine all analysis artifacts into a single OptimizationReport."""
    recommendations = list(dict.fromkeys(ats_audit.recommendations))
    if job_match.missing_keywords:
        recommendations.append(
            "Only if you truthfully possess them, highlight or learn these target keywords: "
            + ", ".join(job_match.missing_keywords[:10])
            + "."
        )

    accepted_count = sum(
        1
        for rw in bullet_rewrites
        if rw.accepted or rw.id in confirmations.accepted_bullet_ids
    )
    optimization_notes = [
        f"Target Role: {jd.job_title or 'Not explicitly titled'}",
        f"JD Extraction Mode: {jd.extraction_method}",
        f"Bullet Rewrites Accepted: {accepted_count} of {len(bullet_rewrites)}",
        f"Confirmed Additional Skills Added: {len(confirmations.confirmed_skills)}",
        "Honesty Policy: No unconfirmed skills, fabricated projects, or invented metrics were added.",
    ]

    if comparison is not None:
        optimization_notes.append(
            f"ATS Score Before -> After: {comparison.original_ats.total_score} -> "
            f"{comparison.optimized_ats.total_score} ({comparison.ats_delta:+.1f} pts)"
        )
        if comparison.original_match and comparison.optimized_match:
            optimization_notes.append(
                f"Job Match Score Before -> After: {comparison.original_match.total_score} -> "
                f"{comparison.optimized_match.total_score} ({comparison.match_delta:+.1f} pts)"
            )

    return OptimizationReport(
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        job_title=jd.job_title or "Target Position",
        resume_filename=resume.filename,
        match_score=job_match.total_score,
        ats_score=ats_audit.total_score,
        ats_audit=ats_audit,
        job_match=job_match,
        grammar_issues=grammar_issues,
        bullet_rewrites=bullet_rewrites,
        weaknesses=ats_audit.weaknesses,
        recommendations=recommendations,
        confirmed_skills_added=list(confirmations.confirmed_skills),
        optimization_notes=optimization_notes,
        comparison=comparison,
    )


def skills_dataframe(report: OptimizationReport) -> pd.DataFrame:
    """Create a structured Pandas DataFrame of all matched, partial, and missing skills."""
    rows = []
    for item in (
        report.job_match.matched_skills
        + report.job_match.partial_skills
        + report.job_match.missing_skills
    ):
        rows.append(
            {
                "Skill": item.skill,
                "Requirement Type": item.category.title(),
                "Status": item.status.title(),
                "Evidence": item.evidence,
            }
        )
    if not rows:
        return pd.DataFrame(columns=["Skill", "Requirement Type", "Status", "Evidence"])
    return pd.DataFrame(rows)


def report_to_csv_bytes(report: OptimizationReport) -> bytes:
    """Export the skills match breakdown as UTF-8 CSV bytes."""
    df = skills_dataframe(report)
    return df.to_csv(index=False).encode("utf-8")


def report_to_json(report: OptimizationReport) -> str:
    """Export the full report as formatted JSON."""
    return json.dumps(asdict(report), indent=2)


def report_to_markdown(report: OptimizationReport) -> str:
    """Export the full optimization report as clean Markdown."""
    lines = [
        f"# AI Resume Analysis & Optimization Report",
        f"- **Generated:** {report.generated_at}",
        f"- **Resume File:** {report.resume_filename}",
        f"- **Target Job:** {report.job_title}",
        f"- **Overall Job Match Score:** {report.match_score} / 100",
        f"- **ATS Compatibility Estimate:** {report.ats_score} / 100",
        "",
        "## 1. Score Calculation & Breakdown",
        "### Job Match Explanation",
    ]
    for exp in report.job_match.score_explanation:
        lines.append(f"- {exp}")

    lines.append("")
    lines.append("### ATS Compatibility Breakdown")
    for c in report.ats_audit.criteria:
        lines.append(f"- **{c.name}:** {c.score} / {c.max_score} ({c.status}) — {c.details}")

    lines.append("")
    lines.append("## 2. Skills Match & Missing Keywords")
    lines.append(
        "- **Matched Skills:** "
        + (", ".join(s.skill for s in report.job_match.matched_skills) or "None")
    )
    lines.append(
        "- **Partially Matched Skills:** "
        + (", ".join(s.skill for s in report.job_match.partial_skills) or "None")
    )
    lines.append(
        "- **Missing Skills:** "
        + (", ".join(s.skill for s in report.job_match.missing_skills) or "None")
    )
    lines.append(
        "- **Missing Keywords:** "
        + (", ".join(report.job_match.missing_keywords) or "None")
    )

    lines.append("")
    lines.append("## 3. Resume Weaknesses & Recommendations")
    if report.weaknesses:
        for w in report.weaknesses:
            lines.append(f"- [Weakness] {w}")
    else:
        lines.append("- No major structural weaknesses detected.")

    for rec in report.recommendations:
        lines.append(f"- [Recommendation] {rec}")

    lines.append("")
    lines.append("## 4. Grammar & Phrasing Issues")
    if report.grammar_issues:
        for issue in report.grammar_issues:
            lines.append(
                f"- **{issue.issue_type}**: `{issue.original_text}` -> `{issue.suggested_fix}` ({issue.explanation})"
            )
    else:
        lines.append("- No grammar or spelling issues detected.")

    lines.append("")
    lines.append("## 5. Before & After Bullet Point Comparison")
    if report.bullet_rewrites:
        for rw in report.bullet_rewrites:
            lines.append(f"### [{rw.section}] Bullet {rw.id}")
            lines.append(f"- **Before:** {rw.original}")
            lines.append(f"- **After:** {rw.improved}")
            lines.append(f"- **Why:** {rw.rationale}")
            if rw.fact_warning:
                lines.append(f"- **Fact Guard:** {rw.fact_warning}")
    else:
        lines.append("- No bullet rewrites generated.")

    lines.append("")
    lines.append("## 6. Job-Specific Optimization Notes")
    for note in report.optimization_notes:
        lines.append(f"- {note}")

    if report.comparison is not None:
        comp = report.comparison
        lines.append("")
        lines.append("## 7. Before vs. After Optimization Comparison")
        lines.append(
            f"- **ATS Compatibility Score:** {comp.original_ats.total_score} -> "
            f"{comp.optimized_ats.total_score} ({comp.ats_delta:+.1f} pts)"
        )
        if comp.original_match and comp.optimized_match:
            lines.append(
                f"- **Job Match Score:** {comp.original_match.total_score} -> "
                f"{comp.optimized_match.total_score} ({comp.match_delta:+.1f} pts)"
            )
        lines.append(
            "- **Newly Matched Keywords:** "
            + (", ".join(comp.newly_matched_keywords) or "None")
        )
        lines.append("### What Drove the Score Change")
        for driver in comp.improvement_drivers or ["No score deltas yet."]:
            lines.append(f"- {driver}")
        lines.append("### Criteria That Still Need Improvement")
        for item in comp.still_needs_improvement or ["All tracked ATS criteria are strong."]:
            lines.append(f"- {item}")
        lines.append("### Formatting & Content Improvements")
        for fmt in comp.formatting_changes:
            lines.append(f"- {fmt}")

    return "\n".join(lines)


def missing_keywords_report_markdown(report: OptimizationReport) -> str:
    """Export a focused Missing Keywords & Skill Gap report in Markdown."""
    lines = [
        "# Missing Keywords & Skill Gap Report",
        f"- **Target Role:** {report.job_title}",
        f"- **Matched Skills:** {', '.join(s.skill for s in report.job_match.matched_skills) or 'None'}",
        f"- **Partial Skills:** {', '.join(s.skill for s in report.job_match.partial_skills) or 'None'}",
        f"- **Missing Skills:** {', '.join(s.skill for s in report.job_match.missing_skills) or 'None'}",
        f"- **Missing Keywords:** {', '.join(report.job_match.missing_keywords) or 'None'}",
    ]
    if report.comparison is not None:
        lines.append(
            "- **Newly Matched Keywords After Optimization:** "
            + (", ".join(report.comparison.newly_matched_keywords) or "None")
        )
        lines.append(
            "- **Still Missing Keywords After Optimization:** "
            + (", ".join(report.comparison.still_missing_keywords) or "None")
        )
    return "\n".join(lines)


def improvement_summary_markdown(report: OptimizationReport) -> str:
    """Export a focused Before/After Improvement Summary in Markdown."""
    lines = [
        "# Resume Improvement Summary",
        f"- **Resume:** {report.resume_filename}",
        f"- **Target Role:** {report.job_title}",
        "",
        "## Optimization Notes",
    ]
    lines.extend(f"- {note}" for note in report.optimization_notes)
    lines.append("")
    lines.append("## Before & After Bullet Rewrites")
    for rw in report.bullet_rewrites:
        lines.append(f"- **[{rw.section}] Before:** {rw.original}")
        lines.append(f"  **After:** {rw.improved}")
    if report.comparison is not None:
        lines.append("")
        lines.append("## Score Comparison Summary")
        lines.append(
            f"- **ATS Score:** {report.comparison.original_ats.total_score} -> "
            f"{report.comparison.optimized_ats.total_score} ({report.comparison.ats_delta:+.1f} pts)"
        )
        for drv in report.comparison.improvement_drivers:
            lines.append(f"- {drv}")
    return "\n".join(lines)


def report_to_docx_bytes(report: OptimizationReport) -> bytes:
    """Export the full optimization report as a readable Word (.docx) document."""
    doc = docx.Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)

    doc.add_heading("AI Resume Analysis & Job Optimization Report", level=0)
    meta = doc.add_paragraph()
    meta.add_run(
        f"Generated: {report.generated_at}\n"
        f"Resume: {report.resume_filename}\n"
        f"Target Role: {report.job_title}\n"
        f"Job Match Score: {report.match_score} / 100\n"
        f"ATS Compatibility Score: {report.ats_score} / 100"
    )

    doc.add_heading("1. Job Match & ATS Breakdown", level=1)
    for exp in report.job_match.score_explanation:
        doc.add_paragraph(exp, style="List Bullet")
    for c in report.ats_audit.criteria:
        doc.add_paragraph(f"{c.name}: {c.score}/{c.max_score} ({c.status}) — {c.details}", style="List Bullet")

    doc.add_heading("2. Skills & Missing Keywords", level=1)
    doc.add_paragraph(
        "Matched Skills: " + (", ".join(s.skill for s in report.job_match.matched_skills) or "None")
    )
    doc.add_paragraph(
        "Partial Skills: " + (", ".join(s.skill for s in report.job_match.partial_skills) or "None")
    )
    doc.add_paragraph(
        "Missing Skills: " + (", ".join(s.skill for s in report.job_match.missing_skills) or "None")
    )
    doc.add_paragraph(
        "Missing Keywords: " + (", ".join(report.job_match.missing_keywords) or "None")
    )

    doc.add_heading("3. Weaknesses & Recommendations", level=1)
    for w in report.weaknesses or ["No major ATS weaknesses detected."]:
        doc.add_paragraph(f"Weakness: {w}", style="List Bullet")
    for rec in report.recommendations:
        doc.add_paragraph(f"Recommendation: {rec}", style="List Bullet")

    doc.add_heading("4. Grammar Issues", level=1)
    if report.grammar_issues:
        for issue in report.grammar_issues:
            doc.add_paragraph(
                f"[{issue.issue_type}] {issue.original_text} -> {issue.suggested_fix} ({issue.explanation})",
                style="List Bullet",
            )
    else:
        doc.add_paragraph("No grammar or spelling issues detected.")

    doc.add_heading("5. Before & After Bullet Comparison", level=1)
    for rw in report.bullet_rewrites:
        doc.add_paragraph(f"[{rw.section}] Before: {rw.original}")
        doc.add_paragraph(f"[{rw.section}] After: {rw.improved}")
        doc.add_paragraph(f"Note: {rw.rationale}")

    doc.add_heading("6. Optimization Notes", level=1)
    for note in report.optimization_notes:
        doc.add_paragraph(note, style="List Bullet")

    if report.comparison is not None:
        comp = report.comparison
        doc.add_heading("7. Before vs. After Optimization Comparison", level=1)
        doc.add_paragraph(
            f"ATS Compatibility Score: {comp.original_ats.total_score} -> "
            f"{comp.optimized_ats.total_score} ({comp.ats_delta:+.1f} pts)"
        )
        if comp.original_match and comp.optimized_match:
            doc.add_paragraph(
                f"Job Match Score: {comp.original_match.total_score} -> "
                f"{comp.optimized_match.total_score} ({comp.match_delta:+.1f} pts)"
            )
        doc.add_paragraph(
            "Newly Matched Keywords: " + (", ".join(comp.newly_matched_keywords) or "None")
        )
        for driver in comp.improvement_drivers:
            doc.add_paragraph(driver, style="List Bullet")
        for fmt in comp.formatting_changes:
            doc.add_paragraph(fmt, style="List Bullet")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
