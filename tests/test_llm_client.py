"""Tests for FastLLMClient (Groq OpenAI-compatible API, 429 fallback, and Gemini fallback)."""

from __future__ import annotations

import json

import pytest

from src.ai.llm_client import FastLLMClient, LLMError
from src.ai.ollama_client import OllamaClient, OllamaStatus
from src.config import GEMINI_MODEL, GROQ_FALLBACK_MODEL, GROQ_PRIMARY_MODEL


class _MockResponse:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or json.dumps(self._payload)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        return self._payload


def test_check_connection_detects_groq_and_gemini_without_ollama() -> None:
    client = FastLLMClient(groq_api_key="gsk_test", gemini_api_key="gem_test")
    status = client.check_connection()
    assert status.available is True
    assert status.provider == "groq"
    assert GROQ_PRIMARY_MODEL in status.models
    assert GROQ_FALLBACK_MODEL in status.models
    assert GEMINI_MODEL in status.models

    gem_only = FastLLMClient(groq_api_key="", gemini_api_key="gem_test")
    gem_status = gem_only.check_connection()
    assert gem_status.available is True
    assert gem_status.provider == "gemini"
    assert gem_status.models == [GEMINI_MODEL]

    no_keys = FastLLMClient(groq_api_key="", gemini_api_key="")
    none_status = no_keys.check_connection()
    assert none_status.available is False
    assert none_status.models == []


def test_groq_primary_and_429_fallback_to_qwen(monkeypatch: pytest.MonkeyPatch) -> None:
    called_models: list[str] = []

    def _fake_post(url: str, headers=None, json=None, params=None, timeout=30):
        called_models.append(json["model"])
        if json["model"] == GROQ_PRIMARY_MODEL:
            return _MockResponse(429, {"error": "rate_limit"})
        return _MockResponse(
            200,
            {"choices": [{"message": {"content": '{"summary": "Data Analyst skilled in SQL."}'}}]},
        )

    monkeypatch.setattr("src.ai.llm_client.requests.post", _fake_post)
    client = OllamaClient()
    client._explicit_groq_key = "gsk_test"
    client._explicit_gemini_key = "gem_test"

    result = client.chat_json(GROQ_PRIMARY_MODEL, "sys", "user")
    assert result["summary"] == "Data Analyst skilled in SQL."
    assert called_models == [GROQ_PRIMARY_MODEL, GROQ_FALLBACK_MODEL]


def test_groq_exhausted_falls_back_to_gemini(monkeypatch: pytest.MonkeyPatch) -> None:
    called_urls: list[str] = []

    def _fake_post(url: str, headers=None, json=None, params=None, timeout=30):
        called_urls.append(url)
        if "api.groq.com" in url:
            return _MockResponse(429, {"error": "rate_limit"})
        return _MockResponse(
            200,
            {
                "candidates": [
                    {"content": {"parts": [{"text": '{"issues": [{"original_text": "teh", "suggested_fix": "the"}]}'}]}}
                ]
            },
        )

    monkeypatch.setattr("src.ai.llm_client.requests.post", _fake_post)
    client = FastLLMClient(groq_api_key="gsk_test", gemini_api_key="gem_test")
    result = client.chat_json(GROQ_PRIMARY_MODEL, "sys", "user")
    assert result["issues"][0]["suggested_fix"] == "the"
    assert any("api.groq.com" in u for u in called_urls)
    assert any(f"models/{GEMINI_MODEL}:generateContent" in u for u in called_urls)


def test_missing_keys_raises_llm_error() -> None:
    client = FastLLMClient(groq_api_key="", gemini_api_key="")
    with pytest.raises(LLMError):
        client.chat_json(GROQ_PRIMARY_MODEL, "sys", "user")


def test_sidebar_displays_groq_fast_engine_badge() -> None:
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(r"D:\ai-resume-analyzer\app.py", default_timeout=20)
    at.session_state["ollama_status"] = OllamaStatus(
        available=True,
        models=[GROQ_PRIMARY_MODEL, GROQ_FALLBACK_MODEL],
        provider="groq",
    )
    at.session_state["selected_model"] = GROQ_PRIMARY_MODEL
    at.session_state["current_page"] = "Dashboard"
    at.run()

    assert not at.exception
    sidebar_success = [s.value for s in at.sidebar.success]
    assert any("AI Engine: Groq (Fast Free Tier)" in msg for msg in sidebar_success)


def test_get_secret_prefers_env_and_falls_back_safely_to_st_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    import streamlit as st

    from src.config import get_secret

    monkeypatch.setenv("GROQ_API_KEY", "gsk_from_env")
    assert get_secret("GROQ_API_KEY") == "gsk_from_env"

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    # Simulate Streamlit Cloud st.secrets when local env var is absent
    class _FakeSecrets:
        def get(self, key: str, default=None):
            if key == "CUSTOM_CLOUD_ONLY_KEY":
                return "cloud_secret_value"
            return default

    monkeypatch.setattr(st, "secrets", _FakeSecrets())
    assert get_secret("CUSTOM_CLOUD_ONLY_KEY") == "cloud_secret_value"

    # Simulate missing secrets.toml raising an exception
    class _BrokenSecrets:
        def get(self, key: str, default=None):
            raise FileNotFoundError("No secrets.toml")

    monkeypatch.setattr(st, "secrets", _BrokenSecrets())
    assert get_secret("CUSTOM_CLOUD_ONLY_KEY", "fallback") == "fallback"
