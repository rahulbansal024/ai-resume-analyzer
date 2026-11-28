"""Step 1: Dashboard page replicating the dark SaaS ResumeForge reference."""

from __future__ import annotations

import streamlit as st

from ui.state import get_active_model, navigate_to
from ui.theme import (
    render_circular_gauge_html,
    render_kpi_card_html,
    render_progress_bars_html,
    render_stepper_html,
)


def _go_to(page_name: str) -> None:
    navigate_to(page_name)


def render_home() -> None:
    """Render the dark SaaS dashboard with quick-start Target Job Role prompt."""
    target_role = (st.session_state.get("target_job_role") or "").strip()
    resume = st.session_state.parsed_resume
    jd = st.session_state.parsed_jd
    ats = st.session_state.ats_audit
    match = st.session_state.job_match
    comp = st.session_state.optimization_comparison
    active_model = get_active_model()

    h_left, h_right = st.columns([3, 1.15], vertical_alignment="center")
    with h_left:
        st.markdown(
            """
            <div class="rf-hero">
                <div>
                    <h1>Hi Rahul, ready to beat the ATS? <span class="rf-gradient-text">⚡</span></h1>
                    <p>Tailor your resume with quantified metrics, GitHub project insights, and instant ATS scoring.</p>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with h_right:
        cta_label = "🎯 Select Target Role" if not target_role else "🎯 Change Target Role"
        if st.button(cta_label, type="primary", use_container_width=True):
            _go_to("Target Job Role")

    # Top Row: Circular ATS Gauge + 3 KPI Cards
    display_ats = comp.optimized_ats if comp is not None else ats
    display_match = comp.optimized_match if (comp is not None and comp.optimized_match is not None) else match

    ats_val = display_ats.total_score if display_ats else 0.0
    ats_sub = (
        f"{comp.ats_delta:+.1f} pts vs original ({comp.original_ats.total_score:.1f})"
        if comp is not None
        else ("Original ATS estimate" if ats else "Upload resume to score")
    )

    m_col1, m_col2, m_col3, m_col4 = st.columns([1.15, 1, 1, 1])
    with m_col1:
        st.markdown(
            render_circular_gauge_html(ats_val, "ATS Score", ats_sub, size=116),
            unsafe_allow_html=True,
        )
    with m_col2:
        role_display = (target_role[:18] + "...") if len(target_role) > 18 else (target_role or "Not Set")
        mode_tag = (
            "Job Description Mode"
            if (jd is not None and jd.extraction_method != "default_role")
            else ("Default Role Mode" if target_role else "Which role?")
        )
        st.markdown(
            render_kpi_card_html(role_display, "Target Job Role", mode_tag),
            unsafe_allow_html=True,
        )
    with m_col3:
        match_str = f"{display_match.total_score:.0f}%" if display_match else "—"
        match_sub = (
            f"{comp.match_delta:+.1f} pts improved"
            if (comp is not None and comp.optimized_match is not None)
            else ("Role/JD Match" if display_match else "Run ATS Analysis")
        )
        st.markdown(
            render_kpi_card_html(match_str, "Role / Job Match", match_sub),
            unsafe_allow_html=True,
        )
    with m_col4:
        kw_count = len(display_match.matched_keywords) if display_match else 0
        kw_total = (len(display_match.matched_keywords) + len(display_match.missing_keywords)) if display_match else 0
        kw_str = f"{kw_count}/{kw_total}" if kw_total else "—"
        st.markdown(
            render_kpi_card_html(
                kw_str,
                "Matched Keywords",
                f"{len(display_match.missing_keywords)} missing" if display_match else "Pending analysis",
            ),
            unsafe_allow_html=True,
        )

    # Middle Split Row: Score Breakdown Bars + Quick Actions
    left, right = st.columns([1.45, 1])

    with left:
        if display_ats is not None:
            c_map = {c.name: c for c in display_ats.criteria}
            kw_score = display_match.keyword_score if display_match else 0.0
            kw_max = display_match.keyword_max if display_match else 20.0
            bullet_c = c_map.get("Bullet Quality & Action Verbs")
            format_c = c_map.get("ATS Parsing & Formatting Safety")
            rel_c = c_map.get("Role & Keyword Relevance")

            bars_html = render_progress_bars_html(
                [
                    ("Keyword Alignment", kw_score, kw_max),
                    ("Bullet Quality & Verbs", bullet_c.score if bullet_c else 0.0, bullet_c.max_score if bullet_c else 20.0),
                    ("Formatting & Parsing", format_c.score if format_c else 0.0, format_c.max_score if format_c else 20.0),
                    ("Role & JD Relevance", rel_c.score if rel_c else 0.0, rel_c.max_score if rel_c else 15.0),
                ]
            )
        else:
            bars_html = render_progress_bars_html(
                [
                    ("Keyword Alignment", 0.0, 100.0),
                    ("Bullet Quality & Verbs", 0.0, 100.0),
                    ("Formatting & Parsing", 0.0, 100.0),
                    ("Role & JD Relevance", 0.0, 100.0),
                ]
            )

        st.markdown(
            f"""
            <div class="rf-card">
                <div class="rf-card-title">Live ATS &amp; Role Readiness</div>
                <div class="rf-card-sub">Transparent estimates across keywords, bullet quality, formatting, and target-role fit.</div>
                {bars_html}
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("Improve My Resume →", type="primary", use_container_width=True):
            if not target_role:
                _go_to("Target Job Role")
            elif resume is None:
                _go_to("Upload Resume")
            elif ats is None:
                _go_to("ATS Analysis")
            elif st.session_state.smart_questions is None:
                _go_to("Smart Questions")
            else:
                _go_to("Resume Optimization")

    with right:
        st.markdown(
            """
            <div class="rf-card" style="padding-bottom:0.65rem;">
                <div class="rf-card-title">Quick Actions</div>
                <div class="rf-card-sub">Step-by-step optimization pipeline</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("🎯 2. Which Role Are You Targeting?", type="primary", use_container_width=True):
            _go_to("Target Job Role")
        if st.button("📄 3. Upload Resume (PDF / DOCX)", use_container_width=True):
            _go_to("Upload Resume")
        if st.button("📋 4. Job Description (Optional)", use_container_width=True):
            _go_to("Job Description")
        if st.button("📊 5. Run ATS & Gap Analysis", use_container_width=True):
            _go_to("ATS Analysis")
        if st.button("📈 8. Before & After Comparison", use_container_width=True):
            _go_to("Before & After Comparison")

    # Bottom Row: 1-2-3 Onboarding Stepper + Privacy & Local AI Panel
    b_left, b_right = st.columns([1.35, 1])
    with b_left:
        st.markdown(
            render_stepper_html(
                step1_done=bool(target_role and resume is not None),
                step2_done=bool(ats is not None),
                step3_done=bool(comp is not None),
            ),
            unsafe_allow_html=True,
        )
    with b_right:
        st.markdown(
            f"""
            <div class="rf-card">
                <div class="rf-card-title">Local AI &amp; Honesty Shield</div>
                <div class="rf-card-sub">Active Engine: <strong style="color:#A78BFA;">{active_model or 'Rule-Based Only'}</strong></div>
                <div style="font-size:0.82rem; color:#CBD5E1; line-height:1.5;">
                    • 100% local processing via Ollama — zero paid APIs.<br/>
                    • Never fabricates skills, projects, metrics, or certifications.<br/>
                    • Independent re-scoring from the real generated DOCX.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
