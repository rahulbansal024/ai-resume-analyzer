"""Step 8: Dedicated Before & After ATS and Job Match Score Comparison page."""

from __future__ import annotations

import pandas as pd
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
from ui.state import get_active_model, get_ollama_client, navigate_to
from ui.theme import render_circular_gauge_html


def render_comparison_view() -> None:
    """Re-parse the generated DOCX and display transparent Before vs. After comparison."""
    st.header("8. Before & After Score Comparison")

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

    if st.session_state.optimized_content is None:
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

    draft = st.session_state.optimized_content
    docx_bytes = generate_ats_docx(draft)
    pdf_bytes = generate_ats_pdf(draft)
    st.session_state.optimized_docx_bytes = docx_bytes
    st.session_state.optimized_pdf_bytes = pdf_bytes

    if st.button("Recalculate Scores From Generated DOCX", type="primary") or st.session_state.optimization_comparison is None:
        st.session_state.optimization_comparison = build_optimization_comparison(
            original_resume=resume,
            original_ats=ats,
            original_match=match,
            optimized_docx_bytes=docx_bytes,
            jd=effective_jd,
            target_role=target_role,
        )

    comp = st.session_state.optimization_comparison
    st.caption(
        f"Mode: **{comp.analysis_mode}** • Generated DOCX was re-parsed independently and scored using the exact same formulas. "
        f"{comp.optimized_ats.ats_disclaimer}"
    )

    # Circular Gauges Row
    g1, g2, g3, g4 = st.columns(4)
    with g1:
        st.markdown(
            render_circular_gauge_html(comp.original_ats.total_score, "Original ATS", "Uploaded Resume", size=116),
            unsafe_allow_html=True,
        )
    with g2:
        st.markdown(
            render_circular_gauge_html(
                comp.optimized_ats.total_score,
                "Optimized ATS",
                f"{comp.ats_delta:+.1f} pts difference",
                size=116,
            ),
            unsafe_allow_html=True,
        )
    with g3:
        orig_m = comp.original_match.total_score if comp.original_match else 0.0
        st.markdown(
            render_circular_gauge_html(orig_m, "Original Match", "Before Optimization", size=116),
            unsafe_allow_html=True,
        )
    with g4:
        opt_m = comp.optimized_match.total_score if comp.optimized_match else 0.0
        st.markdown(
            render_circular_gauge_html(opt_m, "Optimized Match", f"{comp.match_delta:+.1f} pts difference", size=116),
            unsafe_allow_html=True,
        )

    # Charts & Transparent Breakdowns
    c_left, c_right = st.columns([1.15, 1.25])
    with c_left:
        st.markdown("**ATS Criteria Comparison (Before vs. After)**")
        orig_map = {c.name: c for c in comp.original_ats.criteria}
        ats_rows = []
        for oc in comp.optimized_ats.criteria:
            before_c = orig_map.get(oc.name)
            before_val = before_c.score if before_c else 0.0
            ats_rows.append(
                {
                    "Criterion": oc.name,
                    "Max": oc.max_score,
                    "Before": before_val,
                    "After": oc.score,
                    "Diff": round(oc.score - before_val, 1),
                }
            )
        ats_df = pd.DataFrame(ats_rows)
        st.bar_chart(ats_df.set_index("Criterion")[["Before", "After"]])
        st.dataframe(ats_df, use_container_width=True, hide_index=True)

    with c_right:
        if comp.original_match and comp.optimized_match:
            st.markdown("**Role / Job Match Breakdown (Before vs. After)**")
            om = comp.original_match
            nm = comp.optimized_match
            match_rows = [
                {"Component": "Required Skills", "Max": nm.required_max, "Before": om.required_score, "After": nm.required_score, "Diff": round(nm.required_score - om.required_score, 1)},
                {"Component": "Preferred Skills", "Max": nm.preferred_max, "Before": om.preferred_score, "After": nm.preferred_score, "Diff": round(nm.preferred_score - om.preferred_score, 1)},
                {"Component": "Domain Keywords", "Max": nm.keyword_max, "Before": om.keyword_score, "After": nm.keyword_score, "Diff": round(nm.keyword_score - om.keyword_score, 1)},
                {"Component": "Responsibilities & Quals", "Max": nm.responsibility_max, "Before": om.responsibility_score, "After": nm.responsibility_score, "Diff": round(nm.responsibility_score - om.responsibility_score, 1)},
            ]
            match_df = pd.DataFrame(match_rows)
            st.bar_chart(match_df.set_index("Component")[["Before", "After"]])
            st.dataframe(match_df, use_container_width=True, hide_index=True)

    # Criteria That Improved vs Criteria That Still Need Improvement
    d1, d2 = st.columns(2)
    with d1:
        st.markdown("**Criteria That Improved**")
        if comp.improvement_drivers:
            for drv in comp.improvement_drivers:
                st.success(drv)
        else:
            st.info("Approve bullet rewrites, confirm genuine skills, or add summary details in Steps 6–7 to see score gains.")

        st.markdown("**Formatting & Content Improvements**")
        for fmt in comp.formatting_changes:
            st.markdown(f"- {fmt}")

    with d2:
        st.markdown("**Criteria That Still Need Improvement**")
        if comp.still_needs_improvement:
            for gap in comp.still_needs_improvement:
                st.warning(gap)
        else:
            st.success("All tracked ATS criteria are at full score.")

        if comp.original_match and comp.optimized_match:
            st.markdown(
                f"**Keywords Matched:** `{len(comp.original_match.matched_keywords)}` → `{len(comp.optimized_match.matched_keywords)}`"
            )
            if comp.newly_matched_keywords:
                st.markdown(
                    "".join(f'<span class="pill-tag pill-match">+{k}</span>' for k in comp.newly_matched_keywords),
                    unsafe_allow_html=True,
                )
            if comp.still_missing_keywords:
                st.markdown("**Still Missing Keywords (Unconfirmed):**")
                st.markdown(
                    "".join(f'<span class="pill-tag pill-missing">{k}</span>' for k in comp.still_missing_keywords),
                    unsafe_allow_html=True,
                )

    c_nav1, c_nav2 = st.columns(2)
    with c_nav1:
        if st.button("← Back to Edit Optimization", use_container_width=True):
            navigate_to("Resume Optimization")
    with c_nav2:
        if st.button("Continue to 9. Resume Preview & Editing →", type="primary", use_container_width=True):
            navigate_to("Resume Preview & Editing")
