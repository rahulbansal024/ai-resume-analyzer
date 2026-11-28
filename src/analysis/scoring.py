"""Transparent weighted scoring engine for Job Match evaluation."""

from __future__ import annotations

from src.models import JobMatchResult, SkillMatchItem


def calculate_job_match_scores(
    matched_skills: list[SkillMatchItem],
    partial_skills: list[SkillMatchItem],
    missing_skills: list[SkillMatchItem],
    matched_keywords: list[str],
    missing_keywords: list[str],
    responsibility_ratio: float,
    qualification_ratio: float,
) -> JobMatchResult:
    """Compute a transparent 0-100 Job Match score with explicit formula explanations."""
    all_skills = matched_skills + partial_skills + missing_skills
    req_items = [s for s in all_skills if s.category == "required"]
    pref_items = [s for s in all_skills if s.category == "preferred"]

    # Allocate 100 points transparently; redistribute preferred weight if JD has none.
    if req_items and pref_items:
        required_max, preferred_max, keyword_max, resp_max = 45.0, 15.0, 20.0, 20.0
    elif req_items and not pref_items:
        required_max, preferred_max, keyword_max, resp_max = 55.0, 0.0, 25.0, 20.0
    elif not req_items and pref_items:
        required_max, preferred_max, keyword_max, resp_max = 0.0, 45.0, 30.0, 25.0
    else:
        required_max, preferred_max, keyword_max, resp_max = 0.0, 0.0, 50.0, 50.0

    explanations: list[str] = []

    # Required Skills
    if req_items:
        req_matched = sum(1 for s in req_items if s.status == "matched")
        req_partial = sum(1 for s in req_items if s.status == "partial")
        req_credit = req_matched + 0.5 * req_partial
        required_score = round(required_max * (req_credit / len(req_items)), 1)
        explanations.append(
            f"Required Skills ({required_score}/{required_max} pts): "
            f"{req_matched} full + {req_partial} partial (0.5x) out of {len(req_items)} required skills."
        )
    else:
        required_score = 0.0
        explanations.append("Required Skills (0/0 pts): No distinct required skills listed; weight moved to keywords/fit.")

    # Preferred Skills
    if pref_items:
        pref_matched = sum(1 for s in pref_items if s.status == "matched")
        pref_partial = sum(1 for s in pref_items if s.status == "partial")
        pref_credit = pref_matched + 0.5 * pref_partial
        preferred_score = round(preferred_max * (pref_credit / len(pref_items)), 1)
        explanations.append(
            f"Preferred Skills ({preferred_score}/{preferred_max} pts): "
            f"{pref_matched} full + {pref_partial} partial (0.5x) out of {len(pref_items)} preferred skills."
        )
    else:
        preferred_score = 0.0
        if preferred_max == 0.0:
            explanations.append(
                "Preferred Skills (not listed in JD): 15 pts redistributed to Required Skills (+10) & Keywords (+5)."
            )

    # Keywords Alignment
    total_kw = len(matched_keywords) + len(missing_keywords)
    if total_kw > 0:
        keyword_score = round(keyword_max * (len(matched_keywords) / total_kw), 1)
        explanations.append(
            f"Domain Keywords ({keyword_score}/{keyword_max} pts): "
            f"{len(matched_keywords)}/{total_kw} extracted JD keywords present in resume."
        )
    else:
        keyword_score = round(keyword_max * 0.5, 1)
        explanations.append(
            f"Domain Keywords ({keyword_score}/{keyword_max} pts): Few distinct keywords extracted; baseline 50% assigned."
        )

    # Responsibilities & Qualifications Fit
    combined_fit = (0.7 * max(0.0, min(1.0, responsibility_ratio))) + (
        0.3 * max(0.0, min(1.0, qualification_ratio))
    )
    responsibility_score = round(resp_max * combined_fit, 1)
    explanations.append(
        f"Responsibilities & Qualifications Fit ({responsibility_score}/{resp_max} pts): "
        f"{int(responsibility_ratio * 100)}% responsibility concept overlap and "
        f"{int(qualification_ratio * 100)}% qualification signal overlap."
    )

    total_score = round(
        min(100.0, required_score + preferred_score + keyword_score + responsibility_score),
        1,
    )

    return JobMatchResult(
        total_score=total_score,
        max_score=100.0,
        required_score=required_score,
        required_max=required_max,
        preferred_score=preferred_score,
        preferred_max=preferred_max,
        keyword_score=keyword_score,
        keyword_max=keyword_max,
        responsibility_score=responsibility_score,
        responsibility_max=resp_max,
        matched_skills=matched_skills,
        partial_skills=partial_skills,
        missing_skills=missing_skills,
        matched_keywords=matched_keywords,
        missing_keywords=missing_keywords,
        score_explanation=explanations,
    )
