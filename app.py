"""Main Streamlit entry point for AI Resume Analyzer & Job Optimizer."""

from __future__ import annotations

import streamlit as st

from src.config import get_secret
from ui.pages.comparison_view import render_comparison_view
from ui.pages.download_report import render_download_report
from ui.pages.home import render_home
from ui.pages.job_description import render_job_description
from ui.pages.optimized_resume import render_optimized_resume
from ui.pages.resume_analysis import render_resume_analysis
from ui.pages.resume_improvement import render_resume_improvement
from ui.pages.smart_questions import render_smart_questions
from ui.pages.target_role import render_target_role
from ui.pages.upload_resume import render_upload_resume
from ui.sidebar import render_sidebar
from ui.state import init_state
from ui.theme import DARK_SAAS_CSS

st.set_page_config(
    page_title="ResumeForge AI — Resume Analyzer & ATS Optimizer",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

PAGE_ROUTER = {
    "Dashboard": render_home,
    "Target Job Role": render_target_role,
    "Upload Resume": render_upload_resume,
    "Job Description": render_job_description,
    "ATS Analysis": render_resume_analysis,
    "Smart Questions": render_smart_questions,
    "Resume Optimization": render_resume_improvement,
    "Before & After Comparison": render_comparison_view,
    "Resume Preview & Editing": render_optimized_resume,
    "Export Center": render_download_report,
}


def main() -> None:
    """Initialize session state, apply dark SaaS CSS, render sidebar, and route page."""
    # Warm secret lookup (.env first, safe st.secrets fallback for Streamlit Cloud).
    _ = get_secret("GROQ_API_KEY")
    _ = get_secret("GEMINI_API_KEY")
    st.markdown(DARK_SAAS_CSS, unsafe_allow_html=True)
    init_state()
    render_sidebar()

    active_page = st.session_state.get("current_page", "Dashboard")
    renderer = PAGE_ROUTER.get(active_page, render_home)
    renderer()


if __name__ == "__main__":
    main()
