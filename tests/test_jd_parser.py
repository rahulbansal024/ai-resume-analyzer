"""Tests for Job Description extraction and anti-hallucination filtering."""

from __future__ import annotations

import pytest

from src.parsers.jd_parser import JDParseError, parse_job_description

SAMPLE_JD = """Job Title: Data Analyst Intern

Responsibilities:
- Clean datasets with Python and Pandas.
- Write SQL queries in PostgreSQL for weekly dashboards.

Required Skills:
- Python, SQL, Pandas, Excel

Preferred Skills:
- Power BI, Docker, Streamlit

Qualifications:
- Bachelor's degree in Computer Science or Data Science.
"""


class _FakeOllamaClient:
    """Stub Ollama client returning one real skill and one hallucinated skill."""

    def chat_json(self, model: str, system_prompt: str, user_prompt: str, temperature: float = 0.1) -> dict:
        return {
            "job_title": "Data Analyst Intern",
            "required_skills": ["Python", "SQL", "Rust"],  # Rust is NOT in SAMPLE_JD
            "preferred_skills": ["Power BI"],
            "responsibilities": ["Clean datasets with Python and Pandas."],
            "qualifications": ["Bachelor's degree in Computer Science"],
            "keywords": ["Pandas", "PostgreSQL", "Kubernetes"],  # Kubernetes NOT in SAMPLE_JD
        }


def test_heuristic_jd_extraction_separates_required_and_preferred() -> None:
    parsed = parse_job_description(SAMPLE_JD)
    assert parsed.job_title == "Data Analyst Intern"
    assert "python" in [s.lower() for s in parsed.required_skills]
    assert "sql" in [s.lower() for s in parsed.required_skills]
    assert "power bi" in [s.lower() for s in parsed.preferred_skills]
    assert "docker" in [s.lower() for s in parsed.preferred_skills]
    assert len(parsed.responsibilities) >= 2
    assert parsed.extraction_method == "heuristic"


def test_jd_parser_filters_hallucinated_ollama_skills() -> None:
    parsed = parse_job_description(
        SAMPLE_JD,
        ollama_client=_FakeOllamaClient(),  # type: ignore[arg-type]
        model="qwen2.5:3b",
    )
    req_lower = {s.lower() for s in parsed.required_skills}
    kw_lower = {k.lower() for k in parsed.keywords}
    assert "rust" not in req_lower
    assert "kubernetes" not in kw_lower
    assert parsed.extraction_method == "ollama+heuristic"


def test_short_jd_raises_error() -> None:
    with pytest.raises(JDParseError):
        parse_job_description("Too short")
