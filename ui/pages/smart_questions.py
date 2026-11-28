"""Step 6: Smart Information Collection page."""

from __future__ import annotations

import streamlit as st

from src.analysis.ats_analyzer import auto_discover_and_enrich_projects, evaluate_ats
from src.analysis.job_matcher import analyze_job_match
from src.analysis.resume_improver import _collect_section_bullets, generate_bullet_rewrites, generate_smart_questions
from src.analysis.role_profiles import build_default_role_jd
from src.github_metrics import fetch_github_repo_metrics, parse_github_repo_url
from src.parsers.resume_parser import detect_missing_links
from src.utils.text_utils import ensure_https_url, is_bullet_line, is_role_or_project_header, strip_bullet_prefix
from ui.state import get_active_model, get_ollama_client, navigate_to


def _sync_question_answer(qid: str, category: str, target_id: str) -> None:
    """Persist typed Smart Question answer immediately so sidebar navigation never loses it."""
    val = str(st.session_state.get(f"sq_page_input_{qid}", "")).strip()
    confirmations = st.session_state.confirmations
    if val:
        confirmations.smart_question_answers[qid] = val
        if category == "metric" and target_id:
            confirmations.metric_inputs[target_id] = val
    else:
        confirmations.smart_question_answers.pop(qid, None)
        if category == "metric" and target_id:
            confirmations.metric_inputs.pop(target_id, None)
    st.session_state.confirmations = confirmations


def _sync_github_url(qid: str) -> None:
    """Persist GitHub Repository URL immediately across widget interactions."""
    url_val = str(st.session_state.get(f"sq_github_input_{qid}", "")).strip()
    confirmations = st.session_state.confirmations
    repo_urls = dict(confirmations.github_repo_urls)
    if url_val:
        repo_urls[qid] = url_val
    else:
        repo_urls.pop(qid, None)
    confirmations.github_repo_urls = repo_urls
    st.session_state.github_repo_urls = repo_urls
    st.session_state.confirmations = confirmations


def _extract_github_for_question(q: object, repo_url: str, confirmations: object) -> dict | None:
    """Fetch verified facts from a public GitHub repo and store them for Step 7."""
    result = fetch_github_repo_metrics(repo_url)
    payload = result.to_dict()
    payload["bullet_ids"] = list(getattr(q, "bullet_ids", []) or ([q.target_id] if q.target_id else []))
    payload["entry_id"] = getattr(q, "entry_id", "")
    payload["entry_title"] = getattr(q, "entry_title", "")

    extracted = dict(confirmations.github_extracted_facts)  # type: ignore[attr-defined]
    extracted[q.id] = payload  # type: ignore[attr-defined]
    confirmations.github_extracted_facts = extracted  # type: ignore[attr-defined]
    st.session_state.github_extracted_facts = extracted
    st.session_state.confirmations = confirmations
    return payload


def _resolve_project_bullet_ids(resume: object, project_title: str) -> list[str]:
    """Find BulletRewrite IDs (e.g., ['b2', 'b3']) belonging to a specific project title."""
    section_bullets = _collect_section_bullets(resume)  # type: ignore[arg-type]
    bullet_id_by_text = {b["text"].lower(): b["id"] for b in section_bullets if b["section"] == "Projects"}
    projects_lines = getattr(resume, "sections", {}).get("projects", [])
    target_low = project_title.strip().lower()
    in_target = False
    matched_ids: list[str] = []

    for raw_ln in projects_lines:
        ln = raw_ln.strip()
        if not ln:
            continue
        if is_role_or_project_header(ln) and not is_bullet_line(ln):
            hdr = strip_bullet_prefix(ln).lower()
            if target_low in hdr or hdr in target_low:
                in_target = True
            elif in_target:
                break
            continue
        if in_target or not any(is_role_or_project_header(x) for x in projects_lines):
            cleaned = strip_bullet_prefix(ln).lower()
            if (in_target or target_low[:30] in cleaned) and cleaned in bullet_id_by_text:
                matched_ids.append(bullet_id_by_text[cleaned])
    return matched_ids


def _auto_extract_missing_github_facts(
    questions: list,
    sq_answers: dict[str, str],
    github_urls: dict[str, str],
    confirmations: object,
    resume: object | None = None,
) -> None:
    """If a user left metric numbers blank and gave a GitHub repo link, extract verified facts."""
    for q in questions:
        if not getattr(q, "allow_github", False):
            continue
        has_manual_numbers = bool((sq_answers.get(q.id) or "").strip())
        if has_manual_numbers:
            continue
        url = (github_urls.get(q.id) or "").strip()
        if not url or not parse_github_repo_url(url):
            continue
        existing = (confirmations.github_extracted_facts or {}).get(q.id)  # type: ignore[attr-defined]
        if existing and existing.get("repo_url") == ensure_https_url(url) and not existing.get("error"):
            continue
        _extract_github_for_question(q, url, confirmations)

    # Also auto-extract verified GitHub facts for any project URL entered in the Missing Links card.
    proj_inputs = dict(getattr(confirmations, "project_link_inputs", {}) or {})
    for proj_title, raw_url in proj_inputs.items():
        norm_url = ensure_https_url(raw_url)
        if not norm_url or not parse_github_repo_url(norm_url):
            continue
        # Skip if already extracted for this repo or if a matching metric question already has manual numbers.
        matched_q = next(
            (
                q for q in questions
                if getattr(q, "entry_title", "").strip().lower()
                and (
                    proj_title.strip().lower() in q.entry_title.strip().lower()
                    or q.entry_title.strip().lower() in proj_title.strip().lower()
                )
            ),
            None,
        )
        if matched_q and (sq_answers.get(matched_q.id) or "").strip():
            continue
        key = matched_q.id if matched_q else f"proj_link_{proj_title}"
        existing = (confirmations.github_extracted_facts or {}).get(key)  # type: ignore[attr-defined]
        if existing and existing.get("repo_url") == norm_url and not existing.get("error"):
            continue
        bullet_ids = (
            list(getattr(matched_q, "bullet_ids", []) or ([matched_q.target_id] if matched_q.target_id else []))
            if matched_q
            else (_resolve_project_bullet_ids(resume, proj_title) if resume is not None else [])
        )
        result = fetch_github_repo_metrics(norm_url)
        payload = result.to_dict()
        payload["bullet_ids"] = bullet_ids
        payload["entry_id"] = getattr(matched_q, "entry_id", "") if matched_q else ""
        payload["entry_title"] = proj_title
        extracted = dict(confirmations.github_extracted_facts)  # type: ignore[attr-defined]
        extracted[key] = payload
        confirmations.github_extracted_facts = extracted  # type: ignore[attr-defined]
        st.session_state.github_extracted_facts = extracted
        st.session_state.confirmations = confirmations


def _save_smart_answers(
    sq_answers: dict[str, str],
    confirmations: object,
    github_urls: dict[str, str] | None = None,
) -> None:
    """Persist smart question answers and clear downstream generated drafts."""
    confirmations.smart_question_answers = dict(sq_answers)  # type: ignore[attr-defined]
    if github_urls is not None:
        confirmations.github_repo_urls = dict(github_urls)  # type: ignore[attr-defined]
        st.session_state.github_repo_urls = dict(github_urls)
    st.session_state.confirmations = confirmations
    st.session_state.bullet_rewrites = None
    st.session_state.generated_summary = ""
    st.session_state.optimized_content = None
    st.session_state.optimized_content_sig = None
    st.session_state.optimized_docx_bytes = None
    st.session_state.optimized_pdf_bytes = None
    st.session_state.optimization_comparison = None


def render_smart_questions() -> None:
    """Collect only relevant, truthful missing details from the user before optimization."""
    st.header("6. Smart Information Collection")
    st.write(
        "Answer only what genuinely applies to your experience. "
        "Leave any question blank to skip—nothing is ever fabricated."
    )

    target_role = (st.session_state.get("target_job_role") or "").strip()
    resume = st.session_state.parsed_resume
    user_jd = st.session_state.parsed_jd

    if not target_role or resume is None:
        st.warning("Please complete **2. Target Job Role** and **3. Upload Resume** first.")
        col_r, col_u = st.columns(2)
        with col_r:
            if st.button("Go to 2. Target Job Role →", use_container_width=True):
                navigate_to("Target Job Role")
        with col_u:
            if st.button("Go to 3. Upload Resume →", use_container_width=True):
                navigate_to("Upload Resume")
        return

    is_jd_mode = user_jd is not None and user_jd.extraction_method != "default_role"
    effective_jd = user_jd if is_jd_mode else build_default_role_jd(target_role)

    if st.session_state.ats_audit is None:
        st.session_state.ats_audit = evaluate_ats(resume, target_role=target_role, jd=effective_jd)
    st.session_state.missing_metric_entries = list(st.session_state.ats_audit.missing_metric_entries)
    if st.session_state.job_match is None:
        st.session_state.job_match = analyze_job_match(resume, effective_jd)

    confirmations = st.session_state.confirmations
    if st.session_state.get("discovered_projects") is None:
        discovered = auto_discover_and_enrich_projects(
            resume,
            missing_entries=st.session_state.missing_metric_entries,
            confirmations=confirmations,
            fetch_metrics=True,
        )
        st.session_state.discovered_projects = discovered
        st.session_state.github_extracted_facts = dict(confirmations.github_extracted_facts)
        st.session_state.github_repo_urls = dict(confirmations.github_repo_urls)
        st.session_state.confirmations = confirmations

    if st.session_state.bullet_rewrites is None:
        missing_skill_names = [s.skill for s in st.session_state.job_match.missing_skills]
        active_model = get_active_model()
        client = get_ollama_client() if active_model else None
        st.session_state.bullet_rewrites = generate_bullet_rewrites(
            resume,
            jd=effective_jd,
            missing_skills=missing_skill_names,
            ollama_client=client,
            model=active_model,
            confirmations=st.session_state.confirmations,
        )

    if st.button("Refresh Questions", key="sq_refresh_btn") or st.session_state.smart_questions is None:
        st.session_state.smart_questions = generate_smart_questions(
            resume=resume,
            jd=effective_jd,
            ats_audit=st.session_state.ats_audit,
            job_match=st.session_state.job_match,
            rewrites=st.session_state.bullet_rewrites,
            missing_metric_entries=st.session_state.missing_metric_entries,
        )

    questions = st.session_state.smart_questions or []
    confirmations = st.session_state.confirmations
    sq_answers = dict(confirmations.smart_question_answers)
    github_urls = dict(confirmations.github_repo_urls)

    missing_links = detect_missing_links(resume, discovered_projects=st.session_state.get("discovered_projects"))
    st.session_state.missing_links = missing_links
    if missing_links["has_any_missing"]:
        with st.container(border=True):
            st.markdown("### 🔗 Missing Profile & Project Links (Optional)")
            st.caption(
                "Add any links missing from your uploaded resume. All fields are optional; "
                "GitHub project URLs automatically feed quantified metrics into Step 7."
            )
            if missing_links["missing_linkedin"]:
                li_val = st.text_input(
                    "LinkedIn Profile URL",
                    value=confirmations.profile_linkedin_url,
                    placeholder="https://linkedin.com/in/your-name",
                    key="sq_missing_linkedin_input",
                ).strip()
                confirmations.profile_linkedin_url = ensure_https_url(li_val) if li_val else ""

            if missing_links["missing_github_profile"]:
                gh_prof_val = st.text_input(
                    "GitHub Profile URL",
                    value=confirmations.profile_github_url,
                    placeholder="https://github.com/your-username",
                    key="sq_missing_github_profile_input",
                ).strip()
                confirmations.profile_github_url = ensure_https_url(gh_prof_val) if gh_prof_val else ""

            proj_links_in = dict(confirmations.project_link_inputs)
            for idx, proj_title in enumerate(missing_links["projects_missing_links"]):  # type: ignore[arg-type]
                proj_val = st.text_input(
                    f"Project Link for '{proj_title}' (GitHub or Live Demo)",
                    value=proj_links_in.get(proj_title, ""),
                    placeholder="https://github.com/username/repo",
                    key=f"sq_missing_proj_link_{idx}",
                ).strip()
                if proj_val:
                    norm_proj = ensure_https_url(proj_val)
                    proj_links_in[proj_title] = norm_proj
                    # Sync to any matching project metric question's GitHub URL slot
                    for q in questions:
                        if getattr(q, "allow_github", False) and (
                            proj_title.lower() in getattr(q, "entry_title", "").lower()
                            or getattr(q, "entry_title", "").lower() in proj_title.lower()
                        ):
                            if not github_urls.get(q.id):
                                github_urls[q.id] = norm_proj
                else:
                    proj_links_in.pop(proj_title, None)
            confirmations.project_link_inputs = proj_links_in
            st.session_state.confirmations = confirmations

    discovered_projects = list(st.session_state.get("discovered_projects") or [])
    projects_missing_purpose = [
        p for p in discovered_projects
        if not p.get("has_problem_in_bullets") and not (p.get("readme_purpose") or "").strip()
    ]
    if projects_missing_purpose:
        with st.container(border=True):
            st.markdown("### 🎯 Project Purpose & Problem Solved")
            st.caption(
                "Add a concise problem or business goal solved for any project below so Step 7 "
                "can combine it with your verified GitHub metrics into crisp ATS bullets (optional)."
            )
            purposes_in = dict(getattr(confirmations, "project_purposes", {}) or {})
            for idx, proj in enumerate(projects_missing_purpose):
                proj_title = str(proj.get("title") or f"Project {idx + 1}").strip()
                entered_p = st.text_input(
                    f"What problem or goal did '{proj_title}' solve? (Optional)",
                    value=purposes_in.get(proj_title, str(proj.get("purpose") or "")),
                    placeholder="e.g., Uncovered regional profit leaks across retail categories",
                    key=f"sq_proj_purpose_{idx}",
                ).strip()
                if entered_p:
                    purposes_in[proj_title] = entered_p
                    proj["purpose"] = entered_p
                else:
                    purposes_in.pop(proj_title, None)
                    proj["purpose"] = ""
            confirmations.project_purposes = purposes_in
            st.session_state.discovered_projects = discovered_projects
            st.session_state.confirmations = confirmations

    if questions:
        for q in questions:
            with st.container(border=True):
                st.markdown(f"**[{q.category.upper()}]** {q.question}")
                ans = st.text_input(
                    q.hint or "Optional factual answer",
                    value=sq_answers.get(q.id, ""),
                    placeholder=q.hint,
                    key=f"sq_page_input_{q.id}",
                    on_change=_sync_question_answer,
                    args=(q.id, q.category, q.target_id),
                )
                cleaned = ans.strip()
                if cleaned:
                    sq_answers[q.id] = cleaned
                    if q.category == "metric" and q.target_id:
                        confirmations.metric_inputs[q.target_id] = cleaned
                else:
                    sq_answers.pop(q.id, None)
                    if q.category == "metric" and q.target_id:
                        confirmations.metric_inputs.pop(q.target_id, None)

                if getattr(q, "allow_github", False):
                    default_gh = github_urls.get(q.id, q.default_github_url)
                    gh_col1, gh_col2 = st.columns([3, 1.1])
                    with gh_col1:
                        gh_input = st.text_input(
                            "GitHub Repository URL (if you don't have metrics handy)",
                            value=default_gh,
                            placeholder="https://github.com/username/repository",
                            key=f"sq_github_input_{q.id}",
                            on_change=_sync_github_url,
                            args=(q.id,),
                        ).strip()
                    with gh_col2:
                        st.markdown("<div style='height: 1.75rem;'></div>", unsafe_allow_html=True)
                        extract_clicked = st.button(
                            "Extract Facts from GitHub",
                            key=f"sq_github_btn_{q.id}",
                            use_container_width=True,
                        )

                    if gh_input:
                        github_urls[q.id] = gh_input
                    else:
                        github_urls.pop(q.id, None)

                    if extract_clicked:
                        if cleaned:
                            st.info("Using your entered numbers above (clear them if you want GitHub facts instead).")
                        elif not gh_input:
                            st.warning("Enter a public GitHub repository URL first.")
                        else:
                            with st.spinner("Reading public GitHub repository metadata, README, and code/data files..."):
                                payload = _extract_github_for_question(q, gh_input, confirmations)
                            if payload and payload.get("error"):
                                st.warning(payload["error"])
                            elif payload and payload.get("verified_facts"):
                                st.success(
                                    "Verified GitHub facts extracted: "
                                    + "; ".join(payload["verified_facts"][:4])
                                )
                            else:
                                st.info("Repository reached, but no explicit row counts, SQL counts, or ML scores were found.")
                    else:
                        existing_payload = (confirmations.github_extracted_facts or {}).get(q.id)
                        if existing_payload and not cleaned:
                            if existing_payload.get("error"):
                                st.caption(f"GitHub note: {existing_payload['error']}")
                            elif existing_payload.get("verified_facts"):
                                st.caption(
                                    "Verified GitHub facts ready for Step 7: "
                                    + "; ".join(existing_payload["verified_facts"][:4])
                                )

        confirmations.smart_question_answers = sq_answers
        confirmations.github_repo_urls = github_urls
        st.session_state.github_repo_urls = github_urls
    else:
        st.success("Your resume already covers key contact links, metrics, and sections!")

    col_back, col1, col2 = st.columns([0.9, 1, 1.4])
    with col_back:
        if st.button("← Back to ATS Analysis", key="sq_back_step5_btn", use_container_width=True):
            _save_smart_answers(sq_answers, confirmations, github_urls)
            navigate_to("ATS Analysis")
    with col1:
        if st.button("Save Answers", key="sq_save_btn", use_container_width=True):
            _auto_extract_missing_github_facts(questions, sq_answers, github_urls, confirmations, resume=resume)
            _save_smart_answers(sq_answers, confirmations, github_urls)
            st.success(f"Saved {len(sq_answers)} factual detail(s).")
    with col2:
        if st.button(
            "Continue to 7. Resume Optimization →",
            key="sq_continue_step7_btn",
            type="primary",
            use_container_width=True,
        ):
            try:
                _auto_extract_missing_github_facts(questions, sq_answers, github_urls, confirmations, resume=resume)
                _save_smart_answers(sq_answers, confirmations, github_urls)
                navigate_to("Resume Optimization")
            except Exception as exc:
                st.error(f"Could not navigate to Step 7 (Resume Optimization): {exc}")
