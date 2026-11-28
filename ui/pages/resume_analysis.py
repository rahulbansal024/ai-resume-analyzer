"""Step 5: Original ATS & Role/Job Match Analysis page."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.analysis.ats_analyzer import evaluate_ats
from src.analysis.job_matcher import analyze_job_match
from src.analysis.role_profiles import build_default_role_jd, evaluate_role_alignment
from src.parsers.resume_parser import detect_missing_links
from ui.state import navigate_to
from ui.theme import render_circular_gauge_html, render_progress_bars_html


def render_resume_analysis() -> None:
    """Analyze original resume against Target Job Role and optional Job Description."""
    st.header("5. ATS Analysis (Original Resume)")

    target_role = (st.session_state.get("target_job_role") or "").strip()
    resume = st.session_state.parsed_resume
    user_jd = st.session_state.parsed_jd

    if not target_role:
        st.warning("Step 2 required: Tell us **which job role you are targeting** before analyzing.")
        if st.button("Go to 2. Target Job Role →", type="primary"):
            navigate_to("Target Job Role")
        return

    if resume is None:
        st.warning("Please upload your resume on **3. Upload Resume** first.")
        if st.button("Go to 3. Upload Resume →", type="primary"):
            navigate_to("Upload Resume")
        return

    # Use Targeted Job Description Mode if user pasted & analyzed a JD; otherwise Default Role Mode.
    is_jd_mode = user_jd is not None and user_jd.extraction_method != "default_role"
    effective_jd = user_jd if is_jd_mode else build_default_role_jd(target_role)
    mode_label = (
        f"Targeted Job Description Mode ({target_role})"
        if is_jd_mode
        else f"Default Role Mode ({target_role} Industry Baseline)"
    )

    st.info(f"**Active Analysis Mode:** {mode_label}")

    if st.button("Run / Refresh Original ATS Analysis", type="primary") or st.session_state.ats_audit is None:
        st.session_state.ats_audit = evaluate_ats(
            resume,
            target_role=target_role,
            jd=effective_jd,
        )
        st.session_state.job_match = analyze_job_match(resume, effective_jd)
        st.session_state.missing_metric_entries = list(st.session_state.ats_audit.missing_metric_entries)
        st.session_state.smart_questions = None

    if st.session_state.job_match is None:
        st.session_state.job_match = analyze_job_match(resume, effective_jd)

    ats = st.session_state.ats_audit
    st.session_state.missing_metric_entries = list(ats.missing_metric_entries)
    missing_links = detect_missing_links(resume)
    st.session_state.missing_links = missing_links
    match = st.session_state.job_match
    role_align = evaluate_role_alignment(resume, target_role)

    st.caption(ats.ats_disclaimer)

    # Top Circular Gauges + 4-Bar Visual Card
    g1, g2, g3 = st.columns([1, 1, 1.5])
    with g1:
        st.markdown(
            render_circular_gauge_html(ats.total_score, "Original ATS Score", ats.analysis_mode),
            unsafe_allow_html=True,
        )
    with g2:
        match_sub = f"{len(match.matched_skills)} matched / {len(match.missing_skills)} missing"
        st.markdown(
            render_circular_gauge_html(match.total_score, "Role / Job Match", match_sub),
            unsafe_allow_html=True,
        )
    with g3:
        c_map = {c.name: c for c in ats.criteria}
        bullet_c = c_map.get("Bullet Quality & Action Verbs")
        format_c = c_map.get("ATS Parsing & Formatting Safety")
        hygiene_c = c_map.get("Grammar, Spelling & Content Hygiene")
        rel_c = c_map.get("Role & Keyword Relevance")
        bars = render_progress_bars_html(
            [
                ("Bullet Quality & Verbs", bullet_c.score if bullet_c else 0.0, bullet_c.max_score if bullet_c else 20.0),
                ("Formatting & Parsing", format_c.score if format_c else 0.0, format_c.max_score if format_c else 20.0),
                ("Grammar & Hygiene", hygiene_c.score if hygiene_c else 0.0, hygiene_c.max_score if hygiene_c else 10.0),
                ("Role & Keyword Fit", rel_c.score if rel_c else 0.0, rel_c.max_score if rel_c else 15.0),
            ]
        )
        st.markdown(
            f'<div class="rf-card"><div class="rf-card-title">Key ATS Pillars</div>{bars}</div>',
            unsafe_allow_html=True,
        )

    tab_ats, tab_match, tab_gaps = st.tabs(
        ["7-Criteria ATS Breakdown", "Skills & Keywords Matrix", "Weaknesses & Content Gaps"]
    )

    with tab_ats:
        for criterion in ats.criteria:
            ratio = criterion.score / criterion.max_score if criterion.max_score else 0.0
            with st.container(border=True):
                left, right = st.columns([3, 1])
                with left:
                    st.markdown(f"**{criterion.name}** — `{criterion.status}`")
                    st.caption(criterion.details)
                    for rec in criterion.recommendations:
                        st.markdown(f"- {rec}")
                with right:
                    st.metric("Points", f"{criterion.score} / {criterion.max_score}")
                    st.progress(min(1.0, ratio))

    with tab_match:
        st.markdown(
            f"**Target Role Alignment ({role_align['target_role']}):** "
            f"Core competency coverage = **{role_align['core_coverage_pct']}%**"
        )
        st.markdown("**Transparent Match Calculation**")
        for line in match.score_explanation:
            st.markdown(f"- {line}")

        rows = [
            {
                "Skill": s.skill,
                "Requirement": s.category.title(),
                "Status": s.status.title(),
                "Evidence": s.evidence,
            }
            for s in (match.matched_skills + match.partial_skills + match.missing_skills)
        ]
        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

        kw1, kw2 = st.columns(2)
        with kw1:
            st.markdown("**Matched Keywords**")
            if match.matched_keywords:
                st.markdown(
                    "".join(f'<span class="pill-tag pill-match">{k}</span>' for k in match.matched_keywords),
                    unsafe_allow_html=True,
                )
            else:
                st.caption("None detected.")
        with kw2:
            st.markdown("**Missing Keywords (Add ONLY if genuinely possessed)**")
            if match.missing_keywords:
                st.markdown(
                    "".join(f'<span class="pill-tag pill-missing">{k}</span>' for k in match.missing_keywords),
                    unsafe_allow_html=True,
                )
            else:
                st.success("All tracked keywords are present!")

    with tab_gaps:
        g_left, g_right = st.columns(2)
        with g_left:
            st.markdown("**Weak Bullet Points Detected**")
            if ats.weak_bullets:
                for wb in ats.weak_bullets:
                    st.markdown(f"- {wb}")
            else:
                st.success("All bullets use strong action verbs, conciseness, and metrics.")

            st.markdown("**Entries Lacking Hard Numerical Metrics (Experience & Projects)**")
            if ats.missing_metric_entries:
                for entry in ats.missing_metric_entries:
                    st.warning(
                        f"**[{entry.section}]** {entry.entry_title} — "
                        f"{len(entry.unquantified_bullets)} bullet(s) lack quantified numbers."
                    )
            else:
                st.success("Every Experience and Project entry includes hard numerical metrics.")

            if missing_links["has_any_missing"]:
                missing_items: list[str] = []
                if missing_links["missing_linkedin"]:
                    missing_items.append("LinkedIn Profile")
                if missing_links["missing_github_profile"]:
                    missing_items.append("GitHub Profile")
                proj_missing = list(missing_links["projects_missing_links"])  # type: ignore[arg-type]
                if proj_missing:
                    missing_items.append(f"Project link(s): {', '.join(proj_missing[:3])}")
                st.info(
                    "🔗 **Optional Links Not Detected:** "
                    + " • ".join(missing_items)
                    + ". You can add them in **Step 6 (Smart Questions)**."
                )

            st.markdown("**ATS & Language Weaknesses**")
            for w in ats.weaknesses or ["No major structural weaknesses found."]:
                st.warning(w)
        with g_right:
            st.markdown("**Formatting Risks**")
            for r in ats.formatting_risks or ["No major formatting risks detected."]:
                st.markdown(f"- {r}")

            st.markdown("**Qualifications Check**")
            for mq in match.matched_qualifications:
                st.success(f"Supported: {mq}")
            for gq in match.qualification_gaps:
                st.warning(f"Gap / Not Clearly Shown: {gq}")

    if st.button("Continue to 6. Smart Information Collection →", type="primary"):
        navigate_to("Smart Questions")
