"""Compatibility wrapper aliasing FastLLMClient (Groq + Gemini fallback) under existing Ollama names."""

from __future__ import annotations

from src.ai.llm_client import (
    FastLLMClient,
    LLMError,
    LLMStatus,
    _parse_json_response,
)
from src.config import OLLAMA_BASE_URL, OLLAMA_TIMEOUT_SECONDS

DEFAULT_OLLAMA_URL = OLLAMA_BASE_URL

OllamaError = LLMError
OllamaStatus = LLMStatus


class OllamaClient(FastLLMClient):
    """Backwards-compatible alias delegating all LLM calls to FastLLMClient (Groq + Gemini)."""

    def __init__(
        self,
        base_url: str = DEFAULT_OLLAMA_URL,
        timeout: int = OLLAMA_TIMEOUT_SECONDS,
    ) -> None:
        super().__init__(timeout=timeout)
        self.base_url = base_url.rstrip("/")
