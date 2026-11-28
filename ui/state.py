"""Session state helpers for managing the 10-step workflow across Streamlit pages."""

from __future__ import annotations

import streamlit as st

from src.ai.llm_client import FastLLMClient
from src.ai.ollama_client import OllamaClient
from src.config import GROQ_PRIMARY_MODEL, OLLAMA_BASE_URL
from src.models import UserConfirmations

PAGES = [
    "Dashboard",
    "Target Job Role",
    "Upload Resume",
    "Job Description",
    "ATS Analysis",
    "Smart Questions",
    "Resume Optimization",
    "Before & After Comparison",
    "Resume Preview & Editing",
    "Export Center",
]

RULE_BASED_OPTION = "Rule-Based Only (No LLM)"


def init_state() -> None:
    """Ensure all expected session_state keys exist with safe defaults."""
    defaults = {
        "current_page": "Dashboard",
        "_pending_page": None,
        "ollama_url": OLLAMA_BASE_URL,
        "ollama_status": None,
        "selected_model": "",
        "target_job_role": "",
        "parsed_resume": None,
        "uploaded_file_sig": None,
        "jd_raw_text": "",
        "parsed_jd": None,
        "ats_audit": None,
        "job_match": None,
        "grammar_issues": None,
        "bullet_rewrites": None,
        "keyword_placements": None,
        "smart_questions": None,
        "missing_metric_entries": [],
        "missing_links": None,
        "discovered_projects": None,
        "github_repo_urls": {},
        "github_extracted_facts": {},
        "confirmations": UserConfirmations(),
        "generated_summary": "",
        "optimized_content": None,
        "optimized_content_sig": None,
        "optimized_docx_bytes": None,
        "optimized_pdf_bytes": None,
        "optimization_comparison": None,
        "optimization_report": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value

    if st.session_state.ollama_status is None:
        refresh_ollama_status()


def get_ollama_client() -> OllamaClient:
    """Create a fast cloud LLM client (Groq primary with Gemini fallback)."""
    return OllamaClient(base_url=st.session_state.get("ollama_url", OLLAMA_BASE_URL))


def get_llm_client() -> FastLLMClient:
    """Return the active fast cloud LLM client."""
    return get_ollama_client()


def refresh_ollama_status() -> None:
    """Inspect configured cloud API keys and select the primary fast model if available."""
    client = get_ollama_client()
    status = client.check_connection()
    st.session_state.ollama_status = status

    if status.models:
        if st.session_state.selected_model not in status.models:
            st.session_state.selected_model = (
                GROQ_PRIMARY_MODEL if GROQ_PRIMARY_MODEL in status.models else status.models[0]
            )
    else:
        st.session_state.selected_model = RULE_BASED_OPTION


def get_active_model() -> str | None:
    """Return the selected Ollama model name, or None when using rule-based mode."""
    selected = st.session_state.get("selected_model", "")
    status = st.session_state.get("ollama_status")
    if not selected or selected == RULE_BASED_OPTION:
        return None
    if status and status.available and selected in status.models:
        return selected
    return None


def reset_downstream_analysis() -> None:
    """Clear analysis, improvement, and export state after resume, role, or JD changes."""
    st.session_state.ats_audit = None
    st.session_state.job_match = None
    st.session_state.grammar_issues = None
    st.session_state.bullet_rewrites = None
    st.session_state.keyword_placements = None
    st.session_state.smart_questions = None
    st.session_state.missing_metric_entries = []
    st.session_state.missing_links = None
    st.session_state.discovered_projects = None
    st.session_state.github_repo_urls = {}
    st.session_state.github_extracted_facts = {}
    st.session_state.confirmations = UserConfirmations()
    st.session_state.generated_summary = ""
    st.session_state.optimized_content = None
    st.session_state.optimized_content_sig = None
    st.session_state.optimized_docx_bytes = None
    st.session_state.optimized_pdf_bytes = None
    st.session_state.optimization_comparison = None
    st.session_state.optimization_report = None


def navigate_to(page_name: str) -> None:
    """Safely transition to a target page and keep sidebar navigation synchronized."""
    if page_name not in PAGES:
        st.error(f"Navigation error: unknown page '{page_name}'.")
        return
    st.session_state._pending_page = page_name
    st.session_state.current_page = page_name
    st.rerun()


def reset_all_session() -> None:
    """Reset the entire user workflow cleanly."""
    for key in (
        "parsed_resume",
        "uploaded_file_sig",
        "parsed_jd",
        "ats_audit",
        "job_match",
        "grammar_issues",
        "bullet_rewrites",
        "keyword_placements",
        "smart_questions",
        "optimized_content",
        "optimized_content_sig",
        "optimized_docx_bytes",
        "optimized_pdf_bytes",
        "optimization_comparison",
        "optimization_report",
    ):
        st.session_state[key] = None
    st.session_state.target_job_role = ""
    st.session_state.jd_raw_text = ""
    st.session_state.missing_metric_entries = []
    st.session_state.missing_links = None
    st.session_state.discovered_projects = None
    st.session_state.github_repo_urls = {}
    st.session_state.github_extracted_facts = {}
    st.session_state.confirmations = UserConfirmations()
    st.session_state.generated_summary = ""
    st.session_state._pending_page = "Dashboard"
    st.session_state.current_page = "Dashboard"
