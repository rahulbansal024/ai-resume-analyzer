"""Fast cloud LLM client using Groq's OpenAI-compatible API with automatic Gemini fallback."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

import requests
from dotenv import load_dotenv

from src.config import (
    GEMINI_MODEL,
    GROQ_BASE_URL,
    GROQ_FALLBACK_MODEL,
    GROQ_PRIMARY_MODEL,
    LLM_TIMEOUT_SECONDS,
    PROJECT_ROOT,
    get_secret,
)

GEMINI_API_URL_TEMPLATE = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class LLMError(Exception):
    """Raised when cloud LLM providers are unavailable, rate-limited, or return invalid JSON."""


@dataclass
class LLMStatus:
    """Connection and model availability status for fast cloud LLM providers."""

    available: bool
    models: list[str] = field(default_factory=list)
    error: str = ""
    provider: str = ""  # "groq", "gemini", or ""


def _parse_json_response(raw_text: str) -> dict[str, Any]:
    """Parse JSON safely from an LLM response, handling accidental markdown wrappers."""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        raise LLMError("LLM returned an empty response.")

    # Direct parse first.
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Strip ```json ... ``` fences if included.
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.S | re.I)
    if fence_match:
        try:
            parsed = json.loads(fence_match.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # Fall back to outermost braces slice.
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        try:
            parsed = json.loads(cleaned[first_brace : last_brace + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    raise LLMError("LLM returned text that could not be parsed as a JSON object.")


class FastLLMClient:
    """Fast cloud LLM client targeting Groq (OpenAI-compatible) with automatic Gemini fallback."""

    def __init__(
        self,
        groq_api_key: str | None = None,
        gemini_api_key: str | None = None,
        groq_base_url: str = GROQ_BASE_URL,
        timeout: int = LLM_TIMEOUT_SECONDS,
    ) -> None:
        # Ensure .env is loaded if caller initialized keys dynamically.
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        self._explicit_groq_key = groq_api_key
        self._explicit_gemini_key = gemini_api_key
        self.groq_base_url = groq_base_url.strip()
        self.timeout = timeout

    def _get_groq_key(self) -> str:
        if self._explicit_groq_key is not None:
            return self._explicit_groq_key.strip()
        return get_secret("GROQ_API_KEY", "")

    def _get_gemini_key(self) -> str:
        if self._explicit_gemini_key is not None:
            return self._explicit_gemini_key.strip()
        return get_secret("GEMINI_API_KEY", "")

    def check_connection(self) -> LLMStatus:
        """Return active cloud provider and available fast models without blocking local probes."""
        groq_key = self._get_groq_key()
        gemini_key = self._get_gemini_key()

        if groq_key:
            models = [GROQ_PRIMARY_MODEL, GROQ_FALLBACK_MODEL]
            if gemini_key and GEMINI_MODEL not in models:
                models.append(GEMINI_MODEL)
            return LLMStatus(available=True, models=models, provider="groq")

        if gemini_key:
            return LLMStatus(available=True, models=[GEMINI_MODEL], provider="gemini")

        return LLMStatus(
            available=False,
            models=[],
            error="Add GROQ_API_KEY or GEMINI_API_KEY in .env to enable fast cloud AI, or use Rule-Based mode.",
            provider="",
        )

    def list_models(self) -> list[str]:
        """Return available cloud model names."""
        return self.check_connection().models

    def _call_groq(
        self,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
    ) -> tuple[int, dict[str, Any]]:
        """Send a chat completion request to Groq's OpenAI-compatible API."""
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        resp = requests.post(
            self.groq_base_url,
            headers=headers,
            json=payload,
            timeout=self.timeout,
        )
        # Retry once without response_format if the selected model rejects json_object mode.
        if resp.status_code == 400 and "response_format" in (resp.text or "").lower():
            payload.pop("response_format", None)
            resp = requests.post(
                self.groq_base_url,
                headers=headers,
                json=payload,
                timeout=self.timeout,
            )
        if resp.status_code in {429, 503}:
            return resp.status_code, {}
        resp.raise_for_status()
        data = resp.json()
        content = (
            ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "")
        )
        return resp.status_code, _parse_json_response(str(content))

    def _call_gemini(
        self,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
    ) -> dict[str, Any]:
        """Send a JSON generation request to the Google Gemini REST API."""
        url = GEMINI_API_URL_TEMPLATE.format(model=model)
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        }
        resp = requests.post(
            url,
            params={"key": api_key},
            headers={"Content-Type": "application/json"},
            json=payload,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
        return _parse_json_response(text)

    def chat_json(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        """Send a structured JSON request via Groq (primary + 429 fallback) with Gemini fallback."""
        selected_model = (model or "").strip() or GROQ_PRIMARY_MODEL
        groq_key = self._get_groq_key()
        gemini_key = self._get_gemini_key()

        if not groq_key and not gemini_key:
            raise LLMError("No GROQ_API_KEY or GEMINI_API_KEY configured.")

        # Direct Gemini selection when explicitly chosen or when Groq key is absent.
        if (selected_model.lower().startswith("gemini") or not groq_key) and gemini_key:
            target_gemini = selected_model if selected_model.lower().startswith("gemini") else GEMINI_MODEL
            try:
                return self._call_gemini(gemini_key, target_gemini, system_prompt, user_prompt, temperature)
            except (requests.RequestException, ValueError, LLMError) as exc:
                raise LLMError(f"Gemini request failed: {exc}") from exc

        # Primary Groq execution with 429 fallback to qwen/qwen3.8-27b, then Gemini fallback.
        groq_models = [selected_model]
        if GROQ_FALLBACK_MODEL and GROQ_FALLBACK_MODEL not in groq_models:
            groq_models.append(GROQ_FALLBACK_MODEL)

        last_err: Exception | None = None
        for idx, g_model in enumerate(groq_models):
            try:
                status_code, parsed = self._call_groq(
                    groq_key, g_model, system_prompt, user_prompt, temperature
                )
                if status_code in {429, 503}:
                    last_err = LLMError(f"Groq model '{g_model}' returned HTTP {status_code}.")
                    if idx + 1 < len(groq_models):
                        continue
                    break
                return parsed
            except (requests.RequestException, ValueError, LLMError) as exc:
                last_err = exc
                if idx + 1 < len(groq_models):
                    continue

        if gemini_key:
            try:
                return self._call_gemini(gemini_key, GEMINI_MODEL, system_prompt, user_prompt, temperature)
            except (requests.RequestException, ValueError, LLMError) as gem_exc:
                raise LLMError(f"Groq failed ({last_err}) and Gemini fallback failed ({gem_exc}).") from gem_exc

        raise LLMError(f"Groq request failed: {last_err}")
