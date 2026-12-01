"""Gemini API Provider Adapter for Luna Harness."""

import asyncio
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

    Security & Reliability Invariants (C6 / W2-02):
    - Passes API key exclusively via `x-goog-api-key` HTTP header (never in URL query string).
    - Sanitizes both user prompts and system prompts via ZeroTrustDLP.
    - Redacts any secret/URL tokens before propagating HTTP errors.
    - Supports Gemini 4 models (`gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-argon`, `gemini-4-carbon`)
      with `thinking_level` (`low`, `medium`, `high`, `xhigh`) and bounded exponential backoff on 503/5xx.
    """

    VALID_THINKING_LEVELS: frozenset[str] = frozenset({"low", "medium", "high", "xhigh"})
    RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({500, 502, 503, 504})

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        dlp: ZeroTrustDLP | None = None,
        thinking_level: str | None = None,
        max_retries: int = 2,
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-4-neon")
        self.base_url = base_url.rstrip("/")
        self.dlp = dlp or ZeroTrustDLP()
        self.max_retries = max(0, max_retries)
        raw_thinking = thinking_level or os.getenv("GEMINI_THINKING_LEVEL", "")
        self.thinking_level = raw_thinking.strip().lower() or None
        if self.thinking_level and self.thinking_level not in self.VALID_THINKING_LEVELS:
            raise ValueError(
                f"Invalid thinking_level '{self.thinking_level}'. Must be one of {sorted(self.VALID_THINKING_LEVELS)}."
            )

    def _build_headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }

    def _build_endpoint(self) -> str:
        return f"{self.base_url}/models/{self.model}:generateContent"

    def _build_generation_config(
        self,
        temperature: float,
        max_tokens: int,
        response_mime_type: str | None = None,
    ) -> dict[str, object]:
        config: dict[str, object] = {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
        if response_mime_type:
            config["responseMimeType"] = response_mime_type
        if self.thinking_level:
            config["thinkingConfig"] = {"thinkingLevel": self.thinking_level.upper()}
        return config

    def _safe_http_error(self, err: Exception) -> RuntimeError:
        """Sanitizes HTTP errors so API keys or query params can never leak to logs."""
        raw_msg = str(err).strip() or repr(err)
        sanitized = self.dlp.sanitize(raw_msg).clean_text
        if self.api_key:
            sanitized = sanitized.replace(self.api_key, "[REDACTED_GEMINI_API_KEY]")
        return RuntimeError(f"Gemini API request failed ({self.model}) [{type(err).__name__}]: {sanitized}")

    async def _post_with_retry(self, url: str, payload: dict[str, object], timeout: float) -> dict:
        """Executes POST request with bounded exponential backoff on transient 5xx/network errors."""
        last_err: Exception | None = None
        async with httpx.AsyncClient(timeout=timeout) as client:
            for attempt in range(self.max_retries + 1):
                try:
                    response = await client.post(url, headers=self._build_headers(), json=payload)
                    if response.status_code in self.RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    response.raise_for_status()
                    return response.json()
                except httpx.HTTPStatusError as err:
                    last_err = err
                    if err.response.status_code in self.RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise self._safe_http_error(err) from None
                except httpx.RequestError as err:
                    last_err = err
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise self._safe_http_error(err) from None
        raise self._safe_http_error(last_err or RuntimeError("Unknown Gemini HTTP failure"))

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
            "generationConfig": self._build_generation_config(
                temperature=temperature,
                max_tokens=max_tokens,
            ),
        }

        data = await self._post_with_retry(url, payload, timeout=60.0)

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
            "generationConfig": self._build_generation_config(
                temperature=temperature,
                max_tokens=8192,
                response_mime_type="application/json",
            ),
        }

        data = await self._post_with_retry(url, payload, timeout=90.0)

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
