"""Step 2: Target Job Role selection page."""

from __future__ import annotations

import streamlit as st

from src.analysis.role_profiles import POPULAR_ROLES, get_role_profile
from ui.state import navigate_to, reset_downstream_analysis


def render_target_role() -> None:
    """Ask the user: 'Which job role are you targeting?'"""
    st.header("2. Which job role are you targeting?")
    st.write(
        "Select or type your target job role first. If you skip pasting a job description later, "
        "the app automatically optimizes your resume using **Default Role Mode** industry expectations."
    )

    st.markdown("**Quick-Select Target Roles:**")
    cols = st.columns(len(POPULAR_ROLES))
    for idx, role in enumerate(POPULAR_ROLES):
        with cols[idx]:
            if st.button(role, key=f"preset_role_{role}", use_container_width=True):
                if st.session_state.target_job_role != role:
                    st.session_state.target_job_role = role
                    reset_downstream_analysis()
                st.rerun()

    role_input = st.text_input(
        "Which job role are you targeting?",
        value=st.session_state.get("target_job_role", ""),
        placeholder="e.g., Data Analyst, Business Analyst, Data Scientist, AI Engineer, Python Developer, Software Developer",
    )

    cleaned_role = role_input.strip()
    if cleaned_role:
        profile = get_role_profile(cleaned_role)
        with st.container(border=True):
            st.subheader(f"Default Role Mode Profile: {cleaned_role}")
            st.markdown("**Typical Industry Competencies Evaluated (if no JD is pasted):**")
            st.markdown(
                "".join(f'<span class="pill-tag">{s}</span>' for s in profile.core_skills),
                unsafe_allow_html=True,
            )
            st.markdown("**ATS Optimization Focus Areas:**")
            for area in profile.focus_areas:
                st.markdown(f"- {area}")

    col_save, col_next = st.columns(2)
    with col_save:
        if st.button("Save Target Role", type="secondary", use_container_width=True):
            if not cleaned_role:
                st.error("Please enter a target job role before continuing.")
            else:
                if st.session_state.target_job_role != cleaned_role:
                    st.session_state.target_job_role = cleaned_role
                    if st.session_state.parsed_jd is not None:
                        st.session_state.parsed_jd.job_title = cleaned_role
                    reset_downstream_analysis()
                st.success(f"Target job role set to **{cleaned_role}**.")
    with col_next:
        if st.button("Save & Continue to Upload Resume →", type="primary", use_container_width=True):
            if not cleaned_role:
                st.error("Please enter a target job role before continuing.")
            else:
                if st.session_state.target_job_role != cleaned_role:
                    st.session_state.target_job_role = cleaned_role
                    if st.session_state.parsed_jd is not None:
                        st.session_state.parsed_jd.job_title = cleaned_role
                    reset_downstream_analysis()
                navigate_to("Upload Resume")
