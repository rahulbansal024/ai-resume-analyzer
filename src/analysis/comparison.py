"""Before-and-after evaluation engine using identical scoring on the actual generated DOCX."""

from __future__ import annotations

from src.analysis.ats_analyzer import evaluate_ats
from src.analysis.job_matcher import analyze_job_match
from src.models import (
    ATSAudit,
    JobMatchResult,
    OptimizationComparison,
    ParsedJobDescription,
    ParsedResume,
)
from src.parsers.resume_parser import parse_resume
from src.utils.text_utils import has_measurable_metric, normalize_skill, starts_with_strong_verb


def evaluate_optimized_resume(
    optimized_docx_bytes: bytes,
    jd: ParsedJobDescription | None,
    target_role: str = "",
) -> tuple[ParsedResume, ATSAudit, JobMatchResult | None]:
    """Parse the real generated DOCX and run the exact same ATS & Job Match engines."""
    optimized_resume = parse_resume("Optimized_Resume.docx", optimized_docx_bytes)
    optimized_ats = evaluate_ats(optimized_resume, target_role=target_role, jd=jd)
    optimized_match = analyze_job_match(optimized_resume, jd) if jd is not None else None
    return optimized_resume, optimized_ats, optimized_match


def build_optimization_comparison(
    original_resume: ParsedResume,
    original_ats: ATSAudit,
    original_match: JobMatchResult | None,
    optimized_docx_bytes: bytes,
    jd: ParsedJobDescription | None,
    target_role: str = "",
) -> OptimizationComparison:
    """Compare original vs. generated DOCX resume using identical scoring logic."""
    opt_resume, opt_ats, opt_match = evaluate_optimized_resume(
        optimized_docx_bytes,
        jd=jd,
        target_role=target_role,
    )

    ats_delta = round(opt_ats.total_score - original_ats.total_score, 1)
    match_delta = (
        round(opt_match.total_score - original_match.total_score, 1)
        if (opt_match is not None and original_match is not None)
        else 0.0
    )

    improvement_drivers: list[str] = []
    still_needs_improvement: list[str] = []

    # 1. Criterion-level ATS score changes
    orig_criteria = {c.name: c for c in original_ats.criteria}
    for opt_c in opt_ats.criteria:
        orig_c = orig_criteria.get(opt_c.name)
        if orig_c:
            diff = round(opt_c.score - orig_c.score, 1)
            if diff > 0:
                improvement_drivers.append(
                    f"+{diff} ATS pts in {opt_c.name} ({orig_c.score} -> {opt_c.score}): {opt_c.details}"
                )
            elif diff < 0:
                improvement_drivers.append(
                    f"{diff} ATS pts in {opt_c.name} ({orig_c.score} -> {opt_c.score}): {opt_c.details}"
                )

        if opt_c.score < opt_c.max_score:
            gap = round(opt_c.max_score - opt_c.score, 1)
            rec_hint = f" — {opt_c.recommendations[0]}" if opt_c.recommendations else ""
            still_needs_improvement.append(
                f"{opt_c.name} ({opt_c.score}/{opt_c.max_score}, -{gap} pts){rec_hint}"
            )

    # 2. Job Match component changes
    newly_matched_keywords: list[str] = []
    still_missing_keywords: list[str] = []
    newly_matched_skills: list[str] = []
    still_missing_skills: list[str] = []

    if original_match is not None and opt_match is not None:
        orig_kw_set = {k.lower() for k in original_match.matched_keywords}
        newly_matched_keywords = [
            k for k in opt_match.matched_keywords if k.lower() not in orig_kw_set
        ]
        still_missing_keywords = list(opt_match.missing_keywords)

        orig_skill_set = {normalize_skill(s.skill) for s in original_match.matched_skills}
        newly_matched_skills = [
            s.skill for s in opt_match.matched_skills
            if normalize_skill(s.skill) not in orig_skill_set
        ]
        still_missing_skills = [s.skill for s in opt_match.missing_skills]

        components = [
            ("Required Skills", original_match.required_score, opt_match.required_score),
            ("Preferred Skills", original_match.preferred_score, opt_match.preferred_score),
            ("Domain Keywords", original_match.keyword_score, opt_match.keyword_score),
            (
                "Responsibilities & Qualifications Fit",
                original_match.responsibility_score,
                opt_match.responsibility_score,
            ),
        ]
        for label, before_val, after_val in components:
            diff = round(after_val - before_val, 1)
            if diff > 0:
                improvement_drivers.append(
                    f"+{diff} Job Match pts in {label} ({before_val} -> {after_val})."
                )
            elif diff < 0:
                improvement_drivers.append(
                    f"{diff} Job Match pts in {label} ({before_val} -> {after_val})."
                )

    if newly_matched_skills:
        improvement_drivers.append(
            "Confirmed/highlighted skills now matched: " + ", ".join(newly_matched_skills) + "."
        )
    if still_missing_skills:
        still_needs_improvement.append(
            "Unconfirmed missing skills (not added without verification): "
            + ", ".join(still_missing_skills[:8])
        )

    # 3. Formatting & content changes
    formatting_changes: list[str] = []
    ol = original_resume.layout
    nl = opt_resume.layout

    if ol.table_count > nl.table_count:
        formatting_changes.append(
            f"Tables removed: {ol.table_count} -> {nl.table_count} (single-column ATS layout)."
        )
    if ol.image_count > nl.image_count:
        formatting_changes.append(
            f"Images/icons removed: {ol.image_count} -> {nl.image_count}."
        )
    if ol.has_headers_or_footers and not nl.has_headers_or_footers:
        formatting_changes.append(
            "Header/footer text moved into main document body for reliable ATS parsing."
        )
    if ol.multi_column_suspected and not nl.multi_column_suspected:
        formatting_changes.append("Multi-column risk eliminated -> clean single-column flow.")

    if original_ats.missing_standard_headings and len(opt_ats.missing_standard_headings) < len(original_ats.missing_standard_headings):
        fixed_headings = set(original_ats.missing_standard_headings) - set(opt_ats.missing_standard_headings)
        if fixed_headings:
            formatting_changes.append(
                "Standard ATS section heading(s) added: " + ", ".join(h.title() for h in sorted(fixed_headings)) + "."
            )

    orig_strong = sum(1 for b in original_resume.bullets if starts_with_strong_verb(b))
    opt_strong = sum(1 for b in opt_resume.bullets if starts_with_strong_verb(b))
    if opt_strong != orig_strong or nl.bullet_count != ol.bullet_count:
        formatting_changes.append(
            f"Action-verb bullets: {orig_strong}/{ol.bullet_count} -> {opt_strong}/{nl.bullet_count}."
        )

    orig_metrics = sum(1 for b in original_resume.bullets if has_measurable_metric(b))
    opt_metrics = sum(1 for b in opt_resume.bullets if has_measurable_metric(b))
    if opt_metrics != orig_metrics:
        formatting_changes.append(
            f"Quantified achievement bullets: {orig_metrics}/{ol.bullet_count} -> {opt_metrics}/{nl.bullet_count}."
        )

    if original_ats.unnecessary_content and len(opt_ats.unnecessary_content) < len(original_ats.unnecessary_content):
        formatting_changes.append(
            f"Language/hygiene issues reduced: {len(original_ats.unnecessary_content)} -> {len(opt_ats.unnecessary_content)}."
        )

    if not formatting_changes:
        formatting_changes.append(
            "Preserved clean single-column ATS formatting with standard Word headings."
        )

    return OptimizationComparison(
        original_ats=original_ats,
        optimized_ats=opt_ats,
        original_match=original_match,
        optimized_match=opt_match,
        original_resume=original_resume,
        optimized_resume=opt_resume,
        ats_delta=ats_delta,
        match_delta=match_delta,
        newly_matched_keywords=newly_matched_keywords,
        still_missing_keywords=still_missing_keywords,
        newly_matched_skills=newly_matched_skills,
        still_missing_skills=still_missing_skills,
        improvement_drivers=improvement_drivers,
        still_needs_improvement=still_needs_improvement,
        formatting_changes=formatting_changes,
        analysis_mode=opt_ats.analysis_mode,
    )
