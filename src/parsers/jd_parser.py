"""Job description parser combining deterministic rules and optional local Ollama."""

from __future__ import annotations

import re

from src.ai.ollama_client import OllamaClient, OllamaError
from src.ai.prompts import build_jd_extraction_prompt
from src.models import ParsedJobDescription
from src.utils.text_utils import (
    SKILL_ALIASES,
    clean_text,
    deduplicate_preserve_order,
    extract_lines,
    skill_in_text,
    strip_bullet_prefix,
)

# Common domain/technical skills beyond SKILL_ALIASES for deterministic JD scanning.
EXTENDED_TECH_TERMS: tuple[str, ...] = (
    "ci/cd", "agile", "scrum", "linux", "bash", "airflow", "snowflake",
    "bigquery", "hadoop", "dbt", "looker", "jira", "devops", "mlops",
    "data modeling", "data warehousing", "a/b testing", "unit testing",
    "pytest", "oop", "microservices", "graphql", "redis", "kafka",
    "langchain", "rag", "prompt engineering", "hugging face", "ollama",
    "feature engineering", "time series", "computer vision", "scikit-learn",
    "powerpoint", "communication", "stakeholder management", "problem solving",
    "git", "github", "docker", "kubernetes", "aws", "azure", "gcp",
    "spring boot", "hibernate", "maven", "junit", "requirements gathering",
    "user stories",
)

REQUIRED_HEADING_RE = re.compile(
    r"^(?:required|requirements|must[\s-]have|minimum qualifications|basic qualifications|what you bring|required skills|technical skills|skills required)\b",
    re.I,
)
PREFERRED_HEADING_RE = re.compile(
    r"^(?:preferred|nice[\s-]to[\s-]have|bonus|desired|good to have|preferred qualifications|preferred skills)\b",
    re.I,
)
RESPONSIBILITY_HEADING_RE = re.compile(
    r"^(?:responsibilities|key responsibilities|what you will do|what you'll do|role overview|duties|job duties)\b",
    re.I,
)
QUALIFICATION_HEADING_RE = re.compile(
    r"^(?:qualifications|education|experience & education|who you are)\b",
    re.I,
)
TITLE_PREFIX_RE = re.compile(
    r"^(?:job title|role|position|title)\s*[:\-]\s*(.+)$",
    re.I,
)
YEARS_QUAL_RE = re.compile(
    r"\b\d+\+?\s*(?:years?|yrs?)\s+of\s+[^.,;\n]+|\b(?:bachelor|master|phd|b\.tech|b\.e\.|m\.tech|m\.s\.|degree)\b[^.\n]*",
    re.I,
)


class JDParseError(Exception):
    """Raised when the provided job description text is invalid or too short."""


def _known_skill_catalog() -> list[str]:
    """Return canonical skill names plus extended tech terms."""
    catalog = list(SKILL_ALIASES.keys()) + list(EXTENDED_TECH_TERMS)
    return deduplicate_preserve_order(catalog)


def _scan_skills_in_text(text: str) -> list[str]:
    """Find known canonical skills appearing in a text block."""
    lowered = (text or "").lower()
    found: list[str] = []
    for skill in _known_skill_catalog():
        matched, _ = skill_in_text(skill, lowered)
        if matched:
            found.append(skill)
    return deduplicate_preserve_order(found)


def _extract_job_title(lines: list[str]) -> str:
    """Heuristically extract the job title from early JD lines."""
    for line in lines[:8]:
        match = TITLE_PREFIX_RE.match(line)
        if match:
            return match.group(1).strip()

    for line in lines[:4]:
        if (
            len(line.split()) <= 8
            and not REQUIRED_HEADING_RE.match(line)
            and not RESPONSIBILITY_HEADING_RE.match(line)
            and not line.endswith(".")
        ):
            return line
    return ""


def _heuristic_extract_jd(jd_text: str) -> ParsedJobDescription:
    """Deterministically parse sections, skills, and keywords from a job description."""
    cleaned = clean_text(jd_text)
    lines = extract_lines(cleaned)
    job_title = _extract_job_title(lines)

    buckets: dict[str, list[str]] = {
        "required": [],
        "preferred": [],
        "responsibilities": [],
        "qualifications": [],
        "general": [],
    }

    current_bucket = "general"
    for line in lines:
        if ":" in line:
            head_candidate, inline_rest = line.split(":", 1)
            stripped = head_candidate.strip()
        else:
            stripped = line.rstrip(":").strip()
            inline_rest = ""

        switched = False
        if PREFERRED_HEADING_RE.match(stripped):
            current_bucket = "preferred"
            switched = True
        elif REQUIRED_HEADING_RE.match(stripped):
            current_bucket = "required"
            switched = True
        elif RESPONSIBILITY_HEADING_RE.match(stripped):
            current_bucket = "responsibilities"
            switched = True
        elif QUALIFICATION_HEADING_RE.match(stripped):
            current_bucket = "qualifications"
            switched = True

        if switched:
            if inline_rest.strip():
                buckets[current_bucket].append(strip_bullet_prefix(inline_rest.strip()))
            continue

        buckets[current_bucket].append(strip_bullet_prefix(line))

    required_text = "\n".join(buckets["required"])
    preferred_text = "\n".join(buckets["preferred"])
    general_text = "\n".join(buckets["general"] + buckets["responsibilities"] + buckets["qualifications"])

    required_skills = _scan_skills_in_text(required_text)
    preferred_skills = [
        s for s in _scan_skills_in_text(preferred_text) if s not in required_skills
    ]

    # If no explicit Required section existed, treat general/qualification skills as required.
    general_skills = _scan_skills_in_text(general_text)
    if not required_skills:
        required_skills = [s for s in general_skills if s not in preferred_skills]
    else:
        for skill in general_skills:
            if skill not in required_skills and skill not in preferred_skills:
                # Check if line containing skill has preferred/bonus wording.
                if re.search(rf"(?:preferred|nice to have|bonus|plus)[^\n]*{re.escape(skill)}", cleaned, re.I):
                    preferred_skills.append(skill)

    qualifications = deduplicate_preserve_order(
        buckets["qualifications"] + YEARS_QUAL_RE.findall(cleaned)
    )[:10]

    responsibilities = deduplicate_preserve_order(buckets["responsibilities"])[:12]
    all_keywords = deduplicate_preserve_order(
        required_skills + preferred_skills + _scan_skills_in_text(cleaned)
    )

    return ParsedJobDescription(
        raw_text=cleaned,
        job_title=job_title,
        required_skills=deduplicate_preserve_order(required_skills),
        preferred_skills=deduplicate_preserve_order(preferred_skills),
        responsibilities=responsibilities,
        qualifications=qualifications,
        keywords=all_keywords,
        extraction_method="heuristic",
    )


def _filter_to_source_text(items: list[str], source_lower: str) -> list[str]:
    """Keep only extracted JD items actually supported by words in the JD text."""
    verified: list[str] = []
    for item in items:
        cleaned_item = str(item).strip()
        if not cleaned_item:
            continue
        if cleaned_item.lower() in source_lower:
            verified.append(cleaned_item)
            continue
        # For longer responsibility/qualification phrases, verify significant word overlap.
        tokens = [t for t in re.findall(r"[a-z0-9+#.]{3,}", cleaned_item.lower())]
        if tokens and sum(1 for t in tokens if t in source_lower) / len(tokens) >= 0.6:
            verified.append(cleaned_item)
    return deduplicate_preserve_order(verified)


def parse_job_description(
    jd_text: str,
    ollama_client: OllamaClient | None = None,
    model: str | None = None,
    target_role: str = "",
) -> ParsedJobDescription:
    """Parse a pasted job description into structured requirements.

    Uses fast deterministic extraction first, optionally enriched by local Ollama.
    """
    cleaned = clean_text(jd_text)
    if len(cleaned) < 30 or len(cleaned.split()) < 6:
        raise JDParseError(
            "Please paste a complete job description (at least a few sentences or bullet points)."
        )

    heuristic_jd = _heuristic_extract_jd(cleaned)
    resolved_role = (target_role or "").strip()
    if resolved_role:
        heuristic_jd.job_title = resolved_role

    if not ollama_client or not model:
        return heuristic_jd

    system_prompt, user_prompt = build_jd_extraction_prompt(cleaned)
    try:
        ai_data = ollama_client.chat_json(model=model, system_prompt=system_prompt, user_prompt=user_prompt)
    except OllamaError as exc:
        heuristic_jd.warnings.append(
            f"Ollama JD enhancement skipped ({exc}). Using local rule-based extraction."
        )
        return heuristic_jd

    source_lower = cleaned.lower()
    ai_title = str(ai_data.get("job_title", "")).strip()
    ai_required = _filter_to_source_text(ai_data.get("required_skills", []) or [], source_lower)
    ai_preferred = _filter_to_source_text(ai_data.get("preferred_skills", []) or [], source_lower)
    ai_resp = _filter_to_source_text(ai_data.get("responsibilities", []) or [], source_lower)
    ai_qual = _filter_to_source_text(ai_data.get("qualifications", []) or [], source_lower)
    ai_keywords = _filter_to_source_text(ai_data.get("keywords", []) or [], source_lower)

    merged_required = deduplicate_preserve_order(heuristic_jd.required_skills + ai_required)
    merged_preferred = [
        s for s in deduplicate_preserve_order(heuristic_jd.preferred_skills + ai_preferred)
        if s.lower() not in {r.lower() for r in merged_required}
    ]
    merged_keywords = deduplicate_preserve_order(
        merged_required + merged_preferred + heuristic_jd.keywords + ai_keywords
    )

    return ParsedJobDescription(
        raw_text=cleaned,
        job_title=resolved_role or ai_title or heuristic_jd.job_title,
        required_skills=merged_required,
        preferred_skills=merged_preferred,
        responsibilities=deduplicate_preserve_order(heuristic_jd.responsibilities + ai_resp)[:12],
        qualifications=deduplicate_preserve_order(heuristic_jd.qualifications + ai_qual)[:10],
        keywords=merged_keywords,
        extraction_method="ollama+heuristic",
        warnings=heuristic_jd.warnings,
    )
