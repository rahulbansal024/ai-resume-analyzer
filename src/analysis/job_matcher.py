"""Compares a parsed resume against a structured job description."""

from __future__ import annotations

import re

from src.analysis.scoring import calculate_job_match_scores
from src.models import (
    JobMatchResult,
    ParsedJobDescription,
    ParsedResume,
    SkillMatchItem,
)
from src.utils.text_utils import deduplicate_preserve_order, normalize_skill, skill_in_text

# Related skill clusters used ONLY for partial (0.5x) matches, never counted as full matches.
RELATED_SKILL_CLUSTERS: dict[str, set[str]] = {
    "aws": {"cloud", "azure", "gcp", "s3", "ec2", "lambda"},
    "azure": {"cloud", "aws", "gcp"},
    "gcp": {"cloud", "aws", "azure", "bigquery"},
    "postgresql": {"sql", "mysql", "sqlite", "database"},
    "mysql": {"sql", "postgresql", "sqlite", "database"},
    "sql": {"postgresql", "mysql", "sqlite", "bigquery", "snowflake"},
    "power bi": {"tableau", "looker", "data visualization", "dashboards"},
    "tableau": {"power bi", "looker", "data visualization", "dashboards"},
    "scikit-learn": {"machine learning", "pandas", "numpy"},
    "tensorflow": {"pytorch", "deep learning", "keras"},
    "pytorch": {"tensorflow", "deep learning"},
    "fastapi": {"flask", "django", "rest api", "python"},
    "flask": {"fastapi", "django", "rest api", "python"},
    "django": {"fastapi", "flask", "rest api", "python"},
    "docker": {"kubernetes", "containers", "devops", "ci/cd"},
    "kubernetes": {"docker", "containers", "devops"},
    "spark": {"pyspark", "etl", "data pipeline", "hadoop"},
    "large language models": {"nlp", "natural language processing", "ollama", "rag", "prompt engineering"},
    "natural language processing": {"large language models", "text mining", "spacy", "nltk"},
}

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "have",
    "will", "work", "team", "using", "across", "within", "such", "able", "strong",
    "experience", "knowledge", "skills", "ability", "including", "related", "years",
    "year", "role", "build", "create", "support", "ensure", "good", "required",
}


def _evaluate_single_skill(
    skill: str,
    category: str,
    resume_lower: str,
) -> SkillMatchItem:
    """Classify a single skill as matched, partial, or missing with evidence."""
    found, variant = skill_in_text(skill, resume_lower)
    if found:
        return SkillMatchItem(
            skill=skill,
            category=category,
            status="matched",
            evidence=f"Found '{variant}' in resume.",
        )

    canonical = normalize_skill(skill)
    for related in sorted(RELATED_SKILL_CLUSTERS.get(canonical, set())):
        rel_found, rel_variant = skill_in_text(related, resume_lower)
        if rel_found:
            return SkillMatchItem(
                skill=skill,
                category=category,
                status="partial",
                evidence=f"Related skill '{rel_variant}' found in resume.",
            )

    # Multi-word phrase partial token match (e.g., "data modeling" -> "data").
    tokens = [t for t in re.findall(r"[a-z0-9+#.]{3,}", canonical) if t not in STOPWORDS]
    if len(tokens) >= 2:
        hits = [t for t in tokens if skill_in_text(t, resume_lower)[0]]
        if len(hits) >= max(1, len(tokens) // 2) and len(hits) < len(tokens):
            return SkillMatchItem(
                skill=skill,
                category=category,
                status="partial",
                evidence=f"Partial phrase overlap ({', '.join(hits)}).",
            )

    return SkillMatchItem(
        skill=skill,
        category=category,
        status="missing",
        evidence="Not detected in resume.",
    )


def _compute_text_overlap_ratio(items: list[str], resume_lower: str) -> float:
    """Measure meaningful concept overlap between JD statements and resume text."""
    if not items:
        return 0.6  # Neutral baseline when JD omits explicit section items.

    resume_tokens = set(re.findall(r"[a-z0-9+#.]{3,}", resume_lower)) - STOPWORDS
    scores: list[float] = []
    for item in items:
        item_tokens = [
            t for t in re.findall(r"[a-z0-9+#.]{3,}", item.lower()) if t not in STOPWORDS
        ]
        if not item_tokens:
            continue
        overlap = sum(1 for t in set(item_tokens) if t in resume_tokens) / len(set(item_tokens))
        scores.append(min(1.0, overlap * 1.5))  # 67% token match counts as full alignment.

    if not scores:
        return 0.6
    return sum(scores) / len(scores)


def _evaluate_qualifications(
    qualifications: list[str],
    resume_lower: str,
) -> tuple[list[str], list[str]]:
    """Identify which JD qualification statements are supported vs. missing in the resume."""
    if not qualifications:
        return [], []

    resume_tokens = set(re.findall(r"[a-z0-9+#.]{3,}", resume_lower)) - STOPWORDS
    matched_q: list[str] = []
    gap_q: list[str] = []
    for qual in qualifications:
        q_tokens = [
            t for t in re.findall(r"[a-z0-9+#.]{3,}", qual.lower()) if t not in STOPWORDS
        ]
        if not q_tokens:
            continue
        overlap = sum(1 for t in set(q_tokens) if t in resume_tokens) / len(set(q_tokens))
        if overlap >= 0.45:
            matched_q.append(qual)
        else:
            gap_q.append(qual)
    return matched_q, gap_q


def analyze_job_match(resume: ParsedResume, jd: ParsedJobDescription) -> JobMatchResult:
    """Compare a resume against a job description and compute a transparent JobMatchResult."""
    resume_lower = resume.cleaned_text.lower()

    matched_skills: list[SkillMatchItem] = []
    partial_skills: list[SkillMatchItem] = []
    missing_skills: list[SkillMatchItem] = []

    seen_skills: set[str] = set()
    for category, skill_list in (("required", jd.required_skills), ("preferred", jd.preferred_skills)):
        for skill in skill_list:
            key = normalize_skill(skill)
            if not key or key in seen_skills:
                continue
            seen_skills.add(key)

            item = _evaluate_single_skill(skill, category, resume_lower)
            if item.status == "matched":
                matched_skills.append(item)
            elif item.status == "partial":
                partial_skills.append(item)
            else:
                missing_skills.append(item)

    matched_keywords: list[str] = []
    missing_keywords: list[str] = []
    for kw in deduplicate_preserve_order(jd.keywords + jd.required_skills + jd.preferred_skills):
        found, _ = skill_in_text(kw, resume_lower)
        if found:
            matched_keywords.append(kw)
        else:
            missing_keywords.append(kw)

    responsibility_ratio = _compute_text_overlap_ratio(jd.responsibilities, resume_lower)
    qualification_ratio = _compute_text_overlap_ratio(jd.qualifications, resume_lower)
    matched_q, gap_q = _evaluate_qualifications(jd.qualifications, resume_lower)

    result = calculate_job_match_scores(
        matched_skills=matched_skills,
        partial_skills=partial_skills,
        missing_skills=missing_skills,
        matched_keywords=deduplicate_preserve_order(matched_keywords),
        missing_keywords=deduplicate_preserve_order(missing_keywords),
        responsibility_ratio=responsibility_ratio,
        qualification_ratio=qualification_ratio,
    )
    result.matched_qualifications = matched_q
    result.qualification_gaps = gap_q
    return result
