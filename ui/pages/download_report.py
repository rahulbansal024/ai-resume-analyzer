"""Step 10: Export Center for DOCX, PDF, and all analysis/comparison reports."""

from __future__ import annotations

import streamlit as st

from src.analysis.ats_analyzer import evaluate_ats
from src.analysis.comparison import build_optimization_comparison
from src.analysis.job_matcher import analyze_job_match
from src.analysis.resume_improver import generate_tailored_summary
from src.analysis.role_profiles import build_default_role_jd
from src.generators.report_builder import (
    assemble_optimization_report,
    improvement_summary_markdown,
    missing_keywords_report_markdown,
    report_to_csv_bytes,
    report_to_docx_bytes,
    report_to_json,
    report_to_markdown,
    skills_dataframe,
)
from src.generators.resume_builder import (
    build_optimized_resume_content,
    extract_verified_skills,
    generate_ats_docx,
    generate_ats_pdf,
)
from ui.state import get_active_model, get_ollama_client, navigate_to
from ui.theme import render_circular_gauge_html


def render_download_report() -> None:
    """Export optimized DOCX/PDF resumes plus ATS, comparison, keyword, and improvement reports."""
    st.header("10. Export Center")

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

    confirmations = st.session_state.confirmations
    if st.session_state.optimized_content is None:
        active_model = get_active_model()
        client = get_ollama_client() if active_model else None
        verified_skills = extract_verified_skills(resume, st.session_state.job_match, effective_jd, confirmations)
        summary_text = st.session_state.generated_summary or generate_tailored_summary(
            resume=resume,
            jd=effective_jd,
            verified_skills=verified_skills,
            ollama_client=client,
            model=active_model,
        )
        st.session_state.optimized_content = build_optimized_resume_content(
            resume=resume,
            jd=effective_jd,
            job_match=st.session_state.job_match,
            rewrites=st.session_state.bullet_rewrites or [],
            confirmations=confirmations,
            summary_text=summary_text,
            grammar_issues=st.session_state.grammar_issues or [],
        )

    draft = st.session_state.optimized_content
    try:
        docx_bytes = generate_ats_docx(draft)
        st.session_state.optimized_docx_bytes = docx_bytes
    except Exception as exc:
        st.error(f"Could not generate DOCX resume: {exc}")
        docx_bytes = b""

    pdf_error = ""
    try:
        pdf_bytes = generate_ats_pdf(draft)
        if not pdf_bytes or not pdf_bytes.lstrip()[:5].startswith(b"%PDF-"):
            raise ValueError("Generated PDF stream is empty or invalid.")
        st.session_state.optimized_pdf_bytes = pdf_bytes
    except Exception as exc:
        pdf_bytes = b""
        pdf_error = str(exc)

    if st.session_state.optimization_comparison is None:
        st.session_state.optimization_comparison = build_optimization_comparison(
            original_resume=resume,
            original_ats=st.session_state.ats_audit,
            original_match=st.session_state.job_match,
            optimized_docx_bytes=docx_bytes,
            jd=effective_jd,
            target_role=target_role,
        )

    comp = st.session_state.optimization_comparison
    report = assemble_optimization_report(
        resume=resume,
        jd=effective_jd,
        ats_audit=st.session_state.ats_audit,
        job_match=st.session_state.job_match,
        grammar_issues=st.session_state.grammar_issues or [],
        bullet_rewrites=st.session_state.bullet_rewrites or [],
        confirmations=confirmations,
        comparison=comp,
    )
    st.session_state.optimization_report = report

    # Top Gauges
    m1, m2, m3, m4 = st.columns(4)
    with m1:
        st.markdown(
            render_circular_gauge_html(comp.optimized_ats.total_score, "Optimized ATS", f"{comp.ats_delta:+.1f} pts vs original", size=106),
            unsafe_allow_html=True,
        )
    with m2:
        opt_m = comp.optimized_match.total_score if comp.optimized_match else report.match_score
        st.markdown(
            render_circular_gauge_html(opt_m, "Optimized Match", f"{comp.match_delta:+.1f} pts vs original", size=106),
            unsafe_allow_html=True,
        )
    with m3:
        st.metric("Grammar Issues", len(report.grammar_issues))
    with m4:
        st.metric("Bullet Rewrites", len(report.bullet_rewrites))

    honest_ack = st.checkbox(
        "I confirm I have reviewed the optimized resume and all details are accurate and truthful.",
        value=confirmations.confirmed_honesty_declaration,
        key="export_honesty_ack_cb",
    )
    confirmations.confirmed_honesty_declaration = honest_ack

    safe_role = (target_role or "Optimized").replace(" ", "_")

    st.subheader("1. Download Tailored Resume")
    if not honest_ack:
        st.warning("Tick the confirmation checkbox above to unlock DOCX and PDF resume downloads.")

    r1, r2 = st.columns(2)
    with r1:
        st.download_button(
            "Download Optimized Resume (.docx)",
            data=docx_bytes,
            file_name=f"ATS_Resume_{safe_role}.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            type="primary",
            disabled=(not honest_ack or not docx_bytes),
            key="export_docx_resume_btn",
            use_container_width=True,
        )
    with r2:
        if pdf_error:
            st.error(f"PDF export unavailable: {pdf_error}")
        st.download_button(
            "Download Optimized Resume (.pdf)",
            data=pdf_bytes,
            file_name=f"ATS_Resume_{safe_role}.pdf",
            mime="application/pdf",
            type="primary",
            disabled=(not honest_ack or not pdf_bytes),
            key="export_pdf_resume_btn",
            use_container_width=True,
        )

    st.subheader("2. Download Analysis & Comparison Reports")
    d1, d2, d3, d4, d5 = st.columns(5)
    with d1:
        st.download_button(
            "Full Report (.docx)",
            data=report_to_docx_bytes(report),
            file_name="ATS_Optimization_Report.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            use_container_width=True,
        )
    with d2:
        st.download_button(
            "Full Report (.md)",
            data=report_to_markdown(report),
            file_name="ATS_Optimization_Report.md",
            mime="text/markdown",
            use_container_width=True,
        )
    with d3:
        st.download_button(
            "Missing Keywords (.md)",
            data=missing_keywords_report_markdown(report),
            file_name="Missing_Keywords_Report.md",
            mime="text/markdown",
            use_container_width=True,
        )
    with d4:
        st.download_button(
            "Improvement Summary (.md)",
            data=improvement_summary_markdown(report),
            file_name="Improvement_Summary.md",
            mime="text/markdown",
            use_container_width=True,
        )
    with d5:
        st.download_button(
            "Skills Matrix (.csv)",
            data=report_to_csv_bytes(report),
            file_name="Skills_Match_Report.csv",
            mime="text/csv",
            use_container_width=True,
        )

    st.download_button(
        "Download Raw JSON Data (.json)",
        data=report_to_json(report),
        file_name="ATS_Optimization_Report.json",
        mime="application/json",
    )

    st.divider()
    tab_full, tab_kw, tab_imp, tab_skills = st.tabs(
        ["Full ATS & Comparison Report", "Missing Keywords Report", "Improvement Summary", "Skills DataFrame"]
    )
    with tab_full:
        st.markdown(report_to_markdown(report))
    with tab_kw:
        st.markdown(missing_keywords_report_markdown(report))
    with tab_imp:
        st.markdown(improvement_summary_markdown(report))
    with tab_skills:
        st.dataframe(skills_dataframe(report), use_container_width=True, hide_index=True)

    if st.button("← Back to 9. Preview & Editing", key="export_back_btn"):
        navigate_to("Resume Preview & Editing")
