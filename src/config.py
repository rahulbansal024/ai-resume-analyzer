"""Centralized configuration supporting local .env and Streamlit Community Cloud st.secrets."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)


def get_secret(key: str, default: str = "") -> str:
    """Read a secret from os.getenv first, falling back safely to st.secrets.get."""
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    env_val = os.getenv(key)
    if env_val is not None and env_val.strip():
        return env_val.strip()

    try:
        import streamlit as st

        secret_val = st.secrets.get(key)
        if secret_val is not None and str(secret_val).strip():
            return str(secret_val).strip()
    except Exception:
        # Running locally without .streamlit/secrets.toml must never fail.
        pass

    return default


GROQ_API_KEY: str = get_secret("GROQ_API_KEY", "")
GEMINI_API_KEY: str = get_secret("GEMINI_API_KEY", "")
GITHUB_TOKEN: str = get_secret("GITHUB_TOKEN", "")
GROQ_BASE_URL: str = get_secret(
    "GROQ_BASE_URL",
    "https://api.groq.com/openai/v1/chat/completions",
)
GROQ_PRIMARY_MODEL: str = get_secret("GROQ_PRIMARY_MODEL", "openai/gpt-oss-120b")
GROQ_FALLBACK_MODEL: str = get_secret("GROQ_FALLBACK_MODEL", "qwen/qwen3.8-27b")
GEMINI_MODEL: str = get_secret("GEMINI_MODEL", "gemini-4-hydrogen")
LLM_TIMEOUT_SECONDS: int = int(get_secret("LLM_TIMEOUT_SECONDS", "30"))

# Legacy local-Ollama defaults retained for backwards compatibility
OLLAMA_BASE_URL: str = get_secret("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_TIMEOUT_SECONDS: int = int(get_secret("OLLAMA_TIMEOUT_SECONDS", "30"))
MAX_UPLOAD_MB: int = int(get_secret("MAX_UPLOAD_MB", "10"))
APP_ENV: str = get_secret("APP_ENV", "local")
