"""Tests ensuring strict Honesty & Fact Protection across rewrites and resume generation."""

from __future__ import annotations

from src.analysis.resume_improver import generate_bullet_rewrites
from src.generators.resume_builder import build_optimized_resume_content
from src.models import (
    ContactInfo,
    JobMatchResult,
    ParsedJobDescription,
    ParsedResume,
    ResumeLayoutStats,
    SkillMatchItem,
    UserConfirmations,
)
from src.utils.text_utils import contains_unverified_numbers


class _FabricatingOllamaClient:
    """Simulates a local LLM that tries to invent metrics and unconfirmed missing skills."""

    def chat_json(self, model: str, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> dict:
        return {
            "rewrites": [
                {
                    "id": "b1",
                    "improved": "Engineered Kubernetes microservices reducing latency by 45% for 10,000 users.",
                    "rationale": "Added metrics and cloud keywords.",
                    "needs_metric_confirmation": False,
                    "metric_prompt": "",
                }
            ]
        }


def test_contains_unverified_numbers_ignores_years_but_catches_fake_metrics() -> None:
    assert contains_unverified_numbers(
        "Built dashboard in 2025.",
        "Built dashboard in 2025.",
    ) == []
    invented = contains_unverified_numbers(
        "Built internal reporting dashboard.",
        "Built internal reporting dashboard cutting time by 35% for 500 users.",
    )
    assert "35%" in invented
    assert "500" in invented


def test_bullet_rewriter_blocks_fabricated_numbers_and_unconfirmed_skills() -> None:
    resume = ParsedResume(
        filename="r.docx",
        file_type="docx",
        raw_text="Experience\n- Worked on backend API endpoints in Python.",
        cleaned_text="Experience\n- Worked on backend API endpoints in Python.",
        lines=["Experience", "- Worked on backend API endpoints in Python."],
        bullets=["Worked on backend API endpoints in Python."],
        sections={"experience": ["• Worked on backend API endpoints in Python."]},
        detected_headings=["experience"],
        contact=ContactInfo(name="Sam"),
        layout=ResumeLayoutStats(),
    )
    jd = ParsedJobDescription(
        raw_text="Required: Python, Kubernetes",
        job_title="Backend Engineer",
        required_skills=["Python", "Kubernetes"],
        keywords=["Python", "Kubernetes"],
    )

    rewrites = generate_bullet_rewrites(
        resume=resume,
        jd=jd,
        missing_skills=["Kubernetes"],
        ollama_client=_FabricatingOllamaClient(),  # type: ignore[arg-type]
        model="phi4-mini:latest",
    )
    assert len(rewrites) == 1
    rw = rewrites[0]
    assert "45%" not in rw.improved
    assert "10,000" not in rw.improved
    assert "kubernetes" not in rw.improved.lower()
    assert rw.fact_warning != ""
    assert rw.needs_metric_confirmation is True


def test_unconfirmed_missing_skills_are_never_added_to_optimized_resume() -> None:
    resume = ParsedResume(
        filename="r.docx",
        file_type="docx",
        raw_text="Skills\nPython, SQL",
        cleaned_text="Skills\nPython, SQL",
        lines=["Skills", "Python, SQL"],
        bullets=[],
        sections={"skills": ["Python, SQL"]},
        detected_headings=["skills"],
        contact=ContactInfo(name="Sam", emails=["sam@example.com"]),
        layout=ResumeLayoutStats(),
    )
    jd = ParsedJobDescription(
        raw_text="Required: Python, SQL, Docker",
        required_skills=["Python", "SQL", "Docker"],
    )
    match = JobMatchResult(
        total_score=66.7,
        matched_skills=[SkillMatchItem("Python", "required", "matched"), SkillMatchItem("SQL", "required", "matched")],
        missing_skills=[SkillMatchItem("Docker", "required", "missing")],
    )

    # Without confirmation: Docker must NOT appear.
    unconfirmed_content = build_optimized_resume_content(
        resume=resume,
        jd=jd,
        job_match=match,
        rewrites=[],
        confirmations=UserConfirmations(confirmed_skills=[]),
    )
    assert "Docker" not in unconfirmed_content.skills

    # With explicit confirmation: Docker IS included.
    confirmed_content = build_optimized_resume_content(
        resume=resume,
        jd=jd,
        job_match=match,
        rewrites=[],
        confirmations=UserConfirmations(confirmed_skills=["Docker"]),
    )
    assert "Docker" in confirmed_content.skills
