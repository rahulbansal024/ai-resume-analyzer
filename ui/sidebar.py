"""Dark SaaS sidebar navigation, 10-step workflow tracker, and local Ollama selector."""

from __future__ import annotations

import streamlit as st

from ui.state import (
    PAGES,
    RULE_BASED_OPTION,
    refresh_ollama_status,
    reset_all_session,
)

NAV_LABELS = {
    "Dashboard": "🏠  1. Dashboard",
    "Target Job Role": "🎯  2. Target Job Role",
    "Upload Resume": "📄  3. Upload Resume",
    "Job Description": "📋  4. Job Description (Opt.)",
    "ATS Analysis": "📊  5. ATS Analysis",
    "Smart Questions": "💬  6. Smart Questions",
    "Resume Optimization": "✨  7. Resume Optimization",
    "Before & After Comparison": "📈  8. Before & After",
    "Resume Preview & Editing": "📝  9. Preview & Editing",
    "Export Center": "⬇️  10. Export Center",
}


def _on_sidebar_nav_change() -> None:
    """Sync current_page when the user clicks a sidebar navigation item directly."""
    selected = st.session_state.get("sidebar_nav_radio")
    if selected in PAGES:
        st.session_state.current_page = selected


def render_sidebar() -> None:
    """Render dark SaaS navigation menu, workflow status, and local Ollama controls."""
    with st.sidebar:
        st.markdown(
            """
            <div class="rf-brand">
                <div class="rf-brand-icon">⚡</div>
                <div>
                    <div class="rf-brand-title">ResumeForge AI</div>
                    <div class="rf-brand-sub">ATS &amp; Job Optimizer</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Apply any programmatic page transition BEFORE instantiating st.radio.
        pending = st.session_state.pop("_pending_page", None)
        if pending in PAGES:
            st.session_state.current_page = pending
            st.session_state.sidebar_nav_radio = pending
        elif st.session_state.get("sidebar_nav_radio") not in PAGES:
            current = st.session_state.get("current_page", PAGES[0])
            st.session_state.sidebar_nav_radio = current if current in PAGES else PAGES[0]

        st.radio(
            "Navigation",
            options=PAGES,
            key="sidebar_nav_radio",
            format_func=lambda p: NAV_LABELS.get(p, p),
            on_change=_on_sidebar_nav_change,
            label_visibility="collapsed",
        )

        st.divider()
        st.caption("WORKFLOW STATUS")
        has_role = bool((st.session_state.get("target_job_role") or "").strip())
        has_resume = st.session_state.parsed_resume is not None
        has_ats = st.session_state.ats_audit is not None
        has_opt = st.session_state.bullet_rewrites is not None
        has_comp = st.session_state.optimization_comparison is not None

        st.markdown(f"{'✅' if has_role else '⬜'} Target Role Selected")
        st.markdown(f"{'✅' if has_resume else '⬜'} Resume Uploaded")
        st.markdown(f"{'✅' if has_ats else '⬜'} Original ATS Analyzed")
        st.markdown(f"{'✅' if has_opt else '⬜'} Optimization Reviewed")
        st.markdown(f"{'✅' if has_comp else '⬜'} Before/After Verified")

        st.divider()
        st.caption("CLOUD AI ENGINE")
        status = st.session_state.ollama_status

        if status and status.available and status.models:
            provider = getattr(status, "provider", "") or (
                "gemini" if all(m.lower().startswith("gemini") for m in status.models) else "groq"
            )
            if provider == "gemini":
                st.info("AI Engine: Gemini Fallback", icon="⚡")
            else:
                st.success("AI Engine: Groq (Fast Free Tier)", icon="⚡")
            options = status.models + [RULE_BASED_OPTION]
        elif status and status.available:
            st.warning("AI Engine ready • No models listed")
            options = [RULE_BASED_OPTION]
        else:
            st.error("Offline • Rule-based mode")
            options = [RULE_BASED_OPTION]

        current_model = st.session_state.get("selected_model", options[0])
        model_idx = options.index(current_model) if current_model in options else 0
        st.session_state.selected_model = st.selectbox(
            "Model",
            options=options,
            index=model_idx,
            label_visibility="collapsed",
        )

        col1, col2 = st.columns(2)
        with col1:
            if st.button("Refresh AI", use_container_width=True):
                refresh_ollama_status()
                st.rerun()
        with col2:
            if st.button("Reset", use_container_width=True):
                reset_all_session()
                st.rerun()
