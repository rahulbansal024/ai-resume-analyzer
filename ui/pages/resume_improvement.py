"""Step 7: Resume Optimization page (Summary, Bullets, Grammar, Keywords)."""

from __future__ import annotations

import streamlit as st

from src.analysis.ats_analyzer import auto_discover_and_enrich_projects, evaluate_ats
from src.analysis.job_matcher import analyze_job_match
from src.analysis.resume_improver import (
    apply_verified_metric_to_bullet,
    check_grammar_and_style,
    generate_bullet_rewrites,
    generate_tailored_summary,
    suggest_keyword_placements,
)
from src.analysis.role_profiles import build_default_role_jd
from src.generators.resume_builder import extract_verified_skills
from ui.state import get_active_model, get_ollama_client, navigate_to


def render_resume_improvement() -> None:
    """Generate and review role/JD-targeted improvements with full user approval control."""
    st.header("7. Resume Optimization (Review & Approve)")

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

    active_model = get_active_model()
    if active_model:
        provider_tag = "Gemini" if active_model.lower().startswith("gemini") else "Groq"
        mode_label = f"{provider_tag}: {active_model}"
    else:
        mode_label = "Rule-Based Mode"
    confirmations = st.session_state.confirmations

    if st.session_state.get("discovered_projects") is None:
        discovered = auto_discover_and_enrich_projects(
            resume,
            missing_entries=st.session_state.get("missing_metric_entries"),
            confirmations=confirmations,
            fetch_metrics=True,
        )
        st.session_state.discovered_projects = discovered
        st.session_state.github_extracted_facts = dict(confirmations.github_extracted_facts)
        st.session_state.github_repo_urls = dict(confirmations.github_repo_urls)
        st.session_state.confirmations = confirmations

    if st.button(f"Generate / Refresh AI Optimization ({mode_label})", type="primary") or not st.session_state.generated_summary:
        client = get_ollama_client() if active_model else None
        match = st.session_state.job_match
        missing_skill_names = [s.skill for s in match.missing_skills] if match else []
        verified_skills = extract_verified_skills(resume, match, effective_jd, confirmations)

        with st.spinner("Tailoring summary, rewriting bullets with strong action verbs, and checking grammar..."):
            st.session_state.generated_summary = generate_tailored_summary(
                resume=resume,
                jd=effective_jd,
                verified_skills=verified_skills,
                ollama_client=client,
                model=active_model,
            )
            confirmations.custom_summary = st.session_state.generated_summary
            grammar_list = check_grammar_and_style(
                resume, ollama_client=client, model=active_model
            )
            for g in grammar_list:
                g.accepted = True
            st.session_state.grammar_issues = grammar_list
            confirmations.accepted_grammar_originals = [g.original_text for g in grammar_list]

            rewrites = generate_bullet_rewrites(
                resume,
                jd=effective_jd,
                missing_skills=missing_skill_names,
                ollama_client=client,
                model=active_model,
                confirmations=confirmations,
            )
            st.session_state.bullet_rewrites = rewrites
            confirmations.accepted_bullet_ids = [rw.id for rw in rewrites if rw.accepted]
            st.session_state.keyword_placements = suggest_keyword_placements(
                resume, effective_jd, match
            )
            st.session_state.optimized_content = None
            st.session_state.optimized_content_sig = None
            st.session_state.optimized_docx_bytes = None
            st.session_state.optimized_pdf_bytes = None
            st.session_state.optimization_comparison = None

    grammar_issues = st.session_state.grammar_issues or []
    rewrites = st.session_state.bullet_rewrites or []
    placements = st.session_state.keyword_placements or []

    # Visible Extracted GitHub Metrics verification box
    extracted_facts_items = [
        payload
        for payload in (confirmations.github_extracted_facts or {}).values()
        if isinstance(payload, dict)
        and not payload.get("error")
        and (payload.get("repo_metrics") or payload.get("verified_facts"))
    ]
    if extracted_facts_items:
        with st.container(border=True):
            st.markdown("### 📊 Extracted GitHub Metrics")
            st.caption("Strictly verified facts and dataset/SQL counts pulled from your linked GitHub repositories:")
            seen_repo_urls: set[str] = set()
            for payload in extracted_facts_items:
                repo_url = str(payload.get("repo_url") or "")
                if repo_url in seen_repo_urls:
                    continue
                seen_repo_urls.add(repo_url)
                proj_label = str(payload.get("entry_title") or payload.get("repo") or "Project").strip()
                metrics_list = list(payload.get("repo_metrics") or payload.get("verified_facts") or [])
                metrics_str = " • ".join(metrics_list)
                st.markdown(f"- **{proj_label}** ([{repo_url}]({repo_url})): {metrics_str}")

    # A. Summary
    st.subheader("A. Tailored Professional Summary (Before vs. After)")
    orig_summary = " ".join(resume.sections.get("summary", [])).strip() or "(No summary section in original resume)"
    c_s1, c_s2 = st.columns(2)
    with c_s1:
        st.markdown("**Original Summary**")
        st.info(orig_summary)
    with c_s2:
        st.markdown("**Tailored Summary (Editable)**")
        edited_summary = st.text_area(
            "Tailored summary",
            value=confirmations.custom_summary or st.session_state.generated_summary,
            height=110,
            label_visibility="collapsed",
        )
        confirmations.custom_summary = edited_summary.strip()

    confirmations.accepted_summary = st.checkbox(
        "Approve tailored summary (uncheck to keep original summary)",
        value=confirmations.accepted_summary,
        key="opt_accept_summary_cb",
    )

    st.divider()

    # B. Action-Verb Bullet Improvements
    st.subheader("B. Experience, Internship & Project Bullet Rewrites")
    st.caption("Structured as Action Verb + Task + Tools/Methods + Verified Impact. Edit, approve, or uncheck any item.")
    accepted_ids: list[str] = []
    metric_inputs: dict[str, str] = dict(confirmations.metric_inputs)

    if rewrites:
        for rw in rewrites:
            with st.container(border=True):
                st.markdown(f"**[{rw.section}] Bullet `{rw.id}`**")
                if rw.fact_warning:
                    st.warning(f"Fact Guard: {rw.fact_warning}")

                col_b, col_a = st.columns(2)
                with col_b:
                    st.markdown("**Original**")
                    st.write(rw.original)
                with col_a:
                    st.markdown("**Improved (Editable)**")
                    current_metric = metric_inputs.get(rw.id, rw.user_metric_value)
                    display_improved = (
                        apply_verified_metric_to_bullet(rw.improved, current_metric)
                        if current_metric
                        else rw.improved
                    )
                    edited_text = st.text_area(
                        f"Edit {rw.id}",
                        value=display_improved,
                        height=85,
                        key=f"opt_edit_rw_{rw.id}",
                        label_visibility="collapsed",
                    )
                    rw.improved = edited_text.strip()

                st.caption(f"Why: {rw.rationale}")
                if getattr(rw, "github_metric_source", ""):
                    st.caption(f"Verified from GitHub: {rw.github_metric_source}")
                use_it = st.checkbox(
                    f"Approve rewrite for {rw.id}",
                    value=rw.accepted,
                    key=f"opt_accept_rw_{rw.id}",
                )
                rw.accepted = use_it
                if use_it:
                    accepted_ids.append(rw.id)

                if rw.needs_metric_confirmation:
                    metric_val = st.text_input(
                        rw.metric_prompt or "Optional verified metric (leave blank if none)",
                        value=metric_inputs.get(rw.id, rw.user_metric_value),
                        placeholder="e.g., 12,000 rows processed or 25% faster runtime",
                        key=f"opt_metric_rw_{rw.id}",
                    )
                    rw.user_metric_value = metric_val.strip()
                    if metric_val.strip():
                        metric_inputs[rw.id] = metric_val.strip()
                        st.caption(
                            f"Preview with verified metric: *{apply_verified_metric_to_bullet(rw.improved, metric_val.strip())}*"
                        )
                    else:
                        metric_inputs.pop(rw.id, None)
    else:
        st.info("No bullet points found in Experience, Projects, or Internships.")

    confirmations.accepted_bullet_ids = accepted_ids
    confirmations.metric_inputs = metric_inputs

    st.divider()

    # C. Grammar & Spelling Fixes
    st.subheader("C. Grammar, Spelling & Clarity Fixes")
    accepted_grammar: list[str] = []
    if grammar_issues:
        for idx, issue in enumerate(grammar_issues):
            with st.container(border=True):
                st.markdown(f"**{issue.issue_type}** (`{issue.source}`) — {issue.explanation}")
                c1, c2 = st.columns(2)
                c1.markdown(f"**Before:** `{issue.original_text}`")
                c2.markdown(f"**After:** `{issue.suggested_fix}`")
                checked = st.checkbox(
                    "Apply fix",
                    value=issue.accepted,
                    key=f"opt_grammar_{idx}",
                )
                issue.accepted = checked
                if checked:
                    accepted_grammar.append(issue.original_text)
    else:
        st.success("No spelling or grammar issues detected.")
    confirmations.accepted_grammar_originals = accepted_grammar

    st.divider()

    # D. Missing Keywords & Skill Confirmations
    st.subheader("D. Missing Keywords & Genuine Skill Confirmation")
    match = st.session_state.job_match
    if placements:
        with st.expander("Where Missing Keywords Fit Naturally (If Genuinely Used)", expanded=False):
            for p in placements:
                st.markdown(f"- **{p.keyword}** (`{p.category}`) → *{p.suggested_section}*: {p.reason}")

    if match and match.missing_skills:
        st.markdown("Tick **ONLY** skills you genuinely possess to include them in your optimized Skills section:")
        confirmed_skills: list[str] = []
        cols = st.columns(3)
        for idx, item in enumerate(match.missing_skills):
            with cols[idx % 3]:
                checked = st.checkbox(
                    f"{item.skill} ({item.category})",
                    value=item.skill in confirmations.confirmed_skills,
                    key=f"opt_confirm_skill_{item.skill}",
                )
                if checked:
                    confirmed_skills.append(item.skill)
        confirmations.confirmed_skills = confirmed_skills
    else:
        st.success("All required and preferred skills are matched or partially matched.")

    col_save, col_next = st.columns(2)
    with col_save:
        if st.button("Save Optimization Approvals", use_container_width=True):
            st.session_state.confirmations = confirmations
            st.session_state.optimized_content = None
            st.session_state.optimized_content_sig = None
            st.session_state.optimized_docx_bytes = None
            st.session_state.optimized_pdf_bytes = None
            st.session_state.optimization_comparison = None
            st.success(
                f"Saved: {len(accepted_ids)} bullet rewrite(s), "
                f"{len(accepted_grammar)} grammar fix(es), "
                f"{len(confirmations.confirmed_skills)} confirmed skill(s)."
            )
    with col_next:
        if st.button("Generate Resume & Compare Before vs. After →", type="primary", use_container_width=True):
            st.session_state.confirmations = confirmations
            st.session_state.optimized_content = None
            st.session_state.optimized_content_sig = None
            st.session_state.optimized_docx_bytes = None
            st.session_state.optimized_pdf_bytes = None
            st.session_state.optimization_comparison = None
            navigate_to("Before & After Comparison")
