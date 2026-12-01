"""Gemini API Provider Adapter for Luna Harness."""

import json
import os
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from luna.core.security.dlp import ZeroTrustDLP

from .base import BaseLLMProvider

T = TypeVar("T", bound=BaseModel)


class GeminiProvider(BaseLLMProvider):
    """Native Gemini Adapter using high-performance Async HTTP with Zero-Trust DLP.

    Security Invariants (C6 / OWASP LLM02):
    - Passes API key exclusively via `x-goog-api-key` HTTP header (never in URL query string).
    - Sanitizes both user prompts and system prompts via ZeroTrustDLP.
    - Redacts any secret/URL tokens before propagating HTTP errors.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        dlp: ZeroTrustDLP | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.base_url = base_url.rstrip("/")
        self.dlp = dlp or ZeroTrustDLP()

    def _build_headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }

    def _build_endpoint(self) -> str:
        return f"{self.base_url}/models/{self.model}:generateContent"

    def _safe_http_error(self, err: Exception) -> RuntimeError:
        """Sanitizes HTTP errors so API keys or query params can never leak to logs."""
        sanitized = self.dlp.sanitize(str(err)).clean_text
        if self.api_key:
            sanitized = sanitized.replace(self.api_key, "[REDACTED_GEMINI_API_KEY]")
        return RuntimeError(f"Gemini API request failed ({self.model}): {sanitized}")

    async def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> str:
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not set in environment or config.")

        clean_prompt = self.dlp.sanitize(prompt).clean_text
        url = self._build_endpoint()

        contents = []
        if system_prompt:
            clean_sys = self.dlp.sanitize(system_prompt).clean_text
            contents.append({"role": "user", "parts": [{"text": f"SYSTEM INSTRUCTION: {clean_sys}"}]})
            contents.append({"role": "model", "parts": [{"text": "Understood. I will follow these instructions strictly."}]})

        contents.append({"role": "user", "parts": [{"text": clean_prompt}]})

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }

        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(url, headers=self._build_headers(), json=payload)
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPStatusError, httpx.RequestError) as err:
            raise self._safe_http_error(err) from None

        try:
            candidates = data.get("candidates", [])
            if not candidates:
                return ""
            parts = candidates[0].get("content", {}).get("parts", [])
            return "".join([part.get("text", "") for part in parts if not part.get("thought")])
        except (KeyError, IndexError) as err:
            raise RuntimeError(f"Unexpected Gemini API response structure: {data}") from err

    async def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        system_prompt: str | None = None,
        temperature: float = 0.1,
    ) -> T:
        """Forces structured output matching the provided Pydantic schema."""
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not set in environment or config.")

        url = self._build_endpoint()
        json_schema = schema.model_json_schema()

        # Outbound Zero-Trust DLP sanitization on BOTH system_prompt and user prompt
        clean_sys = self.dlp.sanitize(system_prompt or "").clean_text
        clean_prompt = self.dlp.sanitize(prompt).clean_text

        augmented_system = (
            f"{clean_sys}\n\n"
            f"You MUST respond ONLY with valid JSON conforming strictly to this schema:\n"
            f"{json.dumps(json_schema, indent=2)}\n"
            f"Do NOT include markdown formatting or backticks like ```json. Return raw JSON only."
        )

        contents = [
            {"role": "user", "parts": [{"text": f"SYSTEM INSTRUCTION:\n{augmented_system}\n\nUSER PROMPT:\n{clean_prompt}"}]}
        ]

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": 8192,
                "responseMimeType": "application/json",
            },
        }

        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                response = await client.post(url, headers=self._build_headers(), json=payload)
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPStatusError, httpx.RequestError) as err:
            raise self._safe_http_error(err) from None

        candidates = data.get("candidates", [])
        if not candidates:
            raise RuntimeError("No candidates returned from Gemini.")

        raw_text = "".join(
            [part.get("text", "") for part in candidates[0].get("content", {}).get("parts", []) if not part.get("thought")]
        ).strip()

        raw_text = raw_text.removeprefix("```json")
        raw_text = raw_text.removeprefix("```")
        raw_text = raw_text.removesuffix("```")
        raw_text = raw_text.strip()

        try:
            parsed_dict = json.loads(raw_text)
            return schema.model_validate(parsed_dict)
        except (json.JSONDecodeError, ValidationError) as err:
            raise RuntimeError(
                f"Failed to validate Gemini structured output against {schema.__name__}.\nRaw text: {raw_text}"
            ) from err
