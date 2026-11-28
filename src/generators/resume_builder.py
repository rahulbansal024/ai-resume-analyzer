"""Generates a clean, single-column, ATS-friendly editable DOCX resume."""

from __future__ import annotations

import html
import io
import re

import docx
import pymupdf
from docx.opc.constants import RELATIONSHIP_TYPE as DOCX_REL_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from src.analysis.resume_improver import (
    apply_verified_metric_to_bullet,
    clean_summary_text,
    inject_target_role_in_first_sentence,
)
from src.models import (
    BulletRewrite,
    GrammarIssue,
    JobMatchResult,
    OptimizedResumeContent,
    ParsedJobDescription,
    ParsedResume,
    UserConfirmations,
)
from src.github_metrics import strip_raw_filenames
from src.utils.text_utils import (
    EMAIL_RE,
    GITHUB_RE,
    LINKEDIN_RE,
    URL_RE,
    deduplicate_preserve_order,
    ensure_https_url,
    expand_ats_acronyms_first_mention,
    is_bullet_line,
    is_github_profile_url,
    is_project_deployment_url,
    is_role_or_project_header,
    normalize_date_ranges_en_dash,
    normalize_skill,
    skill_in_text,
    split_skills_outside_parens,
    strip_bullet_prefix,
)


_FILLER_SOFT_SKILLS = {
    "logical reasoning",
    "communication",
    "verbal communication",
    "written communication",
    "interpersonal skills",
    "teamwork",
    "collaboration",
    "problem solving",
    "problem-solving",
    "time management",
    "hardworking",
    "self-motivated",
    "adaptability",
    "quick learner",
    "leadership",
    "critical thinking",
    "analytical thinking",
    "attention to detail",
}

_SKILL_TYPO_REPLACEMENTS = (
    (re.compile(r"\bCTES\b"), "CTEs"),
    (re.compile(r"\bCtes\b"), "CTEs"),
    (re.compile(r"\bAl\b"), "AI"),
)


def _clean_skill_token(token: str) -> str:
    """Fix common OCR/truncation skill typos while preserving parenthetical groupings."""
    cleaned = re.sub(r"\s+", " ", (token or "").strip())
    if not cleaned:
        return ""
    for pat, repl in _SKILL_TYPO_REPLACEMENTS:
        cleaned = pat.sub(repl, cleaned)
    if cleaned.lower() == "statistical":
        return "Statistical Analysis"
    cleaned = re.sub(r"\bStatistical(?=\s*(?:,|\)|$))", "Statistical Analysis", cleaned)
    return cleaned


def categorize_skills_for_ats(skills: list[str]) -> list[str]:
    """Group flat verified skills into 3-4 clean ATS-scannable category lines."""
    if not skills:
        return []

    buckets: dict[str, list[str]] = {
        "BI & Visualization": [],
        "Databases & SQL": [],
        "Programming & Data Analysis": [],
        "Tools & Collaboration": [],
    }

    bi_kw = (
        "power bi", "dax", "power query", "data modeling", "tableau", "looker",
        "visualization", "visualisation", "dashboard", "reporting", "matplotlib",
        "seaborn", "plotly", "chart", "kpi", "bi",
    )
    sql_kw = (
        "mysql", "postgresql", "postgres", "sqlite", "mongodb", "sql", "joins",
        "cte", "window function", "schema", "database", "data cleaning", "eda",
        "etl", "data warehousing", "normalization", "nosql", "snowflake", "bigquery",
    )
    prog_kw = (
        "python", "pandas", "numpy", "scikit", "sklearn", "streamlit", "fastapi",
        "flask", "django", "java", "c++", "javascript", "typescript", "excel",
        "pivot", "xlookup", "vlookup", "statistical", "statistics", "machine learning",
        "deep learning", "nlp", "ai", "forecasting", "regression", "classification",
        "html", "css", "react", "node", "r ",
    )

    for raw in skills:
        cleaned = _clean_skill_token(raw)
        if not cleaned:
            continue
        low = cleaned.lower()
        base = low.split("(", 1)[0].strip()

        if any(k in low for k in bi_kw):
            buckets["BI & Visualization"].append(cleaned)
        elif any(k in low for k in sql_kw) and not base.startswith(("python", "java", "c++")):
            buckets["Databases & SQL"].append(cleaned)
        elif any(k in low for k in prog_kw) or base in {"r", "c"}:
            buckets["Programming & Data Analysis"].append(cleaned)
        else:
            buckets["Tools & Collaboration"].append(cleaned)

    lines: list[str] = []
    for cat in ("BI & Visualization", "Databases & SQL", "Programming & Data Analysis", "Tools & Collaboration"):
        items = deduplicate_preserve_order(buckets[cat])
        if items:
            lines.append(f"{cat}: {', '.join(items)}")
    return lines


def cross_check_skills_against_bullets(
    skills: list[str],
    experience_bullets: list[str],
    internship_bullets: list[str],
    project_bullets: list[str],
) -> dict[str, list[str]]:
    """Cross-check whether each skill in SKILLS is contextually evidenced in Experience/Projects bullets or Tools used."""
    evidence_blob = " ".join(experience_bullets + internship_bullets + project_bullets).lower()
    demonstrated: list[str] = []
    undemonstrated: list[str] = []
    for sk in skills:
        base_sk = sk.split("(", 1)[0].strip()
        if skill_in_text(base_sk, evidence_blob)[0] or skill_in_text(sk, evidence_blob)[0]:
            demonstrated.append(sk)
        else:
            # Check inner parenthetical tokens (e.g., "Pandas", "MySQL")
            inner_m = re.search(r"\(([^)]+)\)", sk)
            inner_tokens = split_skills_outside_parens(inner_m.group(1)) if inner_m else []
            if inner_tokens and any(skill_in_text(t, evidence_blob)[0] for t in inner_tokens):
                demonstrated.append(sk)
            else:
                undemonstrated.append(sk)
    return {"demonstrated": demonstrated, "undemonstrated": undemonstrated}


def extract_verified_skills(
    resume: ParsedResume,
    job_match: JobMatchResult | None,
    jd: ParsedJobDescription | None,
    confirmations: UserConfirmations,
) -> list[str]:
    """Build prioritized skill list using ONLY verified resume skills + user confirmations."""
    jd_allowed_soft: set[str] = set()
    if jd:
        for s in jd.required_skills + jd.preferred_skills + jd.keywords:
            jd_allowed_soft.add(normalize_skill(s))

    raw_skill_tokens: list[str] = []
    for line in resume.sections.get("skills", []):
        cleaned_line = strip_bullet_prefix(line)
        # Strip optional category prefixes like "Languages: Python, SQL" (only outside parens).
        if ":" in cleaned_line:
            prefix, rest = cleaned_line.split(":", 1)
            if "(" not in prefix and len(prefix.split()) <= 4:
                cleaned_line = rest
        for tok in split_skills_outside_parens(cleaned_line):
            cleaned_tok = _clean_skill_token(tok)
            if not cleaned_tok or len(cleaned_tok) > 95:
                continue
            low_tok = cleaned_tok.lower()
            if low_tok in _FILLER_SOFT_SKILLS and normalize_skill(cleaned_tok) not in jd_allowed_soft:
                continue
            raw_skill_tokens.append(cleaned_tok)

    existing_skill_blob = " | ".join(raw_skill_tokens).lower()
    if job_match:
        for item in job_match.matched_skills:
            cleaned_item = _clean_skill_token(item.skill)
            if not skill_in_text(cleaned_item, existing_skill_blob)[0]:
                raw_skill_tokens.append(cleaned_item)

    # ONLY add missing skills that the user explicitly confirmed in the UI.
    confirmed_only = [_clean_skill_token(s) for s in confirmations.confirmed_skills if s.strip()]
    display_lookup: dict[str, str] = {}
    if job_match:
        for item in job_match.missing_skills + job_match.partial_skills:
            display_lookup[normalize_skill(item.skill)] = _clean_skill_token(item.skill)
    if jd:
        for sk in jd.required_skills + jd.preferred_skills + jd.keywords:
            display_lookup.setdefault(normalize_skill(sk), _clean_skill_token(sk))

    negative_ans_re = re.compile(r"^(?:no\b|none\b|n/?a\b|not\s+|never\b|haven't\b|don't\b)", re.I)
    for qid, ans in confirmations.smart_question_answers.items():
        cleaned_ans = (ans or "").strip()
        if qid.startswith("sq_skill_") and cleaned_ans and not negative_ans_re.match(cleaned_ans):
            parts = qid.split("_", 3)
            if len(parts) == 4 and parts[3]:
                raw_key = parts[3]
                confirmed_only.append(display_lookup.get(normalize_skill(raw_key), raw_key.title()))

    all_verified = deduplicate_preserve_order(raw_skill_tokens + confirmed_only)

    if not jd:
        return all_verified

    priority_order = {
        normalize_skill(s): idx
        for idx, s in enumerate(jd.required_skills + jd.preferred_skills)
    }

    def _sort_key(skill: str) -> tuple[int, int, str]:
        base_skill = skill.split("(", 1)[0].strip()
        norm = normalize_skill(base_skill)
        if norm in priority_order:
            return (0, priority_order[norm], skill.lower())
        return (1, 999, skill.lower())

    return sorted(all_verified, key=_sort_key)


def _apply_grammar_fixes(
    text: str,
    grammar_issues: list[GrammarIssue],
    accepted_originals: set[str],
) -> str:
    """Apply user-approved grammar fixes safely to a text string."""
    updated = text
    for issue in grammar_issues:
        if issue.accepted or issue.original_text.lower() in accepted_originals:
            if issue.original_text in updated:
                updated = updated.replace(issue.original_text, issue.suggested_fix)
            elif strip_bullet_prefix(issue.original_text) == strip_bullet_prefix(updated):
                updated = issue.suggested_fix
    return updated


def _resolve_github_metric_for_bullet(
    bullet_id: str,
    confirmations: UserConfirmations,
    used_metrics: set[str] | None = None,
) -> str:
    """Return at most one unused verified GitHub metric mapped to bullet_id."""
    if not confirmations.github_extracted_facts:
        return ""
    used = used_metrics if used_metrics is not None else set()

    for key, payload in confirmations.github_extracted_facts.items():
        if not isinstance(payload, dict):
            continue
        raw_facts = [
            strip_raw_filenames(str(f))
            for f in (payload.get("verified_facts") or [])
            if strip_raw_filenames(str(f))
        ]
        summary = strip_raw_filenames(str(payload.get("summary_metric") or ""))
        bullet_ids = list(payload.get("bullet_ids") or [])
        if key == bullet_id or key == f"sq_metric_{bullet_id}" or bullet_id in bullet_ids:
            candidates = raw_facts if raw_facts else ([summary] if summary else [])
            unused = [f for f in candidates if f.lower() not in used]
            if not unused:
                return ""
            if bullet_id in bullet_ids and len(bullet_ids) > 1:
                idx = bullet_ids.index(bullet_id)
                chosen = raw_facts[idx] if idx < len(raw_facts) and raw_facts[idx].lower() not in used else unused[0]
            else:
                chosen = unused[0]
            if chosen:
                used.add(chosen.lower())
                return chosen
    return ""


def _rewrite_section_lines(
    section_lines: list[str],
    rewrites: list[BulletRewrite],
    confirmations: UserConfirmations,
    grammar_issues: list[GrammarIssue] | None = None,
) -> list[str]:
    """Apply accepted bullet rewrites, preserve exact titles/dates, and prevent wrapped bold fragments."""
    accepted_ids = set(confirmations.accepted_bullet_ids)
    accepted_grammar = {orig.lower() for orig in confirmations.accepted_grammar_originals}
    g_issues = grammar_issues or []

    rewrite_by_orig: dict[str, BulletRewrite] = {}
    for rw in rewrites:
        key = strip_bullet_prefix(rw.original).lower()
        rewrite_by_orig[key] = rw
        rewrite_by_orig[key.rstrip(".")] = rw

    used_metrics: set[str] = set()
    output: list[str] = []
    for line in section_lines:
        raw_line = line.strip()
        if not raw_line:
            continue

        # Always preserve exact company names, job titles, dates, and project headers verbatim.
        if is_role_or_project_header(raw_line):
            output.append(raw_line)
            continue

        stripped = strip_bullet_prefix(raw_line)
        rw = rewrite_by_orig.get(stripped.lower()) or rewrite_by_orig.get(stripped.rstrip(".").lower())
        if rw:
            manual_metric = strip_raw_filenames(
                confirmations.metric_inputs.get(rw.id)
                or confirmations.smart_question_answers.get(f"sq_metric_{rw.id}")
                or rw.user_metric_value
            ).strip()
            if manual_metric:
                used_metrics.add(manual_metric.lower())
                metric = manual_metric
            else:
                metric = _resolve_github_metric_for_bullet(rw.id, confirmations, used_metrics)

            if rw.accepted or rw.id in accepted_ids:
                base_text = strip_raw_filenames(rw.improved.strip())
            else:
                base_text = _apply_grammar_fixes(stripped, g_issues, accepted_grammar)
            final_text = apply_verified_metric_to_bullet(base_text, metric)
            output.append(f"• {final_text}")
        elif is_bullet_line(raw_line):
            fixed = _apply_grammar_fixes(stripped, g_issues, accepted_grammar)
            output.append(f"• {fixed}")
        else:
            # Prevent orphaned trailing fragments (e.g., "duplicates.", "segment insights.") from turning bold.
            fixed = _apply_grammar_fixes(raw_line, g_issues, accepted_grammar)
            if output and is_bullet_line(output[-1]) and (fixed[0].islower() or (len(fixed.split()) <= 5 and fixed.endswith("."))):
                output[-1] = f"{output[-1]} {fixed}".strip()
            else:
                output.append(f"• {fixed}")
    return output


_INLINE_LINK_RE = re.compile(
    r"(?:https?://[^\s<>()]+|www\.[^\s<>()]+|"
    r"(?:[A-Za-z0-9_.-]+\.)?github\.com/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?/?|"
    r"(?:[A-Za-z0-9_.-]+\.)?linkedin\.com/in/[A-Za-z0-9_-]+/?|"
    r"[A-Za-z0-9_.-]+\.(?:streamlit\.app|streamlitapp\.com|github\.io|vercel\.app|netlify\.app|onrender\.com|herokuapp\.com|hf\.space)(?:/[^\s<>()]*)?|"
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})",
    re.I,
)


def _extract_first_url(text: str) -> str:
    """Extract and normalize the first web/repo URL from a text snippet, or return empty string."""
    if not text:
        return ""
    for pattern in (URL_RE, GITHUB_RE, LINKEDIN_RE):
        m = pattern.search(text)
        if m:
            return ensure_https_url(m.group(0))
    return ""


def _split_project_header_and_url(
    header_text: str,
    project_links: dict[str, str] | None = None,
) -> tuple[str, str]:
    """Return (clean_project_title_prefix, normalized_https_url) for a project header line.

    Returns ("", url) when the line contains only a URL or link placeholder with no title text.
    """
    raw = (header_text or "").strip()
    links_map = project_links or {}
    mapped_url = ensure_https_url(links_map.get(raw, "")) if raw in links_map else ""
    inline_url = _extract_first_url(raw)
    url = mapped_url or inline_url

    parts = [p.strip() for p in raw.split("|")]
    kept_parts: list[str] = []
    for part in parts:
        if not part:
            continue
        low = part.lower()
        if low in {"link", "github", "repo", "live link", "demo"}:
            continue
        cleaned_part = URL_RE.sub("", part)
        cleaned_part = GITHUB_RE.sub("", cleaned_part)
        cleaned_part = LINKEDIN_RE.sub("", cleaned_part).strip(" -–—,|:")
        # Preserve balanced parentheses like "Sales Data Analysis (MySQL)"; only strip empty "()".
        cleaned_part = re.sub(r"\(\s*\)", "", cleaned_part).strip(" -–—,|:")
        if cleaned_part:
            kept_parts.append(cleaned_part)

    prefix = " | ".join(kept_parts)
    if not url and not prefix:
        return "", ""
    if not url:
        return prefix or raw, ""
    return prefix, url


_PROJECT_TOOL_CATALOG = (
    ("Excel", r"\bexcel\b"),
    ("Power Query", r"\bpower\s*query\b"),
    ("MySQL", r"\bmysql\b"),
    ("PostgreSQL", r"\bpostgres(?:ql)?\b"),
    ("SQL", r"\bsql\b"),
    ("Power BI", r"\bpower\s*bi\b"),
    ("DAX", r"\bdax\b"),
    ("Tableau", r"\btableau\b"),
    ("Python", r"\bpython\b"),
    ("Pandas", r"\bpandas\b"),
    ("NumPy", r"\bnumpy\b"),
    ("Scikit-learn", r"\bscikit[- ]learn\b|\bsklearn\b"),
    ("Streamlit", r"\bstreamlit\b"),
    ("Java Swing", r"\bjava\s*swing\b|\bjframe\b"),
    ("Java", r"\bjava\b"),
    ("HTML", r"\bhtml\b"),
    ("CSS", r"\bcss\b"),
    ("JavaScript", r"\bjavascript\b"),
    ("React", r"\breact\b"),
    ("FastAPI", r"\bfastapi\b"),
    ("PyMuPDF", r"\bpymupdf\b"),
    ("python-docx", r"\bpython-docx\b"),
)


def _infer_project_domain(title: str, bullets: list[str], purpose: str = "") -> str:
    """Infer concise ATS business domain from project title, bullets, and README purpose."""
    blob = " ".join([title, *bullets, purpose]).lower()
    if any(k in blob for k in ("superstore", "retail", "e-commerce", "ecommerce", "sales", "store", "orders")):
        return "Retail & E-Commerce"
    if any(k in blob for k in ("hotel", "reservation", "hospitality", "booking", "room")):
        return "Hospitality Management"
    if any(k in blob for k in ("netflix", "streaming", "landing page", "ui clone")):
        return "Streaming Web UI"
    if any(k in blob for k in ("movie", "recommendation", "cinema", "film", "genre")):
        return "Media & Recommendations"
    if any(k in blob for k in ("finance", "financial", "bank", "credit", "loan", "fraud")):
        return "Financial Analytics"
    if any(k in blob for k in ("health", "medical", "patient", "clinical")):
        return "Healthcare Analytics"
    if any(k in blob for k in ("resume", "ats", "job", "career")):
        return "HR & Career Tech"
    if any(k in blob for k in ("churn", "customer", "retention", "marketing")):
        return "Customer Analytics"
    if any(k in blob for k in ("dashboard", "analytics", "bi", "kpi", "dataset")):
        return "Business Analytics"
    return "Software Engineering"


def _format_keyword_rich_project_header(
    prefix: str,
    bullets: list[str],
    github_payload: dict | None = None,
) -> str:
    """Format header as '<Project Title> - <Business Domain> | <Key Tools Used>' when clean parts apply."""
    raw = (prefix or "").strip()
    if not raw:
        return raw

    # Separate existing pipe segments (avoid duplicating tools if already formatted)
    parts = [p.strip() for p in raw.split("|") if p.strip()]
    title_part = parts[0] if parts else raw
    existing_tool_seg = parts[1] if len(parts) >= 2 else ""

    # Pull parenthetical tools out of title (e.g. 'Sales Data Analysis (MySQL)') cleanly into Key Tools Used
    explicit_tools: list[str] = []
    paren_match = re.search(r"\(([^)]+)\)\s*$", title_part)
    if paren_match:
        cand = paren_match.group(1).strip()
        if any(re.search(pat, cand, re.I) for _, pat in _PROJECT_TOOL_CATALOG):
            explicit_tools.extend(split_skills_outside_parens(cand))
            title_part = title_part[: paren_match.start()].strip(" -–—,|:")

    if existing_tool_seg:
        explicit_tools.extend(split_skills_outside_parens(existing_tool_seg))

    purpose = str((github_payload or {}).get("purpose") or "")
    scan_blob = " ".join([title_part, existing_tool_seg, *bullets, purpose])
    detected_tools: list[str] = list(explicit_tools)
    for label, pat in _PROJECT_TOOL_CATALOG:
        if label == "SQL" and any(t in {"MySQL", "PostgreSQL"} for t in detected_tools):
            continue
        if label == "Java" and "Java Swing" in detected_tools and not re.search(r"\bjava\b(?!\s+swing)", scan_blob, re.I):
            continue
        if re.search(pat, scan_blob, re.I):
            detected_tools.append(label)

    for repo_tool in (github_payload or {}).get("tools_detected") or []:
        t_clean = _clean_skill_token(str(repo_tool))
        if t_clean and t_clean not in {"Jupyter Notebook"}:
            if t_clean == "SQL" and any(t in {"MySQL", "PostgreSQL"} for t in detected_tools):
                continue
            detected_tools.append(t_clean)

    deduped_tools = deduplicate_preserve_order(detected_tools)[:5]

    if " - " in title_part:
        enriched_title = title_part
    else:
        domain = _infer_project_domain(title_part, bullets, purpose)
        enriched_title = f"{title_part} - {domain}" if domain else title_part

    if deduped_tools:
        return f"{enriched_title} | {', '.join(deduped_tools)}"
    return enriched_title


def _format_project_lines_and_links(
    project_lines: list[str],
    resume: ParsedResume,
    confirmations: UserConfirmations,
) -> tuple[list[str], dict[str, str]]:
    """Normalize project headers as '<Title> - <Domain> | <Key Tools> | Link' with no duplicate URL line."""
    link_map = resume.link_map or {}
    github_url_by_title: dict[str, str] = {}
    github_payload_by_title: dict[str, dict] = {}
    ordered_github_urls: list[str] = []

    for payload in (confirmations.github_extracted_facts or {}).values():
        if isinstance(payload, dict):
            u = ensure_https_url(str(payload.get("repo_url") or ""))
            t = str(payload.get("entry_title") or "").strip().lower()
            if t:
                github_payload_by_title[t] = payload
            if u:
                if t:
                    github_url_by_title[t] = u
                ordered_github_urls.append(u)
    for proj_title, proj_u in (confirmations.project_link_inputs or {}).items():
        nu = ensure_https_url(proj_u)
        if nu:
            t_key = proj_title.strip().lower()
            if t_key:
                github_url_by_title[t_key] = nu
            if nu not in ordered_github_urls:
                ordered_github_urls.append(nu)
    for u in (confirmations.github_repo_urls or {}).values():
        nu = ensure_https_url(u)
        if nu and nu not in ordered_github_urls:
            ordered_github_urls.append(nu)

    # First pass: clean raw project headers, resolve URLs, and associate bullets with each header.
    entries: list[tuple[str, str, str, list[str]]] = []  # (raw_prefix, clean_base, url, bullets)
    orphan_bullets: list[str] = []

    for line in project_lines:
        raw = line.strip()
        if not raw:
            continue
        if is_bullet_line(raw):
            if entries:
                entries[-1][3].append(raw)
            else:
                orphan_bullets.append(raw)
            continue

        prefix, url = _split_project_header_and_url(raw)

        if not prefix:
            if url and entries and not entries[-1][2]:
                prev_raw, prev_pref, _, prev_b = entries[-1]
                entries[-1] = (prev_raw, prev_pref, url, prev_b)
            continue

        if not url:
            low_raw = raw.lower()
            for anchor, target in link_map.items():
                norm_t = ensure_https_url(target)
                if not norm_t or norm_t.startswith("mailto:") or "linkedin.com" in norm_t.lower():
                    continue
                if anchor.lower() == low_raw or (len(anchor) >= 4 and anchor.lower() in low_raw):
                    url = norm_t
                    break
        if not url:
            low_prefix = prefix.lower()
            for title_key, gh_u in github_url_by_title.items():
                if title_key and (title_key in low_prefix or low_prefix in title_key):
                    url = gh_u
                    break
        if not url and len(ordered_github_urls) == 1 and not any(e[2] for e in entries):
            if any(tok in raw.lower() for tok in ("| link", "| github", "| demo")):
                url = ordered_github_urls[0]

        entries.append((raw, prefix or raw, url, []))

    formatted_lines: list[str] = list(orphan_bullets)
    project_links: dict[str, str] = {}

    for _, base_prefix, url, entry_bullets in entries:
        low_p = base_prefix.lower()
        gh_payload = next(
            (p for t_k, p in github_payload_by_title.items() if t_k and (t_k in low_p or low_p in t_k)),
            None,
        )
        rich_prefix = _format_keyword_rich_project_header(base_prefix, entry_bullets, gh_payload)
        if url:
            clean_header = f"{rich_prefix} | Link"
            formatted_lines.append(clean_header)
            project_links[clean_header] = url
        else:
            formatted_lines.append(rich_prefix)
        formatted_lines.extend(entry_bullets)

    return formatted_lines, project_links


_ROLE_TOOLS_CATALOG = (
    ("Power BI", r"\bpower\s*bi\b"),
    ("DAX", r"\bdax\b"),
    ("Power Query", r"\bpower\s*query\b"),
    ("Tableau", r"\btableau\b"),
    ("MySQL", r"\bmysql\b"),
    ("PostgreSQL", r"\bpostgres(?:ql)?\b"),
    ("SQL", r"\bsql\b"),
    ("Python", r"\bpython\b"),
    ("Pandas", r"\bpandas\b"),
    ("NumPy", r"\bnumpy\b"),
    ("Scikit-learn", r"\bscikit[- ]learn\b|\bsklearn\b"),
    ("Excel", r"\bexcel\b"),
    ("Streamlit", r"\bstreamlit\b"),
    ("Java", r"\bjava\b"),
    ("FastAPI", r"\bfastapi\b"),
    ("Data Cleaning", r"\bclean(?:ed|ing)?\b"),
    ("EDA", r"\beda\b|\bexploratory\b"),
    ("ETL", r"\betl\b|\bpipeline\b"),
    ("KPI Reporting", r"\bkpi\b|\breporting\b|\bdashboard\b"),
    ("Statistical Analysis", r"\bstatistic(?:s|al)\b"),
    ("Forecasting", r"\bforecast(?:ing)?\b"),
    ("Git", r"\bgit\b"),
)


def _append_role_tools_used_lines(lines: list[str]) -> list[str]:
    """Append an italicized 'Tools used: ...' keyword line at the end of each experience/internship role."""
    if not lines:
        return lines

    groups: list[tuple[list[str], list[str]]] = []
    cur_headers: list[str] = []
    cur_bullets: list[str] = []
    has_tools_line = False

    def _flush_role() -> None:
        nonlocal cur_headers, cur_bullets, has_tools_line
        if not cur_headers and not cur_bullets:
            return
        if cur_bullets and not has_tools_line:
            blob = " ".join(cur_headers + cur_bullets)
            tools_found: list[str] = []
            for label, pat in _ROLE_TOOLS_CATALOG:
                if label == "SQL" and any(t in {"MySQL", "PostgreSQL"} for t in tools_found):
                    continue
                if re.search(pat, blob, re.I):
                    tools_found.append(label)
            tools_deduped = deduplicate_preserve_order(tools_found)
            if tools_deduped:
                cur_bullets.append(f"Tools used: {', '.join(tools_deduped[:7])}")
        groups.append((cur_headers, cur_bullets))
        cur_headers = []
        cur_bullets = []
        has_tools_line = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("tools used:"):
            has_tools_line = True
            cur_bullets.append(stripped)
        elif is_bullet_line(stripped):
            cur_bullets.append(stripped)
        else:
            if cur_bullets:
                _flush_role()
            cur_headers.append(stripped)

    _flush_role()

    out: list[str] = []
    for hdrs, blts in groups:
        out.extend(hdrs)
        out.extend(blts)
    return out


def build_optimized_resume_content(
    resume: ParsedResume,
    jd: ParsedJobDescription | None,
    job_match: JobMatchResult | None,
    rewrites: list[BulletRewrite],
    confirmations: UserConfirmations,
    summary_text: str = "",
    grammar_issues: list[GrammarIssue] | None = None,
) -> OptimizedResumeContent:
    """Assemble reviewed, job-prioritized resume content strictly from verified facts."""
    contact = resume.contact
    header_name = contact.name or "Candidate Name"

    contact_parts: list[str] = []
    contact_links: dict[str, str] = {}
    seen_contact_keys: set[str] = set()

    def _add_contact_item(label: str, href: str = "") -> None:
        key = label.strip().lower()
        if not label.strip() or key in seen_contact_keys:
            return
        seen_contact_keys.add(key)
        contact_parts.append(label.strip())
        if href:
            contact_links[label.strip()] = href

    if contact.emails:
        email_addr = contact.emails[0].strip()
        _add_contact_item(email_addr, f"mailto:{email_addr}")
    if contact.phones:
        _add_contact_item(contact.phones[0].strip())

    # Strictly personal profile URLs only (never project repo URLs or project app URLs).
    linkedin_candidates = list(contact.linkedin_urls)
    if confirmations.profile_linkedin_url:
        linkedin_candidates.append(confirmations.profile_linkedin_url)
    for li in linkedin_candidates:
        li_url = ensure_https_url(li)
        if li_url and "linkedin.com" in li_url.lower():
            _add_contact_item("LinkedIn", li_url)
            break

    github_candidates = list(contact.github_urls)
    if confirmations.profile_github_url:
        github_candidates.append(confirmations.profile_github_url)
    for gh in github_candidates:
        gh_url = ensure_https_url(gh)
        if gh_url and is_github_profile_url(gh_url):
            _add_contact_item("GitHub", gh_url)
            break

    for pf in contact.portfolio_urls:
        pf_url = ensure_https_url(pf)
        if (
            pf_url
            and "linkedin.com" not in pf_url.lower()
            and "github.com" not in pf_url.lower()
            and not is_project_deployment_url(pf_url)
        ):
            _add_contact_item("Portfolio", pf_url)
            break

    extra_contact_raw = (confirmations.smart_question_answers.get("sq_contact_links") or "").strip()
    if extra_contact_raw and extra_contact_raw.lower() not in {"no", "none", "n/a", "na"}:
        for piece in [p.strip() for p in re.split(r"[|,\n]+", extra_contact_raw) if p.strip()]:
            low_p = piece.lower()
            if "@" in piece and EMAIL_RE.fullmatch(piece):
                _add_contact_item(piece, f"mailto:{piece}")
            elif "linkedin.com" in low_p:
                _add_contact_item("LinkedIn", ensure_https_url(piece))
            elif "github.com" in low_p:
                norm_gh = ensure_https_url(piece)
                if is_github_profile_url(norm_gh):
                    _add_contact_item("GitHub", norm_gh)
            elif ("." in piece or low_p.startswith("http")) and not is_project_deployment_url(piece):
                _add_contact_item("Portfolio", ensure_https_url(piece))
            elif not ("." in piece or low_p.startswith("http")):
                _add_contact_item(piece)

    contact_line = " | ".join(contact_parts)
    original_summary = " ".join(resume.sections.get("summary", [])).strip()
    if confirmations.accepted_summary:
        final_summary = (confirmations.custom_summary or summary_text or original_summary).strip()
    else:
        final_summary = original_summary

    g_issues = grammar_issues or []
    accepted_grammar = {orig.lower() for orig in confirmations.accepted_grammar_originals}
    if final_summary and g_issues:
        final_summary = _apply_grammar_fixes(final_summary, g_issues, accepted_grammar)
    seen_acronyms: set[str] = set()
    if confirmations.accepted_summary and final_summary:
        final_summary = clean_summary_text(final_summary)
        if jd and jd.job_title:
            final_summary = inject_target_role_in_first_sentence(final_summary, jd.job_title)
        final_summary = expand_ats_acronyms_first_mention(final_summary, seen_acronyms)

    skills = extract_verified_skills(resume, job_match, jd, confirmations)
    categorized_skills = categorize_skills_for_ats(skills)
    experience_lines = _rewrite_section_lines(
        resume.sections.get("experience", []), rewrites, confirmations, g_issues
    )
    internship_lines = _rewrite_section_lines(
        resume.sections.get("internships", []), rewrites, confirmations, g_issues
    )
    raw_project_lines = _rewrite_section_lines(
        resume.sections.get("projects", []), rewrites, confirmations, g_issues
    )
    project_lines, project_links = _format_project_lines_and_links(
        raw_project_lines, resume, confirmations
    )

    # Also weave descriptive Smart Question skill details (e.g., where a verified tool was used) into Projects/Internships/Experience.
    negative_ans_re = re.compile(r"^(?:no\b|none\b|n/?a\b|not\s+|never\b|haven't\b|don't\b)", re.I)
    for qid, ans in confirmations.smart_question_answers.items():
        if not qid.startswith("sq_skill_"):
            continue
        cleaned_ans = strip_bullet_prefix((ans or "").strip())
        if not cleaned_ans or negative_ans_re.match(cleaned_ans):
            continue
        if len(cleaned_ans.split()) >= 4:
            formatted = cleaned_ans[0].upper() + cleaned_ans[1:]
            if not formatted.endswith("."):
                formatted += "."
            bullet_line = f"• {formatted}"
            low_ans = cleaned_ans.lower()
            target_list = (
                internship_lines
                if "intern" in low_ans
                else (experience_lines if any(w in low_ans for w in ("company", "job", "client", "office")) else project_lines)
            )
            if not any(cleaned_ans.lower() in existing.lower() for existing in target_list):
                target_list.append(bullet_line)

    # Preserve education, certifications, and achievements verbatim (with optional approved grammar fix).
    education_lines = [
        _apply_grammar_fixes(line.strip(), g_issues, accepted_grammar)
        for line in resume.sections.get("education", [])
        if line.strip()
    ]
    qual_answer = (confirmations.smart_question_answers.get("sq_qualification_1") or "").strip()
    if qual_answer and qual_answer.lower() not in {"no", "none", "n/a", "na"}:
        if qual_answer not in education_lines:
            education_lines.append(qual_answer)
    certifications_lines = [
        _apply_grammar_fixes(line.strip(), g_issues, accepted_grammar)
        for line in resume.sections.get("certifications", [])
        if line.strip()
    ]
    cert_answer = (confirmations.smart_question_answers.get("sq_certifications") or "").strip()
    if cert_answer and cert_answer.lower() not in {"no", "none", "n/a", "na"}:
        for item in [c.strip() for c in re.split(r"[;\n]+", cert_answer) if c.strip()]:
            if item not in certifications_lines:
                certifications_lines.append(f"• {strip_bullet_prefix(item)}")

    additional_sections: dict[str, list[str]] = {}
    if resume.sections.get("achievements"):
        additional_sections["ACHIEVEMENTS"] = [
            _apply_grammar_fixes(line.strip(), g_issues, accepted_grammar)
            for line in resume.sections["achievements"]
            if line.strip()
        ]
    ach_answer = (confirmations.smart_question_answers.get("sq_achievements") or "").strip()
    if ach_answer and ach_answer.lower() not in {"no", "none", "n/a", "na"}:
        ach_list = additional_sections.setdefault("ACHIEVEMENTS", [])
        for item in [a.strip() for a in re.split(r"[;\n]+", ach_answer) if a.strip()]:
            bullet_item = f"• {strip_bullet_prefix(item)}"
            if bullet_item not in ach_list:
                ach_list.append(bullet_item)

    experience_lines = _append_role_tools_used_lines(experience_lines)
    internship_lines = _append_role_tools_used_lines(internship_lines)

    experience_lines = [
        normalize_date_ranges_en_dash(expand_ats_acronyms_first_mention(ln, seen_acronyms) if is_bullet_line(ln) else ln)
        for ln in experience_lines
    ]
    internship_lines = [
        normalize_date_ranges_en_dash(expand_ats_acronyms_first_mention(ln, seen_acronyms) if is_bullet_line(ln) else ln)
        for ln in internship_lines
    ]
    project_lines = [
        expand_ats_acronyms_first_mention(ln, seen_acronyms) if is_bullet_line(ln) else ln
        for ln in project_lines
    ]
    education_lines = [normalize_date_ranges_en_dash(ln) for ln in education_lines]
    certifications_lines = [normalize_date_ranges_en_dash(ln) for ln in certifications_lines]

    skill_check = cross_check_skills_against_bullets(skills, experience_lines, internship_lines, project_lines)

    return OptimizedResumeContent(
        header_name=header_name,
        contact_line=contact_line,
        summary=final_summary,
        skills=skills,
        categorized_skills=categorized_skills,
        unshown_skills=skill_check["undemonstrated"],
        experience_bullets=experience_lines,
        project_bullets=project_lines,
        internship_bullets=internship_lines,
        education_lines=education_lines,
        certifications_lines=certifications_lines,
        additional_sections=additional_sections,
        project_links=project_links,
        contact_links=contact_links,
    )


def _fit_docx_style_profile(content: OptimizedResumeContent) -> dict[str, float]:
    """Select compact font sizes and margins so the generated DOCX stays on 1 single page."""
    skills_block = (
        " ".join(content.categorized_skills)
        if getattr(content, "categorized_skills", None)
        else ", ".join(content.skills)
    )
    all_text_parts = [
        content.header_name,
        content.contact_line,
        content.summary,
        skills_block,
        *content.experience_bullets,
        *content.internship_bullets,
        *content.project_bullets,
        *content.education_lines,
        *content.certifications_lines,
    ]
    for sec_lines in content.additional_sections.values():
        all_text_parts.extend(sec_lines)

    total_words = len(" ".join(all_text_parts).split())
    total_lines = sum(
        1 for part in all_text_parts[4:] if part.strip()
    )

    if total_words <= 270 and total_lines <= 15:
        return {
            "body_pt": 10.0, "name_pt": 15.0, "contact_pt": 9.0, "heading_pt": 10.5,
            "margin_tb": 0.48, "margin_lr": 0.55, "head_before": 7.0, "head_after": 2.0,
            "item_after": 1.5, "line_spacing": 1.10,
        }
    if total_words <= 380 and total_lines <= 22:
        return {
            "body_pt": 9.5, "name_pt": 14.0, "contact_pt": 8.5, "heading_pt": 10.0,
            "margin_tb": 0.40, "margin_lr": 0.50, "head_before": 5.0, "head_after": 1.5,
            "item_after": 1.0, "line_spacing": 1.06,
        }
    if total_words <= 490 and total_lines <= 28:
        return {
            "body_pt": 9.0, "name_pt": 13.5, "contact_pt": 8.2, "heading_pt": 9.5,
            "margin_tb": 0.36, "margin_lr": 0.45, "head_before": 4.0, "head_after": 1.0,
            "item_after": 0.5, "line_spacing": 1.03,
        }
    return {
        "body_pt": 8.5, "name_pt": 13.0, "contact_pt": 8.0, "heading_pt": 9.0,
        "margin_tb": 0.32, "margin_lr": 0.42, "head_before": 3.0, "head_after": 1.0,
        "item_after": 0.0, "line_spacing": 1.00,
    }


def _add_section_heading(doc: docx.Document, title: str, profile: dict[str, float]) -> None:
    """Add a standard ATS-friendly heading with a clean bottom rule (no tables)."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(profile["head_before"])
    p.paragraph_format.space_after = Pt(profile["head_after"])
    p.paragraph_format.keep_with_next = True

    run = p.add_run(title.upper())
    run.bold = True
    run.font.name = "Calibri"
    run.font.size = Pt(profile["heading_pt"])
    run.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)

    pPr = p._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "1F3A5F")
    pBdr.append(bottom)
    pPr.append(pBdr)


def _add_docx_hyperlink(
    paragraph: docx.text.paragraph.Paragraph,
    text: str,
    url: str,
    font_size_pt: float,
    bold: bool = False,
) -> None:
    """Insert a genuine clickable OpenXML w:hyperlink into a Word paragraph."""
    r_id = paragraph.part.relate_to(url, DOCX_REL_TYPE.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    new_run = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")

    rFonts = OxmlElement("w:rFonts")
    rFonts.set(qn("w:ascii"), "Calibri")
    rFonts.set(qn("w:hAnsi"), "Calibri")
    rPr.append(rFonts)

    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(int(round(font_size_pt * 2))))
    rPr.append(sz)
    szCs = OxmlElement("w:szCs")
    szCs.set(qn("w:val"), str(int(round(font_size_pt * 2))))
    rPr.append(szCs)

    if bold:
        rPr.append(OxmlElement("w:b"))

    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1155CC")
    rPr.append(color)

    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rPr.append(underline)

    text_el = OxmlElement("w:t")
    text_el.set(qn("xml:space"), "preserve")
    text_el.text = text

    new_run.append(rPr)
    new_run.append(text_el)
    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)


def _add_docx_runs_with_links(
    paragraph: docx.text.paragraph.Paragraph,
    text: str,
    font_size_pt: float,
    bold: bool = False,
    base_color: RGBColor | None = None,
) -> None:
    """Append plain runs and clickable w:hyperlink elements for any URLs/emails in text."""
    pos = 0
    for match in _INLINE_LINK_RE.finditer(text):
        if match.start() > pos:
            run = paragraph.add_run(text[pos : match.start()])
            run.bold = bold
            run.font.name = "Calibri"
            run.font.size = Pt(font_size_pt)
            if base_color is not None:
                run.font.color.rgb = base_color
        raw_tok = match.group(0).rstrip(".,;:)")
        trail = match.group(0)[len(raw_tok) :]
        url = ensure_https_url(raw_tok)
        if url:
            display_tok = url if (raw_tok.lower().startswith(("http", "www.")) or "/" in raw_tok) else raw_tok
            _add_docx_hyperlink(paragraph, display_tok, url, font_size_pt, bold=bold)
        else:
            run = paragraph.add_run(raw_tok)
            run.bold = bold
            run.font.name = "Calibri"
            run.font.size = Pt(font_size_pt)
            if base_color is not None:
                run.font.color.rgb = base_color
        if trail:
            t_run = paragraph.add_run(trail)
            t_run.bold = bold
            t_run.font.name = "Calibri"
            t_run.font.size = Pt(font_size_pt)
            if base_color is not None:
                t_run.font.color.rgb = base_color
        pos = match.end()
    if pos < len(text):
        run = paragraph.add_run(text[pos:])
        run.bold = bold
        run.font.name = "Calibri"
        run.font.size = Pt(font_size_pt)
        if base_color is not None:
            run.font.color.rgb = base_color


def _add_section_lines(
    doc: docx.Document,
    lines: list[str],
    profile: dict[str, float],
    project_links: dict[str, str] | None = None,
) -> None:
    """Render bullets as Word list items and subheaders as clean bold lines with clickable links."""
    for line in lines:
        text = line.strip()
        if not text:
            continue
        if is_bullet_line(text):
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(profile["item_after"])
            p.paragraph_format.line_spacing = profile["line_spacing"]
            _add_docx_runs_with_links(p, strip_bullet_prefix(text), profile["body_pt"], bold=False)
        elif text.lower().startswith("tools used:"):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0.5)
            p.paragraph_format.space_after = Pt(profile["item_after"] + 1.0)
            p.paragraph_format.line_spacing = profile["line_spacing"]
            t_run = p.add_run(text)
            t_run.italic = True
            t_run.font.name = "Calibri"
            t_run.font.size = Pt(max(8.0, profile["body_pt"] - 0.5))
            t_run.font.color.rgb = RGBColor(0x37, 0x41, 0x51)
        else:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(0.5)
            p.paragraph_format.line_spacing = profile["line_spacing"]
            prefix, url = _split_project_header_and_url(text, project_links)
            if url:
                run = p.add_run(f"{prefix} | ")
                run.bold = True
                run.font.name = "Calibri"
                run.font.size = Pt(profile["body_pt"])
                _add_docx_hyperlink(p, "Link", url, profile["body_pt"], bold=True)
            else:
                _add_docx_runs_with_links(p, text, profile["body_pt"], bold=True)


def generate_ats_docx(content: OptimizedResumeContent) -> bytes:
    """Generate a 1-page, single-column, ATS-safe DOCX document without tables, graphics, or headers."""
    doc = docx.Document()
    profile = _fit_docx_style_profile(content)

    # Compact margins so resume fits cleanly on 1 page; no document headers or footers.
    for section in doc.sections:
        section.top_margin = Inches(profile["margin_tb"])
        section.bottom_margin = Inches(profile["margin_tb"])
        section.left_margin = Inches(profile["margin_lr"])
        section.right_margin = Inches(profile["margin_lr"])

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(profile["body_pt"])

    # Candidate Name (in main body, never in Word header)
    name_p = doc.add_paragraph()
    name_p.paragraph_format.space_before = Pt(0)
    name_p.paragraph_format.space_after = Pt(1)
    name_run = name_p.add_run(content.header_name)
    name_run.bold = True
    name_run.font.name = "Calibri"
    name_run.font.size = Pt(profile["name_pt"])
    name_run.font.color.rgb = RGBColor(0x11, 0x18, 0x27)

    if content.contact_line:
        contact_p = doc.add_paragraph()
        contact_p.paragraph_format.space_before = Pt(0)
        contact_p.paragraph_format.space_after = Pt(3)
        contact_segs = [s.strip() for s in content.contact_line.split("|") if s.strip()]
        for idx, seg in enumerate(contact_segs):
            if idx > 0:
                sep_run = contact_p.add_run(" | ")
                sep_run.font.name = "Calibri"
                sep_run.font.size = Pt(profile["contact_pt"])
                sep_run.font.color.rgb = RGBColor(0x4B, 0x55, 0x63)
            mapped_url = (content.contact_links or {}).get(seg, "")
            if mapped_url:
                _add_docx_hyperlink(contact_p, seg, ensure_https_url(mapped_url), profile["contact_pt"])
            else:
                _add_docx_runs_with_links(
                    contact_p,
                    seg,
                    profile["contact_pt"],
                    bold=False,
                    base_color=RGBColor(0x4B, 0x55, 0x63),
                )

    if content.summary:
        _add_section_heading(doc, "Professional Summary", profile)
        sum_p = doc.add_paragraph()
        sum_p.paragraph_format.space_after = Pt(2)
        sum_p.paragraph_format.line_spacing = profile["line_spacing"]
        sum_run = sum_p.add_run(content.summary)
        sum_run.font.name = "Calibri"
        sum_run.font.size = Pt(profile["body_pt"])

    if getattr(content, "categorized_skills", None):
        _add_section_heading(doc, "Skills", profile)
        for cat_line in content.categorized_skills:
            sk_p = doc.add_paragraph()
            sk_p.paragraph_format.space_before = Pt(0)
            sk_p.paragraph_format.space_after = Pt(max(0.5, profile["item_after"]))
            sk_p.paragraph_format.line_spacing = profile["line_spacing"]
            if ":" in cat_line:
                cat_lbl, cat_rest = cat_line.split(":", 1)
                r_lbl = sk_p.add_run(f"{cat_lbl.strip()}: ")
                r_lbl.bold = True
                r_lbl.font.name = "Calibri"
                r_lbl.font.size = Pt(profile["body_pt"])
                r_rest = sk_p.add_run(cat_rest.strip())
                r_rest.font.name = "Calibri"
                r_rest.font.size = Pt(profile["body_pt"])
            else:
                r_all = sk_p.add_run(cat_line)
                r_all.font.name = "Calibri"
                r_all.font.size = Pt(profile["body_pt"])
    elif content.skills:
        _add_section_heading(doc, "Skills", profile)
        sk_p = doc.add_paragraph()
        sk_p.paragraph_format.space_after = Pt(2)
        sk_p.paragraph_format.line_spacing = profile["line_spacing"]
        sk_run = sk_p.add_run(", ".join(content.skills))
        sk_run.font.name = "Calibri"
        sk_run.font.size = Pt(profile["body_pt"])

    if content.experience_bullets:
        _add_section_heading(doc, "Experience", profile)
        _add_section_lines(doc, content.experience_bullets, profile)

    if content.internship_bullets:
        _add_section_heading(doc, "Internships", profile)
        _add_section_lines(doc, content.internship_bullets, profile)

    if content.project_bullets:
        _add_section_heading(doc, "Projects", profile)
        _add_section_lines(doc, content.project_bullets, profile, project_links=content.project_links)

    if content.education_lines:
        _add_section_heading(doc, "Education", profile)
        _add_section_lines(doc, content.education_lines, profile)

    if content.certifications_lines:
        _add_section_heading(doc, "Certifications", profile)
        _add_section_lines(doc, content.certifications_lines, profile)

    for sec_title, sec_lines in content.additional_sections.items():
        if sec_lines:
            _add_section_heading(doc, sec_title, profile)
            _add_section_lines(doc, sec_lines, profile)

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _html_inline_links(text: str) -> str:
    """Escape HTML safely and wrap any inline URLs/emails in clickable <a> tags."""
    if not text:
        return ""
    out: list[str] = []
    pos = 0
    for match in _INLINE_LINK_RE.finditer(text):
        if match.start() > pos:
            out.append(html.escape(text[pos : match.start()]))
        raw_tok = match.group(0).rstrip(".,;:)")
        trail = match.group(0)[len(raw_tok) :]
        url = ensure_https_url(raw_tok)
        if url:
            display_tok = url if (raw_tok.lower().startswith(("http", "www.")) or "/" in raw_tok) else raw_tok
            out.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(display_tok)}</a>')
        else:
            out.append(html.escape(raw_tok))
        if trail:
            out.append(html.escape(trail))
        pos = match.end()
    if pos < len(text):
        out.append(html.escape(text[pos:]))
    return "".join(out)


def _html_contact_line(contact_line: str, contact_links: dict[str, str] | None = None) -> str:
    """Render contact line segments with clickable mailto:/https:// hyperlinks."""
    c_links = contact_links or {}
    rendered: list[str] = []
    for seg in [s.strip() for s in contact_line.split("|") if s.strip()]:
        if seg in c_links and c_links[seg]:
            url = ensure_https_url(c_links[seg])
            rendered.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(seg)}</a>')
        else:
            rendered.append(_html_inline_links(seg))
    return " | ".join(rendered)


def _html_section_block(
    title: str,
    lines: list[str],
    project_links: dict[str, str] | None = None,
) -> str:
    """Render one ATS-safe HTML section block with clickable links for PyMuPDF Story PDF export."""
    if not lines:
        return ""
    parts = [f"<h2>{html.escape(title.upper())}</h2>"]
    in_list = False
    for line in lines:
        text = line.strip()
        if not text:
            continue
        if is_bullet_line(text):
            if not in_list:
                parts.append("<ul>")
                in_list = True
            parts.append(f"<li>{_html_inline_links(strip_bullet_prefix(text))}</li>")
        elif text.lower().startswith("tools used:"):
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f"<p class='tools'><i>{html.escape(text)}</i></p>")
        else:
            if in_list:
                parts.append("</ul>")
                in_list = False
            prefix, url = _split_project_header_and_url(text, project_links)
            if url:
                parts.append(
                    f"<p class='sub'><b>{html.escape(prefix)} | "
                    f'<a href="{html.escape(url, quote=True)}">Link</a></b></p>'
                )
            else:
                parts.append(f"<p class='sub'><b>{_html_inline_links(text)}</b></p>")
    if in_list:
        parts.append("</ul>")
    return "\n".join(parts)


def generate_ats_pdf(content: OptimizedResumeContent) -> bytes:
    """Generate a 1-page, single-column, text-selectable ATS-friendly PDF with real clickable URI links."""
    sections_html: list[str] = [
        f"<h1>{html.escape(content.header_name)}</h1>",
    ]
    if content.contact_line:
        sections_html.append(
            f"<p class='contact'>{_html_contact_line(content.contact_line, content.contact_links)}</p>"
        )
    if content.summary:
        sections_html.append(
            f"<h2>PROFESSIONAL SUMMARY</h2><p>{_html_inline_links(content.summary)}</p>"
        )
    if getattr(content, "categorized_skills", None):
        sk_rows: list[str] = []
        for cat_line in content.categorized_skills:
            if ":" in cat_line:
                cat_lbl, cat_rest = cat_line.split(":", 1)
                sk_rows.append(f"<p class='skill-row'><b>{html.escape(cat_lbl.strip())}:</b> {html.escape(cat_rest.strip())}</p>")
            else:
                sk_rows.append(f"<p class='skill-row'>{html.escape(cat_line)}</p>")
        sections_html.append(f"<h2>SKILLS</h2>{''.join(sk_rows)}")
    elif content.skills:
        sections_html.append(
            f"<h2>SKILLS</h2><p>{html.escape(', '.join(content.skills))}</p>"
        )
    sections_html.append(_html_section_block("Experience", content.experience_bullets))
    sections_html.append(_html_section_block("Internships", content.internship_bullets))
    sections_html.append(_html_section_block("Projects", content.project_bullets, content.project_links))
    sections_html.append(_html_section_block("Education", content.education_lines))
    sections_html.append(_html_section_block("Certifications", content.certifications_lines))
    for sec_title, sec_lines in content.additional_sections.items():
        sections_html.append(_html_section_block(sec_title, sec_lines))

    inner_html = "".join(sections_html)
    mediabox = pymupdf.paper_rect("letter")

    # Progressive compaction tiers to guarantee a clean 1-page ATS resume.
    tiers = (
        (10.0, 15.0, 10.5, 9.0, 40, 34, 1.30, 7, 3),
        (9.5, 14.0, 10.0, 8.6, 36, 30, 1.24, 6, 2),
        (9.0, 13.5, 9.5, 8.2, 34, 26, 1.18, 5, 2),
        (8.5, 13.0, 9.0, 8.0, 30, 24, 1.14, 4, 1.5),
        (8.0, 12.5, 8.5, 7.6, 26, 20, 1.10, 3.5, 1),
        (7.5, 12.0, 8.0, 7.2, 24, 18, 1.08, 3, 1),
    )

    last_bytes = b""
    for body_pt, h1_pt, h2_pt, contact_pt, mx, my, lh, h2_top, gap_pt in tiers:
        html_body = f"""
        <html>
        <head>
        <style>
            body {{ font-family: sans-serif; font-size: {body_pt}pt; color: #111827; line-height: {lh}; }}
            h1 {{ font-size: {h1_pt}pt; margin: 0 0 2pt 0; color: #111827; }}
            .contact {{ font-size: {contact_pt}pt; color: #4b5563; margin: 0 0 4pt 0; }}
            h2 {{ font-size: {h2_pt}pt; color: #1f3a5f; border-bottom: 1pt solid #1f3a5f;
                  padding-bottom: 1.5pt; margin: {h2_top}pt 0 {gap_pt}pt 0; letter-spacing: 0.3pt; }}
            p {{ margin: 0 0 {gap_pt}pt 0; }}
            .sub {{ margin: {gap_pt + 1}pt 0 1pt 0; }}
            .tools {{ margin: 0 0 {gap_pt}pt 0; color: #374151; font-size: {max(7.0, body_pt - 0.4)}pt; }}
            .skill-row {{ margin: 0 0 {max(0.5, gap_pt - 0.5)}pt 0; }}
            ul {{ margin: 1pt 0 {gap_pt}pt 13pt; padding: 0; }}
            li {{ margin: 0 0 1.5pt 0; }}
            a {{ color: #1155cc; text-decoration: underline; }}
        </style>
        </head>
        <body>{inner_html}</body>
        </html>
        """
        story = pymupdf.Story(html=html_body)
        where = mediabox + (mx, my, -mx, -my)
        page_counter = 0

        def _rectfn(rect_num: int, filled: int):
            nonlocal page_counter
            if rect_num == 0:
                page_counter += 1
                return mediabox, where, None
            page_counter += 1
            return None, None, None

        doc = story.write_with_links(_rectfn)
        try:
            last_bytes = doc.tobytes()
            if page_counter <= 1 and doc.page_count <= 1:
                return last_bytes
        finally:
            doc.close()

    return last_bytes
