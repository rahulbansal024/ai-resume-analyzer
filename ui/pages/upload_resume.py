"""Step 3: Upload Resume page."""

from __future__ import annotations

import streamlit as st

from src.parsers.resume_parser import ResumeParseError, detect_missing_links, parse_resume
from ui.state import navigate_to, reset_downstream_analysis


def render_upload_resume() -> None:
    """Render resume file upload, validation, layout diagnostics, and text review."""
    st.header("3. Upload Resume")
    target_role = (st.session_state.get("target_job_role") or "").strip()
    if target_role:
        st.info(f"**Target Job Role:** {target_role}")
    else:
        st.warning("Set your Target Job Role on **2. Target Job Role** first.")

    st.write("Upload your resume in **PDF** or **DOCX** format. All processing runs locally on your machine.")

    uploaded = st.file_uploader(
        "Choose a resume file (.pdf or .docx)",
        type=["pdf", "docx"],
        help="Maximum file size: 10 MB. Scanned image-only PDFs cannot be read without text layers.",
    )

    if uploaded is not None:
        raw_bytes = uploaded.getvalue()
        sig = (uploaded.name, len(raw_bytes))
        if st.session_state.uploaded_file_sig != sig:
            try:
                parsed = parse_resume(uploaded.name, raw_bytes)
                st.session_state.parsed_resume = parsed
                st.session_state.uploaded_file_sig = sig
                reset_downstream_analysis()
                st.success(f"Successfully parsed **{parsed.filename}** ({parsed.file_type.upper()}).")
            except ResumeParseError as exc:
                st.error(f"Could not read resume: {exc}")
                return

    resume = st.session_state.parsed_resume
    if resume is None:
        st.info("Upload a PDF or DOCX file above to inspect extracted text and ATS structure.")
        return

    for warn in resume.warnings:
        st.warning(warn)

    missing_links = detect_missing_links(resume)
    st.session_state.missing_links = missing_links
    if missing_links["has_any_missing"]:
        missing_parts: list[str] = []
        if missing_links["missing_linkedin"]:
            missing_parts.append("LinkedIn Profile")
        if missing_links["missing_github_profile"]:
            missing_parts.append("GitHub Profile")
        proj_missing = list(missing_links["projects_missing_links"])  # type: ignore[arg-type]
        if proj_missing:
            missing_parts.append(f"Project link(s) for {', '.join(proj_missing[:3])}")
        st.info(
            "🔗 **Optional Missing Links Detected:** "
            + " • ".join(missing_parts)
            + ". You can optionally add them in **Step 6 (Smart Questions)**."
        )

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Format", resume.file_type.upper())
    col2.metric("Pages", resume.layout.page_count)
    col3.metric("Words", resume.layout.word_count)
    col4.metric("Bullets", resume.layout.bullet_count)
    col5.metric("Tables / Images", f"{resume.layout.table_count} / {resume.layout.image_count}")

    tab_text, tab_sections, tab_contact = st.tabs(
        ["Extracted Text Review", "Detected Sections", "Detected Contact Info"]
    )

    with tab_text:
        st.text_area(
            "Extracted Resume Text (Read-Only Review)",
            value=resume.cleaned_text,
            height=340,
            disabled=True,
        )

    with tab_sections:
        if resume.detected_headings:
            st.write("**Standard Headings Detected:**", ", ".join(h.title() for h in resume.detected_headings))
        else:
            st.warning("No standard section headings detected. We will structure standard headings in the optimized resume.")
        for sec_name, sec_lines in resume.sections.items():
            if sec_lines:
                with st.expander(f"{sec_name.title()} ({len(sec_lines)} lines)", expanded=False):
                    st.text("\n".join(sec_lines))

    with tab_contact:
        c = resume.contact
        st.write(f"**Name:** {c.name or 'Not clearly detected'}")
        st.write(f"**Emails:** {', '.join(c.emails) or 'None detected'}")
        st.write(f"**Phones:** {', '.join(c.phones) or 'None detected'}")
        st.write(f"**LinkedIn:** {', '.join(c.linkedin_urls) or 'None detected'}")
        st.write(f"**GitHub:** {', '.join(c.github_urls) or 'None detected'}")

    c_jd, c_ats = st.columns(2)
    with c_jd:
        if st.button("Continue to 4. Job Description (Optional) →", type="primary", use_container_width=True):
            navigate_to("Job Description")
    with c_ats:
        if st.button("Skip JD & Analyze for Target Role →", use_container_width=True):
            navigate_to("ATS Analysis")
