"""Grammar checks and fact-protected bullet, project, and internship improvements."""

from __future__ import annotations

import re

from src.ai.ollama_client import OllamaClient, OllamaError
from src.ai.prompts import (
    build_bullet_rewrite_prompt,
    build_grammar_check_prompt,
    build_tailored_summary_prompt,
)
from src.analysis.ats_analyzer import scan_missing_metrics
from src.models import (
    ATSAudit,
    BulletRewrite,
    GrammarIssue,
    JobMatchResult,
    KeywordPlacementSuggestion,
    MissingMetricEntry,
    ParsedJobDescription,
    ParsedResume,
    SmartQuestion,
    UserConfirmations,
)
from src.github_metrics import strip_raw_filenames
from src.utils.text_utils import (
    contains_unverified_numbers,
    deduplicate_preserve_order,
    extract_metric_number_tokens,
    extract_numbers_and_metrics,
    has_measurable_metric,
    is_role_or_project_header,
    normalize_metric_number_words,
    normalize_skill,
    skill_in_text,
    strip_bullet_prefix,
)

COMMON_MISSPELLINGS: dict[str, str] = {
    "recieve": "receive",
    "occured": "occurred",
    "seperate": "separate",
    "acheivement": "achievement",
    "managment": "management",
    "experiance": "experience",
    "responsbility": "responsibility",
    "responsibilites": "responsibilities",
    "developement": "development",
    "algoritm": "algorithm",
    "databse": "database",
    "anaylsis": "analysis",
    "programing": "programming",
    "langauge": "language",
    "sucessful": "successful",
    "enviroment": "environment",
    "performace": "performance",
    "optmized": "optimized",
    "teh": "the",
}

WEAK_OPENER_REPLACEMENTS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^(?:was\s+)?responsible\s+for\s+building\s+", re.I), "Built "),
    (re.compile(r"^(?:was\s+)?responsible\s+for\s+developing\s+", re.I), "Developed "),
    (re.compile(r"^(?:was\s+)?responsible\s+for\s+analyzing\s+", re.I), "Analyzed "),
    (re.compile(r"^(?:was\s+)?responsible\s+for\s+managing\s+", re.I), "Managed "),
    (re.compile(r"^(?:was\s+)?responsible\s+for\s+", re.I), "Executed "),
    (re.compile(r"^worked\s+on\s+building\s+", re.I), "Built "),
    (re.compile(r"^worked\s+on\s+developing\s+", re.I), "Developed "),
    (re.compile(r"^worked\s+on\s+creating\s+", re.I), "Created "),
    (re.compile(r"^worked\s+on\s+", re.I), "Developed "),
    (re.compile(r"^helped\s+(?:with|in|to)\s+build(?:ing)?\s+", re.I), "Built "),
    (re.compile(r"^helped\s+(?:with|in|to)\s+analyz(?:e|ing)\s+", re.I), "Analyzed "),
    (re.compile(r"^helped\s+(?:with|in|to)\s+", re.I), "Contributed to "),
    (re.compile(r"^assisted\s+(?:with|in)\s+", re.I), "Supported "),
    (re.compile(r"^duties\s+included\s+", re.I), "Delivered "),
    (re.compile(r"^tasked\s+with\s+", re.I), "Managed "),
]

FILLER_PHRASE_CLEANUPS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bin order to\b", re.I), "to"),
    (re.compile(r"\bwith the help of\b", re.I), "using"),
    (re.compile(r"\bby making use of\b", re.I), "using"),
    (re.compile(r"\bsuccessfully\s+", re.I), ""),
    (re.compile(r"\beffectively\s+", re.I), ""),
    (re.compile(r"\bvarious\s+", re.I), ""),
]


def check_grammar_and_style(
    resume: ParsedResume,
    ollama_client: OllamaClient | None = None,
    model: str | None = None,
) -> list[GrammarIssue]:
    """Detect spelling, grammar, repeated words, and weak phrasing in the resume."""
    issues: list[GrammarIssue] = []
    seen_snippets: set[str] = set()

    for line in resume.lines:
        lowered = line.lower()

        # 1. Common spelling errors
        for wrong, right in COMMON_MISSPELLINGS.items():
            if re.search(rf"\b{re.escape(wrong)}\b", lowered):
                fixed = re.sub(rf"\b{re.escape(wrong)}\b", right, line, flags=re.I)
                key = f"spell:{line.lower()}"
                if key not in seen_snippets:
                    seen_snippets.add(key)
                    issues.append(
                        GrammarIssue(
                            original_text=line,
                            issue_type="Spelling",
                            explanation=f"Possible misspelling '{wrong}' -> '{right}'.",
                            suggested_fix=fixed,
                            source="rule",
                        )
                    )

        # 2. Repeated consecutive words ("the the")
        repeat_match = re.search(r"\b([A-Za-z]+)\s+\1\b", line, re.I)
        if repeat_match:
            word = repeat_match.group(1)
            fixed = re.sub(r"\b([A-Za-z]+)\s+\1\b", r"\1", line, flags=re.I)
            key = f"repeat:{line.lower()}"
            if key not in seen_snippets:
                seen_snippets.add(key)
                issues.append(
                    GrammarIssue(
                        original_text=line,
                        issue_type="Grammar",
                        explanation=f"Repeated word '{word}'.",
                        suggested_fix=fixed,
                        source="rule",
                    )
                )

        # 3. Weak passive openers or first-person pronouns in bullets
        stripped = strip_bullet_prefix(line)
        for pattern, replacement in WEAK_OPENER_REPLACEMENTS:
            if pattern.match(stripped):
                fixed = pattern.sub(replacement, stripped, count=1)
                key = f"weak:{stripped.lower()}"
                if key not in seen_snippets:
                    seen_snippets.add(key)
                    issues.append(
                        GrammarIssue(
                            original_text=stripped,
                            issue_type="Clarity",
                            explanation="Passive opener weakens impact; lead with a direct action verb.",
                            suggested_fix=fixed,
                            source="rule",
                        )
                    )
                break

        if re.search(r"\b(?:I|my|me)\b", stripped):
            fixed = re.sub(r"^\s*(?:I\s+)", "", stripped).strip()
            key = f"pronoun:{stripped.lower()}"
            if key not in seen_snippets:
                seen_snippets.add(key)
                issues.append(
                    GrammarIssue(
                        original_text=stripped,
                        issue_type="Clarity",
                        explanation="Avoid first-person pronouns ('I', 'my', 'me') in resume statements.",
                        suggested_fix=fixed[0].upper() + fixed[1:] if fixed else stripped,
                        source="rule",
                    )
                )

    # Optional local Ollama grammar pass
    if ollama_client and model:
        sys_prompt, user_prompt = build_grammar_check_prompt(resume.cleaned_text)
        try:
            data = ollama_client.chat_json(model=model, system_prompt=sys_prompt, user_prompt=user_prompt)
            for item in data.get("issues", []) or []:
                if not isinstance(item, dict):
                    continue
                orig = str(item.get("original_text", "")).strip()
                fix = str(item.get("suggested_fix", "")).strip()
                if not orig or not fix or orig.lower() == fix.lower():
                    continue
                # Verify original snippet actually appears in resume so model cannot invent issues.
                if orig.lower() not in resume.cleaned_text.lower():
                    continue
                # Ensure grammar fix does not inject fabricated numbers.
                if contains_unverified_numbers(orig, fix):
                    continue
                key = f"ai:{orig.lower()}"
                if key not in seen_snippets:
                    seen_snippets.add(key)
                    issues.append(
                        GrammarIssue(
                            original_text=orig,
                            issue_type=str(item.get("issue_type", "Clarity")).strip() or "Clarity",
                            explanation=str(item.get("explanation", "")).strip(),
                            suggested_fix=fix,
                            source="ollama",
                        )
                    )
        except OllamaError:
            pass

    return issues


def _collect_section_bullets(resume: ParsedResume) -> list[dict[str, str]]:
    """Collect bullets tagged by section (Experience, Internships, Projects, General)."""
    target_sections = (
        ("experience", "Experience"),
        ("internships", "Internships"),
        ("projects", "Projects"),
    )
    collected: list[dict[str, str]] = []
    seen: set[str] = set()
    idx = 1

    for sec_key, label in target_sections:
        for line in resume.sections.get(sec_key, []):
            cleaned = strip_bullet_prefix(line)
            if len(cleaned.split()) < 5:
                continue
            # Never treat company/job-title/date/project header lines as bullets to rewrite.
            if is_role_or_project_header(line):
                continue
            low = cleaned.lower()
            if low in seen:
                continue
            seen.add(low)
            collected.append({"id": f"b{idx}", "section": label, "text": cleaned})
            idx += 1

    # Fallback to general parsed bullets if section headings weren't standard.
    if not collected:
        for bullet in resume.bullets:
            cleaned = strip_bullet_prefix(bullet)
            low = cleaned.lower()
            if len(cleaned.split()) >= 5 and low not in seen:
                seen.add(low)
                collected.append({"id": f"b{idx}", "section": "General", "text": cleaned})
                idx += 1

    return collected[:12]


def _rule_based_bullet_improve(text: str) -> tuple[str, str]:
    """Deterministic bullet improvement when Ollama is offline or skipped."""
    improved = strip_bullet_prefix(text)
    rationale_parts: list[str] = []

    for wrong, right in COMMON_MISSPELLINGS.items():
        if re.search(rf"\b{re.escape(wrong)}\b", improved, re.I):
            improved = re.sub(rf"\b{re.escape(wrong)}\b", right, improved, flags=re.I)
            rationale_parts.append(f"fixed spelling ('{wrong}' -> '{right}')")

    for pattern, replacement in WEAK_OPENER_REPLACEMENTS:
        if pattern.match(improved):
            improved = pattern.sub(replacement, improved, count=1)
            rationale_parts.append("replaced passive opener with a direct action verb")
            break

    if re.search(r"^\s*I\s+", improved):
        improved = re.sub(r"^\s*I\s+", "", improved).strip()
        rationale_parts.append("removed first-person pronoun")

    for filler_re, replacement in FILLER_PHRASE_CLEANUPS:
        if filler_re.search(improved):
            improved = filler_re.sub(replacement, improved)
            if "trimmed filler wording for conciseness" not in rationale_parts:
                rationale_parts.append("trimmed filler wording for conciseness")

    improved = re.sub(r"\s{2,}", " ", improved).strip()
    if improved and improved[0].islower():
        improved = improved[0].upper() + improved[1:]
    if improved and not improved.endswith("."):
        improved = improved + "."

    rationale = (
        "; ".join(rationale_parts).capitalize() + "."
        if rationale_parts
        else "Standardized capitalization and punctuation while preserving exact facts."
    )
    return improved, rationale


def _resolve_verified_metric_for_bullet(
    bullet_id: str,
    confirmations: UserConfirmations | None,
    used_metrics: set[str] | None = None,
) -> tuple[str, str]:
    """Return (metric_text, github_source_url) preferring user numbers and enforcing 1 metric per bullet."""
    if confirmations is None:
        return "", ""

    used = used_metrics if used_metrics is not None else set()

    user_metric = strip_raw_filenames(
        confirmations.metric_inputs.get(bullet_id)
        or confirmations.smart_question_answers.get(f"sq_metric_{bullet_id}")
        or ""
    ).strip()
    if user_metric:
        used.add(user_metric.lower())
        return user_metric, ""

    for key, payload in (confirmations.github_extracted_facts or {}).items():
        if not isinstance(payload, dict):
            continue
        bullet_ids = list(payload.get("bullet_ids") or [])
        if key == bullet_id or key == f"sq_metric_{bullet_id}" or bullet_id in bullet_ids:
            raw_facts = [
                strip_raw_filenames(str(f))
                for f in (payload.get("verified_facts") or [])
                if strip_raw_filenames(str(f))
            ]
            summary = strip_raw_filenames(str(payload.get("summary_metric") or ""))
            repo_url = str(payload.get("repo_url") or "").strip()

            candidates = raw_facts if raw_facts else ([summary] if summary else [])
            unused = [f for f in candidates if f.lower() not in used]
            if not unused:
                return "", ""

            # Assign at most ONE distinct verified fact per bullet (1:1 mapping, zero duplicates).
            if bullet_id in bullet_ids and len(bullet_ids) > 1:
                idx = bullet_ids.index(bullet_id)
                chosen = raw_facts[idx] if idx < len(raw_facts) and raw_facts[idx].lower() not in used else unused[0]
            else:
                chosen = unused[0]

            if chosen:
                used.add(chosen.lower())
                return chosen, repo_url
    return "", ""


def _enforce_project_repo_metrics(
    rewrites: list[BulletRewrite],
    confirmations: UserConfirmations | None,
) -> None:
    """Post-LLM guarantee: ensure every verified metric in project repo_metrics appears in its bullets."""
    if not confirmations or not confirmations.github_extracted_facts:
        return

    rw_by_id = {rw.id: rw for rw in rewrites}
    for payload in confirmations.github_extracted_facts.values():
        if not isinstance(payload, dict) or payload.get("error"):
            continue
        b_ids = [bid for bid in (payload.get("bullet_ids") or []) if bid in rw_by_id]
        if not b_ids:
            continue
        # Respect explicit user-entered numbers when provided for all bullets of this project.
        if all(
            (confirmations.metric_inputs.get(bid) or confirmations.smart_question_answers.get(f"sq_metric_{bid}") or "").strip()
            for bid in b_ids
        ):
            continue

        repo_metrics = [
            strip_raw_filenames(str(m))
            for m in (payload.get("repo_metrics") or payload.get("verified_facts") or [])
            if strip_raw_filenames(str(m))
        ]
        if not repo_metrics:
            continue
        repo_url = str(payload.get("repo_url") or "").strip()

        # Combine adjacent row + column tokens (e.g., "1,173 records" + "9 columns" -> "1,173 records across 9 columns")
        # when checking/injecting into bullets so phrasing stays concise and natural.
        combined_metrics: list[str] = []
        i = 0
        while i < len(repo_metrics):
            curr = repo_metrics[i]
            if (
                i + 1 < len(repo_metrics)
                and any(u in curr.lower() for u in ("row", "record", "order", "customer"))
                and "column" in repo_metrics[i + 1].lower()
            ):
                combined_metrics.append(f"{curr} across {repo_metrics[i + 1]}")
                i += 2
            else:
                combined_metrics.append(curr)
                i += 1

        proj_rws = [rw_by_id[bid] for bid in b_ids]
        missing_for_proj: list[str] = []
        for metric in combined_metrics:
            m_nums = extract_metric_number_tokens(metric)
            already_present = any(
                normalize_metric_number_words(metric).lower() in normalize_metric_number_words(rw.improved).lower()
                or (m_nums and m_nums.issubset(extract_metric_number_tokens(rw.improved)))
                for rw in proj_rws
            )
            if not already_present:
                missing_for_proj.append(metric)

        if not missing_for_proj:
            continue

        # Distribute missing metrics one-per-bullet first; if more metrics remain than unquantified bullets,
        # combine cleanly with commas on the target bullet rather than chaining repeated prepositions.
        unquantified_rws = [
            rw for rw in proj_rws
            if not has_measurable_metric(rw.improved) and not extract_metric_number_tokens(rw.improved)
        ]
        for idx_m, metric in enumerate(missing_for_proj):
            if idx_m < len(unquantified_rws):
                target_rw = unquantified_rws[idx_m]
                target_rw.improved = apply_verified_metric_to_bullet(target_rw.improved, metric)
            else:
                target_rw = unquantified_rws[0] if unquantified_rws else proj_rws[0]
                if not has_measurable_metric(target_rw.improved):
                    target_rw.improved = apply_verified_metric_to_bullet(target_rw.improved, metric)
                else:
                    target_rw.improved = f"{target_rw.improved.rstrip('.')}, with {metric}."
            target_rw.accepted = True
            if repo_url and not target_rw.github_metric_source:
                target_rw.github_metric_source = repo_url
            if "GitHub" not in target_rw.rationale and repo_url:
                target_rw.rationale = f"{target_rw.rationale.rstrip('.')} Verified from GitHub ({repo_url})."


def _build_project_context_by_bullet(
    resume: ParsedResume,
    confirmations: UserConfirmations | None,
    resolved_by_id: dict[str, tuple[str, str]],
) -> dict[str, dict]:
    """Map each project bullet ID to its verified repo_metrics and concise business purpose."""
    context_by_id: dict[str, dict] = {}
    if confirmations is None:
        return context_by_id

    for payload in (confirmations.github_extracted_facts or {}).values():
        if not isinstance(payload, dict) or payload.get("error"):
            continue
        purpose = str(payload.get("purpose") or "").strip()
        metrics_list = [
            strip_raw_filenames(str(m))
            for m in (payload.get("repo_metrics") or payload.get("verified_facts") or [])
            if strip_raw_filenames(str(m))
        ]
        for bid in payload.get("bullet_ids") or []:
            ctx = context_by_id.setdefault(bid, {"purpose": "", "repo_metrics": []})
            if purpose and not ctx["purpose"]:
                ctx["purpose"] = purpose
            if metrics_list and not ctx["repo_metrics"]:
                ctx["repo_metrics"] = list(metrics_list)

    user_purposes = dict(getattr(confirmations, "project_purposes", {}) or {})
    if user_purposes:
        section_bullets = _collect_section_bullets(resume)
        bid_by_text = {b["text"].lower(): b["id"] for b in section_bullets if b["section"] == "Projects"}
        cur_header = ""
        for raw_ln in resume.sections.get("projects", []):
            ln = raw_ln.strip()
            if not ln:
                continue
            if is_role_or_project_header(ln):
                cur_header = strip_bullet_prefix(ln).lower()
                continue
            cleaned = strip_bullet_prefix(ln).lower()
            bid = bid_by_text.get(cleaned)
            if not bid:
                continue
            for p_title, p_text in user_purposes.items():
                cleaned_p = str(p_text or "").strip()
                if cleaned_p and (p_title.lower() in cur_header or cur_header in p_title.lower() or not cur_header):
                    ctx = context_by_id.setdefault(bid, {"purpose": "", "repo_metrics": []})
                    ctx["purpose"] = cleaned_p
                    break

    for bid, (assigned_metric, _) in resolved_by_id.items():
        if assigned_metric:
            ctx = context_by_id.setdefault(bid, {"purpose": "", "repo_metrics": []})
            if not ctx["repo_metrics"]:
                ctx["repo_metrics"] = [assigned_metric]

    return context_by_id


def _concise_purpose_clause(purpose: str) -> str:
    """Convert a sentence like 'Uncovered regional profit leaks...' into a tight infinitive/goal clause."""
    raw = re.sub(r"\s+", " ", (purpose or "").strip()).rstrip(".,;:")
    if not raw:
        return ""
    raw = re.sub(
        r"^(?:this\s+project\s+|businesses\s+need\s+(?:a\s+clear\s+understanding\s+of|to)\s+|designed\s+to\s+|built\s+to\s+|aims?\s+to\s+|to\s+)",
        "",
        raw,
        flags=re.I,
    ).strip()
    words = raw.split()
    if len(words) > 8:
        words = words[:8]
    phrase = " ".join(words).rstrip(".,;:")
    if not phrase:
        return ""
    first = phrase.split()[0].lower()
    verb_map = {
        "uncovered": "uncover",
        "identified": "identify",
        "tracked": "track",
        "improved": "improve",
        "reduced": "reduce",
        "automated": "automate",
        "analyzed": "analyze",
        "predicted": "predict",
        "recommended": "recommend",
        "streamlined": "streamline",
        "monitored": "monitor",
        "evaluated": "evaluate",
        "optimized": "optimize",
    }
    if first in verb_map:
        rest = " ".join(phrase.split()[1:])
        return f"to {verb_map[first]} {rest}".strip()
    if first in {"uncover", "identify", "track", "improve", "reduce", "automate", "analyze", "predict", "recommend", "streamline", "monitor", "evaluate", "optimize"}:
        return f"to {phrase}".strip()
    if first in {"regional", "sales", "profit", "customer", "retail", "revenue", "better"}:
        return f"for {phrase[0].lower() + phrase[1:]}".strip()
    return f"for {phrase[0].lower() + phrase[1:]}".strip()


def _weave_purpose_into_bullet(bullet_text: str, purpose: str) -> str:
    """Insert a concise purpose clause into a rule-based bullet that lacks one, keeping word count crisp."""
    base = (bullet_text or "").strip()
    if not base or not purpose:
        return base
    # Do not clutter bullets that already explain purpose/problem ("to uncover...", "to identify...", "for ...")
    if re.search(
        r"\b(?:to\s+(?:identify|uncover|detect|predict|recommend|improve|reduce|track|monitor|automate|streamline|prevent|evaluate|optimize|enable|support)|for\s+(?:decision|profit|revenue|retention|forecasting|segmentation|insights))\b",
        base,
        re.I,
    ):
        return base
    clause = _concise_purpose_clause(purpose)
    if not clause:
        return base
    base_no_dot = base.rstrip(".")
    combined = f"{base_no_dot} {clause}."
    if len(combined.split()) <= 26:
        return combined
    return base


def generate_bullet_rewrites(
    resume: ParsedResume,
    jd: ParsedJobDescription | None = None,
    missing_skills: list[str] | None = None,
    ollama_client: OllamaClient | None = None,
    model: str | None = None,
    confirmations: UserConfirmations | None = None,
) -> list[BulletRewrite]:
    """Generate fact-protected rewrites for experience, project, and internship bullets."""
    raw_bullets = _collect_section_bullets(resume)
    if not raw_bullets:
        return []

    used_metrics: set[str] = set()
    resolved_by_id: dict[str, tuple[str, str]] = {}
    for b in raw_bullets:
        bid = b["id"]
        if has_measurable_metric(b["text"]):
            resolved_by_id[bid] = ("", "")
        else:
            resolved_by_id[bid] = _resolve_verified_metric_for_bullet(bid, confirmations, used_metrics)

    project_context_by_id = _build_project_context_by_bullet(resume, confirmations, resolved_by_id)

    ai_by_id: dict[str, dict] = {}
    if ollama_client and model:
        payload_bullets = [
            {"id": b["id"], "section": b["section"], "original": b["text"]}
            for b in raw_bullets
        ]
        target_keywords = jd.keywords if jd else []
        job_title = jd.job_title if jd else ""
        metrics_for_prompt = {
            bid: m_text for bid, (m_text, _) in resolved_by_id.items() if m_text
        }
        sys_prompt, user_prompt = build_bullet_rewrite_prompt(
            bullets=payload_bullets,
            job_title=job_title,
            target_keywords=target_keywords,
            verified_metrics_by_id=metrics_for_prompt,
            project_context_by_id=project_context_by_id,
        )
        try:
            response = ollama_client.chat_json(
                model=model,
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
            )
            for item in response.get("rewrites", []) or []:
                if isinstance(item, dict) and item.get("id"):
                    ai_by_id[str(item["id"])] = item
        except OllamaError:
            ai_by_id = {}

    unverified_missing = missing_skills or []
    rewrites: list[BulletRewrite] = []

    for b in raw_bullets:
        bid = b["id"]
        orig = b["text"]
        orig_has_metric = has_measurable_metric(orig)
        verified_metric, github_source = resolved_by_id.get(bid, ("", ""))
        ctx = project_context_by_id.get(bid) or {}
        proj_purpose = str(ctx.get("purpose") or "").strip()
        proj_repo_metrics = " ".join(ctx.get("repo_metrics") or [])
        fact_warnings: list[str] = []

        ai_item = ai_by_id.get(bid)
        if ai_item and str(ai_item.get("improved", "")).strip():
            improved = strip_raw_filenames(strip_bullet_prefix(str(ai_item["improved"]).strip()))
            rationale = str(ai_item.get("rationale", "Improved clarity and action verb.")).strip()
            needs_metric = bool(ai_item.get("needs_metric_confirmation", False)) or (not orig_has_metric)
            metric_prompt = str(ai_item.get("metric_prompt", "")).strip()
        else:
            improved, rationale = _rule_based_bullet_improve(orig)
            if proj_purpose:
                with_purpose = _weave_purpose_into_bullet(improved, proj_purpose)
                if with_purpose != improved:
                    improved = with_purpose
                    rationale = f"{rationale.rstrip('.')} Added project purpose."
            needs_metric = not orig_has_metric
            metric_prompt = ""

        # HONESTY GUARD 1: Catch any numeric claim invented by the model.
        allowed_numeric_source = f"{orig} {verified_metric} {proj_repo_metrics}".strip()
        invented_nums = contains_unverified_numbers(allowed_numeric_source, improved)
        if invented_nums:
            fact_warnings.append(
                f"Blocked unverified number(s) {invented_nums} not present in your original bullet; reverted to safe rewrite."
            )
            improved, fallback_rationale = _rule_based_bullet_improve(orig)
            rationale = f"{fallback_rationale} (AI draft contained unverified numbers.)"
            needs_metric = True

        # HONESTY GUARD 2: Catch unconfirmed missing JD skills injected into the rewrite.
        injected_skills = [
            sk for sk in unverified_missing
            if skill_in_text(sk, improved.lower())[0] and not skill_in_text(sk, orig.lower())[0]
        ]
        if injected_skills:
            fact_warnings.append(
                f"AI draft introduced unconfirmed missing skill(s): {', '.join(injected_skills)}. Reverted to factual wording."
            )
            improved, _ = _rule_based_bullet_improve(orig)

        if verified_metric and not orig_has_metric:
            improved = apply_verified_metric_to_bullet(improved, verified_metric)
            if github_source:
                rationale = f"{rationale.rstrip('.')} Enriched with verified facts from GitHub ({github_source})."
            else:
                rationale = f"{rationale.rstrip('.')} Enriched with user-verified metric."

        if needs_metric and not metric_prompt:
            metric_prompt = (
                "Optional: add a verified metric you personally observed "
                "(e.g., dataset rows processed, % speedup, users served, or hours saved)."
            )

        rewrites.append(
            BulletRewrite(
                id=bid,
                section=b["section"],
                original=orig,
                improved=improved,
                rationale=rationale,
                needs_metric_confirmation=needs_metric,
                metric_prompt=metric_prompt if needs_metric else "",
                user_metric_value=verified_metric if not github_source else "",
                github_metric_source=github_source,
                accepted=bool(
                    not fact_warnings
                    and (improved.strip().lower() != orig.strip().lower() or bool(verified_metric))
                ),
                fact_warning=" ".join(fact_warnings),
            )
        )

    _enforce_project_repo_metrics(rewrites, confirmations)
    for rw in rewrites:
        rw.improved = _dedupe_bullet_metrics(rw.improved)
    return rewrites


_LATEX_DOLLAR_NUM_RE = re.compile(r"\$([0-9][0-9.,/%a-zA-Z\s:-]{0,24})\$")


def clean_summary_text(text: str) -> str:
    """Enforce crisp third-person resume prose and strip stray LaTeX '$' markers around GPAs/numbers."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return ""

    # Strip raw LaTeX math delimiters around numbers/GPAs like "$8.20/10$" -> "8.20/10"
    cleaned = _LATEX_DOLLAR_NUM_RE.sub(lambda m: m.group(1).strip(), cleaned)

    # Convert common first-person phrasing into clean third-person ATS prose
    replacements = (
        (r",?\s*\bwhere\s+I\s+([a-z]+)ed\b", lambda m: f", {m.group(1).lower()}ing"),
        (r",?\s*\bwhere\s+I\s+worked\s+on\b", ", focusing on"),
        (r",?\s*\bwhere\s+I\s+built\b", ", building"),
        (r",?\s*\bwhere\s+I\s+developed\b", ", developing"),
        (r",?\s*\bwhere\s+I\b", ", applying"),
        (r"\bI\s+have\s+hands-on\s+experience\b", "Brings hands-on experience"),
        (r"\bI\s+am\s+a\s+", ""),
        (r"\bI\s+am\s+an\s+", ""),
        (r"\bI\s+am\s+", ""),
        (r"\bI\s+bring\b", "Brings"),
        (r"\bmy\s+", ""),
        (r"\bI\s+", ""),
    )
    for pat, repl in replacements:
        cleaned = re.sub(pat, repl, cleaned, flags=re.I)

    cleaned = re.sub(r"\s+([,.;:])", r"\1", cleaned)
    cleaned = re.sub(r",\s*,", ",", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    if cleaned and cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    if cleaned and not cleaned.endswith((".", "!", "?")):
        cleaned += "."
    return cleaned


def inject_target_role_in_first_sentence(summary: str, target_role: str) -> str:
    """Mirror exact Target Job Role naturally into the first sentence of the Professional Summary."""
    text = clean_summary_text(summary)
    role = re.sub(r"\s+", " ", (target_role or "").strip())
    if not text or not role:
        return text

    sentences = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)
    first_sent = sentences[0]
    rest = sentences[1] if len(sentences) > 1 else ""
    if re.search(rf"\b{re.escape(role)}\b", first_sent, re.I):
        return text

    first_no_dot = first_sent.rstrip(".!?")
    # Preserve acronyms like MCA/AI/SQL instead of lowercasing their initial letter
    tail_lowered = (
        first_no_dot[0].lower() + first_no_dot[1:]
        if len(first_no_dot) > 1 and first_no_dot[1].islower()
        else first_no_dot
    )
    if re.search(r"\bcandidate\b", first_no_dot, re.I):
        updated_first = re.sub(
            r"\bcandidate\b",
            f"candidate targeting {role} roles",
            first_no_dot,
            count=1,
            flags=re.I,
        )
    elif re.match(r"^(?:Aspiring|Analytical|Detail-oriented|Motivated|Results-driven)\b", first_no_dot, re.I):
        updated_first = f"{role} professional — {tail_lowered}"
    else:
        updated_first = f"{role} candidate: {tail_lowered}"
    updated_first = updated_first.rstrip(".!?") + "."
    return f"{updated_first} {rest}".strip() if rest else updated_first


def generate_tailored_summary(
    resume: ParsedResume,
    jd: ParsedJobDescription | None,
    verified_skills: list[str],
    ollama_client: OllamaClient | None = None,
    model: str | None = None,
) -> str:
    """Create a concise, factual 2-3 sentence third-person summary using only verified user facts."""
    current_summary = " ".join(resume.sections.get("summary", []))
    target_role = jd.job_title.strip() if jd and jd.job_title else ""
    exp_lines = (
        resume.sections.get("experience", [])[:5]
        + resume.sections.get("internships", [])[:3]
        + resume.sections.get("projects", [])[:3]
    )

    if ollama_client and model and jd:
        sys_prompt, user_prompt = build_tailored_summary_prompt(
            current_summary=current_summary,
            verified_skills=verified_skills,
            experience_lines=exp_lines,
            job_title=jd.job_title,
            required_skills=jd.required_skills,
        )
        try:
            data = ollama_client.chat_json(model=model, system_prompt=sys_prompt, user_prompt=user_prompt)
            candidate = clean_summary_text(str(data.get("summary", "")).strip())
            if target_role:
                candidate = inject_target_role_in_first_sentence(candidate, target_role)
            if candidate and not contains_unverified_numbers(clean_summary_text(resume.cleaned_text), candidate):
                return candidate
        except OllamaError:
            pass

    if current_summary:
        cleaned = clean_summary_text(current_summary)
        return inject_target_role_in_first_sentence(cleaned, target_role) if target_role else cleaned

    skills_preview = ", ".join(verified_skills[:6])
    role_label = target_role or "Analytics"
    if skills_preview:
        return clean_summary_text(
            f"{role_label} candidate with hands-on experience delivering technical solutions using {skills_preview}."
        )
    return clean_summary_text(f"{role_label} candidate with verified academic and project execution.")


PLACEMENT_CLUES: dict[str, tuple[str, ...]] = {
    "rest api": ("api", "endpoint", "fastapi", "flask", "django", "backend", "http"),
    "postgresql": ("sql", "database", "query", "schema", "relational"),
    "mysql": ("sql", "database", "query", "schema", "relational"),
    "data visualization": ("dashboard", "chart", "plot", "visual", "report", "bi"),
    "power bi": ("dashboard", "report", "kpi", "bi", "visual"),
    "tableau": ("dashboard", "report", "kpi", "visual"),
    "docker": ("deploy", "container", "server", "environment", "pipeline"),
    "kubernetes": ("docker", "container", "cluster", "deploy", "cloud"),
    "pytest": ("test", "testing", "qa", "python", "validation"),
    "unit testing": ("test", "testing", "pytest", "validation", "debug"),
    "etl": ("pipeline", "clean", "transform", "extract", "ingest", "pandas"),
    "machine learning": ("model", "predict", "train", "classification", "regression", "accuracy"),
    "natural language processing": ("text", "nlp", "llm", "tokenize", "sentiment"),
    "large language models": ("llm", "ollama", "prompt", "ai", "gpt", "chat"),
    "git": ("github", "version", "repository", "branch", "commit"),
    "ci/cd": ("deploy", "pipeline", "automation", "github", "workflow"),
    "streamlit": ("dashboard", "web app", "ui", "interface", "python"),
    "agile": ("sprint", "scrum", "team", "collaborat", "jira"),
}


def suggest_keyword_placements(
    resume: ParsedResume,
    jd: ParsedJobDescription,
    job_match: JobMatchResult,
) -> list[KeywordPlacementSuggestion]:
    """Suggest natural resume sections where genuine missing skills/keywords fit best."""
    suggestions: list[KeywordPlacementSuggestion] = []
    req_set = {normalize_skill(s) for s in jd.required_skills}
    pref_set = {normalize_skill(s) for s in jd.preferred_skills}

    candidate_keywords = deduplicate_preserve_order(
        [s.skill for s in job_match.missing_skills] + job_match.missing_keywords
    )

    search_sections = (
        ("Projects", resume.sections.get("projects", [])),
        ("Experience", resume.sections.get("experience", [])),
        ("Internships", resume.sections.get("internships", [])),
    )

    for kw in candidate_keywords[:15]:
        norm = normalize_skill(kw)
        if norm in req_set:
            category = "required"
        elif norm in pref_set:
            category = "preferred"
        else:
            category = "keyword"

        clues = PLACEMENT_CLUES.get(norm, ())
        matched_section = ""
        matched_snippet = ""
        if clues:
            for sec_label, lines in search_sections:
                for line in lines:
                    low = line.lower()
                    if any(clue in low for clue in clues):
                        matched_section = sec_label
                        matched_snippet = strip_bullet_prefix(line)
                        break
                if matched_section:
                    break

        if matched_section:
            reason = (
                f"Your {matched_section} section mentions related work. "
                f"Only if you genuinely used '{kw}' there, name it explicitly in that bullet or confirm it for Skills."
            )
            suggested_section = f"{matched_section} & Skills"
        else:
            suggested_section = "Skills"
            reason = (
                f"Not currently visible in your resume. Only if you genuinely have hands-on experience "
                f"with '{kw}', confirm it to include in Skills."
            )

        suggestions.append(
            KeywordPlacementSuggestion(
                keyword=kw,
                category=category,
                suggested_section=suggested_section,
                reason=reason,
                target_snippet=matched_snippet,
            )
        )

    return suggestions


_TRAIL_METRIC_CLAUSE_RE = re.compile(
    r"(?:,\s*(?:with|across|covering|featuring|delivering|achieving|processing)\s+|\s+(?:across|covering|featuring|delivering)\s+)([^.,;]+)\.?$",
    re.I,
)
_METRIC_NUM_UNIT_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)*\s*[kmb%]?)\s+(?:[a-z]+\s+){0,2}(rows|records|columns|tables|views|queries|measures|kpis|endpoints|orders|customers|users|dashboards)\b",
    re.I,
)


def _dedupe_bullet_metrics(bullet_text: str) -> str:
    """Remove duplicate metric phrases or repeated number+unit clauses within the same bullet."""
    text = (bullet_text or "").strip()
    if not text:
        return text

    # 1. If a trailing appended metric clause repeats a number+unit already present earlier (digits or words), drop it.
    m_trail = _TRAIL_METRIC_CLAUSE_RE.search(text)
    if m_trail:
        prefix = text[: m_trail.start()].strip()
        trail_phrase = m_trail.group(1).strip()
        prefix_nums = extract_metric_number_tokens(prefix)
        trail_nums = extract_metric_number_tokens(trail_phrase)
        if trail_nums and trail_nums.issubset(prefix_nums):
            text = prefix.rstrip(".,;") + "."

    # 2. Remove exact repeated metric phrases like "11 analytical SQL queries ... 11 analytical SQL queries"
    norm_for_match = normalize_metric_number_words(text)
    seen_pairs: set[tuple[str, str]] = set()
    for m in list(_METRIC_NUM_UNIT_RE.finditer(norm_for_match)):
        pair = (m.group(1).replace(",", "").strip().lower(), m.group(2).strip().lower())
        if pair in seen_pairs:
            # Remove redundant duplicate clause containing this second occurrence if comma/conjunction-delimited
            dup_phrase = m.group(0)
            cleaned = re.sub(
                rf"(?:,\s*(?:with|using|via|across|covering|featuring|delivering)?\s*|\s+(?:and|with|using|via|across)\s+){re.escape(dup_phrase)}",
                "",
                text,
                count=1,
                flags=re.I,
            )
            if cleaned != text:
                text = cleaned
        else:
            seen_pairs.add(pair)

    text = re.sub(r"\s{2,}", " ", text).strip()
    if text and not text.endswith((".", "!", "?")):
        text += "."
    return text


def apply_verified_metric_to_bullet(bullet_text: str, metric_text: str) -> str:
    """Incorporate a user-verified or GitHub-verified metric naturally without filenames or duplicates."""
    base = (bullet_text or "").strip()
    metric = strip_raw_filenames((metric_text or "").strip()).strip()
    if metric.startswith("(") and metric.endswith(")"):
        metric = metric[1:-1].strip()
    metric = metric.rstrip(".")
    if not base or not metric:
        return base
    norm_base = normalize_metric_number_words(base).lower()
    norm_metric = normalize_metric_number_words(metric).lower()
    if norm_metric in norm_base:
        return _dedupe_bullet_metrics(base)

    # Prevent duplicate insertion if the exact verified numbers (digits or words) are already present in the bullet.
    metric_nums = extract_metric_number_tokens(metric)
    base_nums = extract_metric_number_tokens(base)
    if metric_nums and metric_nums.issubset(base_nums):
        return _dedupe_bullet_metrics(base)

    cleaned_base = base.rstrip(".")
    low_m = metric.lower()

    if re.match(r"^(?:processing|delivering|achieving|covering|tracking|reducing|improving|serving|analyzing|handling)\b", low_m):
        result = f"{cleaned_base}, {metric}."
    elif any(k in low_m for k in ("accuracy", "f1", "r2", "r²", "auc", "rmse", "mae", "reduction", "faster", "speedup", "improvement")):
        result = f"{cleaned_base}, achieving {metric}."
    elif any(k in low_m for k in ("dax", "kpi", "measure", "dashboard", "chart", "visual", "report")):
        result = f"{cleaned_base} featuring {metric}."
    elif any(k in low_m for k in ("table", "queries", "query", "view", "endpoint")):
        result = f"{cleaned_base} across {metric}."
    elif any(k in low_m for k in ("row", "record", "order", "customer", "user", "transaction", "column")):
        result = f"{cleaned_base} covering {metric}."
    else:
        result = f"{cleaned_base} delivering {metric}."
    return _dedupe_bullet_metrics(result)


def _project_metric_question(rw: BulletRewrite) -> str:
    """Create a tailored project-impact question based on what the bullet describes."""
    snippet = rw.original[:80] + ("..." if len(rw.original) > 80 else "")
    low = rw.original.lower()
    if any(k in low for k in ("dashboard", "power bi", "tableau", "chart", "visual", "kpi", "report")):
        return (
            f"For project \"{snippet}\", how many KPIs, dashboards, charts, or reports did you build, "
            "and what business insight or time saved resulted?"
        )
    if any(k in low for k in ("data", "sql", "clean", "etl", "pipeline", "dataset", "csv", "excel", "pandas")):
        return (
            f"For project \"{snippet}\", what was the dataset size (rows/records/files), tools used, "
            "or efficiency/automation gain?"
        )
    return (
        f"For project \"{snippet}\", what tools did you use and what measurable outcome "
        "(records, time saved, accuracy, or insights) did it achieve?"
    )


def _entry_metric_question(entry: MissingMetricEntry, bullet_text: str, part: int = 1) -> str:
    """Create a concise 1-2 line metric question tailored to a flagged Project or Experience entry."""
    label = entry.entry_title[:75] + ("..." if len(entry.entry_title) > 75 else "")
    low = (entry.entry_title + " " + bullet_text).lower()
    if part == 2:
        if any(k in low for k in ("dashboard", "power bi", "tableau", "chart", "visual", "kpi", "report")):
            return (
                f"For {entry.section} \"{label}\", what business impact or time reduction "
                "(e.g., % faster reporting or hours saved) did it achieve?"
            )
        return (
            f"For {entry.section} \"{label}\", what measurable improvement or model/system result "
            "(e.g., % accuracy, F1 score, latency reduction, or users served) did you observe?"
        )
    if entry.section in {"Experience", "Internships"}:
        return (
            f"For {entry.section} \"{label}\", what measurable scale or impact did you achieve "
            "(e.g., datasets cleaned, KPIs automated, or reporting time saved)?"
        )
    if any(k in low for k in ("dashboard", "power bi", "tableau", "chart", "visual", "kpi", "report")):
        return (
            f"For {entry.section} \"{label}\", how many KPIs, DAX measures, charts, or records "
            "were included in this work?"
        )
    if any(k in low for k in ("data", "sql", "clean", "etl", "pipeline", "dataset", "csv", "excel", "pandas", "model", "ml")):
        return (
            f"For {entry.section} \"{label}\", what was the dataset size (rows/records), "
            "SQL tables/queries count, or % accuracy/improvement?"
        )
    return (
        f"For {entry.section} \"{label}\", what quantified outcome (records processed, "
        "% improvement, or requests/KPIs delivered) did you achieve?"
    )


def generate_smart_questions(
    resume: ParsedResume,
    jd: ParsedJobDescription | None,
    ats_audit: ATSAudit | None,
    job_match: JobMatchResult | None,
    rewrites: list[BulletRewrite] | None = None,
    missing_metric_entries: list[MissingMetricEntry] | None = None,
) -> list[SmartQuestion]:
    """Generate focused, non-overwhelming questions for project metrics and missing resume details."""
    questions: list[SmartQuestion] = []

    # 1. Missing LinkedIn / GitHub / live project link
    c = resume.contact
    has_project_link = bool(c.github_urls or c.portfolio_urls)
    if not c.linkedin_urls or not has_project_link:
        missing_types = []
        if not c.linkedin_urls:
            missing_types.append("LinkedIn")
        if not has_project_link:
            missing_types.append("GitHub or live project")
        questions.append(
            SmartQuestion(
                id="sq_contact_links",
                question=f"Can you provide your {' / '.join(missing_types)} link to strengthen your profile?",
                category="contact",
                hint="Example: linkedin.com/in/yourname | github.com/yourname (leave blank if none)",
            )
        )

    # 2. Ask 1-2 concise metric questions per flagged Project / Experience entry lacking numbers
    flagged_entries = (
        list(missing_metric_entries)
        if missing_metric_entries is not None
        else (
            list(ats_audit.missing_metric_entries)
            if ats_audit and ats_audit.missing_metric_entries
            else scan_missing_metrics(resume)
        )
    )
    default_resume_github = c.github_urls[0] if c.github_urls else ""

    if flagged_entries:
        # Ensure Experience/Internships without metrics are always surfaced first alongside Projects.
        ordered_entries = [e for e in flagged_entries if e.section != "Projects"] + [
            e for e in flagged_entries if e.section == "Projects"
        ]
        for entry in ordered_entries:
            is_project = entry.section == "Projects"
            gh_default = entry.github_url or default_resume_github
            if gh_default and not gh_default.lower().startswith(("http://", "https://")):
                gh_default = f"https://{gh_default}"

            primary_bid = entry.bullet_ids[0] if entry.bullet_ids else entry.entry_id
            primary_bullet = entry.unquantified_bullets[0] if entry.unquantified_bullets else entry.entry_title
            metric_hint = (
                "Examples: 12 datasets cleaned, 4 KPIs automated, saved 3 hrs/week (leave blank to skip)"
                if not is_project
                else "Examples: 52,097 records, 12 DAX measures & 6 KPIs, 36% accuracy (leave blank to use GitHub)"
            )
            questions.append(
                SmartQuestion(
                    id=f"sq_metric_{primary_bid}",
                    question=_entry_metric_question(entry, primary_bullet, part=1),
                    category="metric",
                    hint=metric_hint,
                    target_id=primary_bid,
                    entry_id=entry.entry_id,
                    section=entry.section,
                    entry_title=entry.entry_title,
                    bullet_ids=list(entry.bullet_ids),
                    allow_github=is_project,
                    default_github_url=gh_default if is_project else "",
                )
            )
            # Ask a concise 2nd metric question when the entry has 2+ distinct unquantified bullets
            if len(entry.bullet_ids) >= 2 and len(entry.unquantified_bullets) >= 2:
                sec_bid = entry.bullet_ids[1]
                questions.append(
                    SmartQuestion(
                        id=f"sq_metric_{sec_bid}",
                        question=_entry_metric_question(entry, entry.unquantified_bullets[1], part=2),
                        category="metric",
                        hint="Examples: 20% faster reporting, 10 ad-hoc requests/week (leave blank to skip)",
                        target_id=sec_bid,
                        entry_id=entry.entry_id,
                        section=entry.section,
                        entry_title=entry.entry_title,
                        bullet_ids=[sec_bid],
                        allow_github=False,
                    )
                )
    else:
        # Fallback to rewrite-level unquantified bullets if no entry-level gaps were passed
        all_rewrites = rewrites or []
        project_rewrites = [rw for rw in all_rewrites if rw.section == "Projects" and rw.needs_metric_confirmation]
        other_rewrites = [rw for rw in all_rewrites if rw.section != "Projects" and rw.needs_metric_confirmation]

        for rw in project_rewrites[:2]:
            gh_default = default_resume_github
            if gh_default and not gh_default.lower().startswith(("http://", "https://")):
                gh_default = f"https://{gh_default}"
            questions.append(
                SmartQuestion(
                    id=f"sq_metric_{rw.id}",
                    question=_project_metric_question(rw),
                    category="metric",
                    hint="Examples: 50,000 sales rows cleaned, 4 Power BI dashboards & 10 KPIs, saved 3 hrs/week",
                    target_id=rw.id,
                    section="Projects",
                    bullet_ids=[rw.id],
                    allow_github=True,
                    default_github_url=gh_default,
                )
            )

        for rw in other_rewrites[:1]:
            snippet = rw.original[:80] + ("..." if len(rw.original) > 80 else "")
            prompt_q = (
                f"During your {rw.section.lower()} bullet \"{snippet}\", did you automate any process, "
                "improve efficiency/reporting, or achieve a verified number?"
            )
            questions.append(
                SmartQuestion(
                    id=f"sq_metric_{rw.id}",
                    question=prompt_q,
                    category="metric",
                    hint="Examples: 15,000 rows processed, 30% faster weekly reporting (leave blank if unknown)",
                    target_id=rw.id,
                    section=rw.section,
                    bullet_ids=[rw.id],
                )
            )

    # 3. Missing required / core tools actually used
    if job_match:
        missing_candidates = [
            s for s in job_match.missing_skills if s.category == "required"
        ] + [
            s for s in job_match.missing_skills if s.category == "preferred"
        ] + [
            s for s in job_match.partial_skills if s.category == "required"
        ]
        for idx, item in enumerate(missing_candidates[:2], start=1):
            role_label = jd.job_title if jd and jd.job_title else "this role"
            questions.append(
                SmartQuestion(
                    id=f"sq_skill_{idx}_{normalize_skill(item.skill)}",
                    question=(
                        f"{role_label} asks for '{item.skill}'. Have you genuinely used '{item.skill}' "
                        "in any project, internship, or coursework?"
                    ),
                    category="skill",
                    hint="Briefly state where you used it, or leave blank if you haven't used it.",
                    related_skill=item.skill,
                )
            )

    # 4. Certifications or Achievements if missing
    if not resume.sections.get("certifications") and len(questions) < 9:
        questions.append(
            SmartQuestion(
                id="sq_certifications",
                question="Are there any completed certifications relevant to this role (leave blank if none)?",
                category="certification",
                hint="Example: Google Data Analytics Certificate, Microsoft Power BI Data Analyst",
            )
        )

    if not resume.sections.get("achievements") and len(questions) < 10:
        questions.append(
            SmartQuestion(
                id="sq_achievements",
                question="Do you have any verified academic, hackathon, or workplace achievements to add (optional)?",
                category="achievement",
                hint="Example: Top 5 in Campus Data Analytics Challenge 2025",
            )
        )

    # 5. Qualification clarity
    if job_match and job_match.qualification_gaps and len(questions) < 10:
        gap = job_match.qualification_gaps[0]
        questions.append(
            SmartQuestion(
                id="sq_qualification_1",
                question=f"The target requirements mention \"{gap}\". Do you have a matching degree or coursework detail to clarify?",
                category="qualification",
                hint="Example: B.Tech Computer Science, 2025 (leave blank if not applicable)",
            )
        )

    return questions[:10]
