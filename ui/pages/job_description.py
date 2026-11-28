"""Step 4: Optional Job Description analysis page."""

from __future__ import annotations

import streamlit as st

from src.analysis.role_profiles import get_role_profile
from src.parsers.jd_parser import JDParseError, parse_job_description
from ui.state import get_active_model, get_ollama_client, navigate_to, reset_downstream_analysis


def render_job_description() -> None:
    """Render optional job description input for job-specific optimization."""
    st.header("4. Job Description (Optional)")
    target_role = (st.session_state.get("target_job_role") or "").strip()

    if target_role:
        st.info(
            f"**Target Job Role:** {target_role}  \n"
            "Paste a specific job posting for **Targeted Job Description Mode**, or skip directly to **ATS Analysis** "
            "to use **Default Role Mode**."
        )
    else:
        st.warning("Set your Target Job Role on **2. Target Job Role** first.")

    col_sample, col_skip = st.columns([1.2, 1])
    with col_sample:
        sample_label = f"Load Sample JD for {target_role}" if target_role else "Load Sample Job Description"
        if st.button(sample_label, use_container_width=True):
            st.session_state.jd_raw_text = get_role_profile(target_role or "Data Analyst").sample_jd
            st.rerun()
    with col_skip:
        if st.button("Skip JD & Use Default Role Mode →", use_container_width=True):
            st.session_state.parsed_jd = None
            reset_downstream_analysis()
            navigate_to("ATS Analysis")

    jd_input = st.text_area(
        "Paste Job Description Here (Optional)",
        value=st.session_state.jd_raw_text,
        height=240,
        placeholder="Paste the full job posting including title, responsibilities, required skills, and preferred skills...",
    )
    st.session_state.jd_raw_text = jd_input

    active_model = get_active_model()
    if active_model:
        provider_tag = "Gemini" if active_model.lower().startswith("gemini") else "Groq"
        mode_label = f"{provider_tag} ({active_model}) + Rules"
    else:
        mode_label = "Rule-Based Extraction"

    c_analyze, c_clear = st.columns([1.5, 1])
    with c_analyze:
        if st.button("Analyze Job Description", type="primary", use_container_width=True):
            with st.spinner(f"Extracting job requirements ({mode_label})..."):
                try:
                    parsed_jd = parse_job_description(
                        jd_input,
                        ollama_client=get_ollama_client() if active_model else None,
                        model=active_model,
                        target_role=target_role,
                    )
                    st.session_state.parsed_jd = parsed_jd
                    reset_downstream_analysis()
                    st.success(f"Job description analyzed via **{parsed_jd.extraction_method}**.")
                except JDParseError as exc:
                    st.error(str(exc))
                    return
    with c_clear:
        if st.button("Clear Pasted JD", use_container_width=True):
            st.session_state.jd_raw_text = ""
            st.session_state.parsed_jd = None
            reset_downstream_analysis()
            st.rerun()

    jd = st.session_state.parsed_jd
    if jd is None:
        st.info("No custom JD analyzed yet. You can paste one above or skip to **5. ATS Analysis** for Default Role Mode.")
        return

    for warn in jd.warnings:
        st.warning(warn)

    st.subheader(f"Extracted Role: {jd.job_title or target_role or 'Not explicitly stated'}")
    st.caption(f"Extraction method: `{jd.extraction_method}`")

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Required Skills**")
        if jd.required_skills:
            st.markdown(
                "".join(f'<span class="pill-tag">{s}</span>' for s in jd.required_skills),
                unsafe_allow_html=True,
            )
        else:
            st.caption("No distinct required skills found.")

        st.markdown("**Responsibilities**")
        for resp in jd.responsibilities:
            st.markdown(f"- {resp}")

    with col2:
        st.markdown("**Preferred / Nice-to-Have Skills**")
        if jd.preferred_skills:
            st.markdown(
                "".join(f'<span class="pill-tag">{s}</span>' for s in jd.preferred_skills),
                unsafe_allow_html=True,
            )
        else:
            st.caption("No separate preferred skills listed (weights adjust automatically).")

        st.markdown("**Qualifications & Keywords**")
        for qual in jd.qualifications:
            st.markdown(f"- {qual}")
        if jd.keywords:
            st.caption("Keywords: " + ", ".join(jd.keywords))

    if st.button("Continue to 5. ATS Analysis →", type="primary"):
        navigate_to("ATS Analysis")
