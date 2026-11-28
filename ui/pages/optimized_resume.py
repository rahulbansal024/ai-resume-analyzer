"""Step 9: Split Dark Resume Editor & Live White Paper Preview page."""

from __future__ import annotations

import streamlit as st

from src.analysis.ats_analyzer import evaluate_ats
from src.analysis.comparison import build_optimization_comparison
from src.analysis.job_matcher import analyze_job_match
from src.analysis.resume_improver import generate_tailored_summary
from src.analysis.role_profiles import build_default_role_jd
from src.generators.resume_builder import (
    build_optimized_resume_content,
    extract_verified_skills,
    generate_ats_docx,
    generate_ats_pdf,
)
from src.models import OptimizedResumeContent
from src.utils.text_utils import split_skills_outside_parens
from ui.state import get_active_model, get_ollama_client, navigate_to
from ui.theme import render_resume_paper_preview_html


def _lines_from_text(raw: str) -> list[str]:
    return [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]


def render_optimized_resume() -> None:
    """Render split dark section editor + crisp white live paper resume preview."""
    st.header("9. Resume Preview & Final Editing")

    target_role = (st.session_state.get("target_job_role") or "").strip()
    resume = st.session_state.parsed_resume
    user_jd = st.session_state.parsed_jd

    if not target_role or resume is None:
        st.warning("Please complete **2. Target Job Role** and **3. Upload Resume** first.")
        return

    is_jd_mode = user_jd is not None and user_jd.extraction_method != "default_role"
    effective_jd = user_jd if is_jd_mode else build_default_role_jd(target_role)

    if st.session_state.ats_audit is None:
        st.session_state.ats_audit = evaluate_ats(resume, target_role=target_role, jd=effective_jd)
    if st.session_state.job_match is None:
        st.session_state.job_match = analyze_job_match(resume, effective_jd)

    ats = st.session_state.ats_audit
    match = st.session_state.job_match
    rewrites = st.session_state.bullet_rewrites or []
    grammar_issues = st.session_state.grammar_issues or []
    confirmations = st.session_state.confirmations

    if st.button("Reset Draft From Approved Suggestions") or st.session_state.optimized_content is None:
        active_model = get_active_model()
        client = get_ollama_client() if active_model else None
        verified_skills = extract_verified_skills(resume, match, effective_jd, confirmations)
        summary_text = st.session_state.generated_summary or generate_tailored_summary(
            resume=resume,
            jd=effective_jd,
            verified_skills=verified_skills,
            ollama_client=client,
            model=active_model,
        )
        st.session_state.generated_summary = summary_text
        st.session_state.optimized_content = build_optimized_resume_content(
            resume=resume,
            jd=effective_jd,
            job_match=match,
            rewrites=rewrites,
            confirmations=confirmations,
            summary_text=summary_text,
            grammar_issues=grammar_issues,
        )
        st.session_state.optimized_content_sig = None

    draft = st.session_state.optimized_content
    if draft is None:
        return

    ed_col, prev_col = st.columns([1.05, 1])

    with ed_col:
        st.markdown(
            """
            <div class="rf-card" style="padding-bottom:0.65rem;">
                <div class="rf-card-title">Editable Resume Sections</div>
                <div class="rf-card-sub">Edit any line below—the live preview and ATS scores update automatically.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        c1, c2 = st.columns(2)
        with c1:
            header_name = st.text_input("Full Name", value=draft.header_name)
        with c2:
            contact_line = st.text_input("Contact Line", value=draft.contact_line)

        summary_val = st.text_area("Professional Summary", value=draft.summary, height=90)
        skills_display = (
            "\n".join(draft.categorized_skills)
            if getattr(draft, "categorized_skills", None)
            else ", ".join(draft.skills)
        )
        skills_val = st.text_area(
            "Verified Skills (categorized lines or comma-separated)",
            value=skills_display,
            height=95,
        )
        exp_val = st.text_area(
            "Experience (prefix bullets with • )",
            value="\n".join(draft.experience_bullets),
            height=155,
        )
        intern_val = st.text_area(
            "Internships (prefix bullets with • )",
            value="\n".join(draft.internship_bullets),
            height=105,
        )
        proj_val = st.text_area(
            "Projects (prefix bullets with • )",
            value="\n".join(draft.project_bullets),
            height=155,
        )
        c_edu, c_cert = st.columns(2)
        with c_edu:
            edu_val = st.text_area("Education", value="\n".join(draft.education_lines), height=100)
        with c_cert:
            cert_val = st.text_area("Certifications", value="\n".join(draft.certifications_lines), height=100)

    raw_skill_lines = [ln.strip() for ln in (skills_val or "").splitlines() if ln.strip()]
    parsed_categorized: list[str] = []
    parsed_flat_skills: list[str] = []
    for sln in raw_skill_lines:
        if ":" in sln:
            parsed_categorized.append(sln)
            _, rest = sln.split(":", 1)
            parsed_flat_skills.extend(split_skills_outside_parens(rest))
        else:
            parsed_flat_skills.extend(split_skills_outside_parens(sln))

    final_content = OptimizedResumeContent(
        header_name=header_name.strip() or "Candidate Name",
        contact_line=contact_line.strip(),
        summary=summary_val.strip(),
        skills=parsed_flat_skills,
        categorized_skills=parsed_categorized,
        experience_bullets=_lines_from_text(exp_val),
        project_bullets=_lines_from_text(proj_val),
        internship_bullets=_lines_from_text(intern_val),
        education_lines=_lines_from_text(edu_val),
        certifications_lines=_lines_from_text(cert_val),
        additional_sections=draft.additional_sections,
        project_links=draft.project_links,
        contact_links=draft.contact_links,
    )
    st.session_state.optimized_content = final_content

    with prev_col:
        st.markdown(render_resume_paper_preview_html(final_content), unsafe_allow_html=True)

    # Recompute DOCX, PDF, and comparison automatically whenever edited content changes!
    content_sig = (
        final_content.header_name,
        final_content.contact_line,
        final_content.summary,
        tuple(final_content.skills),
        tuple(final_content.experience_bullets),
        tuple(final_content.internship_bullets),
        tuple(final_content.project_bullets),
        tuple(final_content.education_lines),
        tuple(final_content.certifications_lines),
    )
    if st.session_state.optimized_content_sig != content_sig or st.session_state.optimization_comparison is None:
        docx_bytes = generate_ats_docx(final_content)
        pdf_bytes = generate_ats_pdf(final_content)
        st.session_state.optimized_docx_bytes = docx_bytes
        st.session_state.optimized_pdf_bytes = pdf_bytes
        st.session_state.optimization_comparison = build_optimization_comparison(
            original_resume=resume,
            original_ats=ats,
            original_match=match,
            optimized_docx_bytes=docx_bytes,
            jd=effective_jd,
            target_role=target_role,
        )
        st.session_state.optimized_content_sig = content_sig

    comp = st.session_state.optimization_comparison
    if comp is not None:
        st.info(
            f"**Live Re-Scored ATS:** `{comp.original_ats.total_score:.1f}` → "
            f"`{comp.optimized_ats.total_score:.1f}` ({comp.ats_delta:+.1f} pts)  |  "
            f"**Role/Job Match:** `{comp.original_match.total_score:.1f}` → "
            f"`{comp.optimized_match.total_score:.1f}` ({comp.match_delta:+.1f} pts)"
        )
    if getattr(draft, "unshown_skills", None):
        st.caption(
            "Contextual Skills Check — skills listed in SKILLS not yet referenced in Experience/Projects bullets: "
            + ", ".join(draft.unshown_skills[:8])
        )

    b1, b2 = st.columns(2)
    with b1:
        if st.button("View Detailed Before & After Comparison", use_container_width=True):
            navigate_to("Before & After Comparison")
    with b2:
        if st.button("Continue to 10. Export Center →", type="primary", use_container_width=True):
            navigate_to("Export Center")
