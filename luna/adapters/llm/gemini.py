"""Gemini API Provider Adapter for Luna Harness."""

import asyncio
import json
import time
from typing import Any, ClassVar, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from luna.core.errors import ConfigurationError, InvalidInputError, LLMCallError
from luna.core.events import EventBus, TelemetryRecordedEvent
from luna.core.ports.llm import BaseLLMProvider
from luna.core.security.dlp import ZeroTrustDLP
from luna.settings import LunaSettings, reveal
from luna.settings_context import current as current_settings

T = TypeVar("T", bound=BaseModel)


class GeminiProvider(BaseLLMProvider):
    """Native Gemini Adapter using Async HTTP with Zero-Trust DLP & Telemetry.

    Security & Reliability Invariants (C6 / W2-02 / M-04):
    - Passes API key exclusively via `x-goog-api-key` HTTP header (never in URL query string).
    - Sanitizes both user prompts and system prompts via ZeroTrustDLP.
    - Redacts any secret/URL tokens before propagating HTTP errors.
    - Supports Gemini 4 models (`gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-argon`, `gemini-4-carbon`)
      with `thinking_level` (`low`, `medium`, `high`, `xhigh`), bounded exponential backoff on 5xx,
      fail-fast / short `Retry-After` handling on 429, loop-safe AsyncClient reuse, and
      `usageMetadata` -> `TelemetryRecordedEvent` emission.
    """

    VALID_THINKING_LEVELS: ClassVar[frozenset[str]] = frozenset({"low", "medium", "high", "xhigh"})
    RETRYABLE_STATUS_CODES: ClassVar[frozenset[int]] = frozenset({500, 502, 503, 504})
    MAX_429_RETRY_AFTER_SECONDS: ClassVar[float] = 10.0

    # Estimated USD rates per 1M tokens: (input_per_1m, output_per_1m)
    ESTIMATED_RATES_PER_1M: ClassVar[dict[str, tuple[float, float]]] = {
        "gemini-4-hydrogen": (0.15, 0.60),
        "gemini-4-neon": (0.50, 2.00),
        "gemini-4-argon": (1.25, 5.00),
        "gemini-4-carbon": (2.50, 10.00),
    }

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        dlp: ZeroTrustDLP | None = None,
        thinking_level: str | None = None,
        max_retries: int = 2,
        event_bus: EventBus | None = None,
        session_id: str = "global",
        client: httpx.AsyncClient | None = None,
        settings: LunaSettings | None = None,
    ) -> None:
        # Environment values come from Luna_Settings (Requirement 19.2); an explicit argument wins.
        # Settings are built only when an argument is missing, so a fully explicit provider needs no environment.
        env = (settings or current_settings()) if not (api_key and model and thinking_level) else None
        self.api_key: str = api_key or (reveal(env.gemini_api_key) if env else "")
        self.model: str = model or (env.gemini_model if env else "gemini-4-neon")
        self.base_url = base_url.rstrip("/")
        self.dlp = dlp or ZeroTrustDLP()
        self.max_retries = max(0, max_retries)
        raw_thinking = (thinking_level or ((env.gemini_thinking_level or "") if env else "")).strip()
        self.thinking_level = raw_thinking.lower() or None
        if self.thinking_level and self.thinking_level not in self.VALID_THINKING_LEVELS:
            # Sanitize original-case input before any lowercasing so case-sensitive DLP patterns match (B-2).
            safe_val = self._sanitize_error_text(raw_thinking)
            raise InvalidInputError(
                f"Invalid thinking_level '{safe_val}'. Must be one of {sorted(self.VALID_THINKING_LEVELS)}.",
                details={
                    "field": "thinking_level",
                    "value": safe_val,
                    "allowed": sorted(self.VALID_THINKING_LEVELS),
                },
            )

        self._event_bus: EventBus | None = event_bus
        self._session_id: str = session_id
        self._external_client: httpx.AsyncClient | None = client
        self._pooled_client: httpx.AsyncClient | None = None
        self._pooled_loop: asyncio.AbstractEventLoop | None = None
        self.last_usage: dict[str, Any] | None = None
        self.telemetry_history: list[dict[str, Any]] = []

    def bind_telemetry(self, event_bus: EventBus | None, session_id: str) -> None:
        """Binds an EventBus and session_id for emitting TELEMETRY_RECORDED events."""
        self._event_bus = event_bus
        self._session_id = session_id

    def _get_client(self) -> httpx.AsyncClient:
        """Returns a loop-safe reusable AsyncClient (prevents 'Event loop is closed' across asyncio.run)."""
        if self._external_client is not None:
            return self._external_client
        running_loop = asyncio.get_running_loop()
        if (
            self._pooled_client is None
            or self._pooled_client.is_closed
            or self._pooled_loop is not running_loop
        ):
            self._pooled_client = httpx.AsyncClient()
            self._pooled_loop = running_loop
        return self._pooled_client

    async def aclose(self) -> None:
        """Closes the internally pooled AsyncClient if open."""
        if self._pooled_client is not None and not self._pooled_client.is_closed:
            await self._pooled_client.aclose()
        self._pooled_client = None
        self._pooled_loop = None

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

    def _sanitize_error_text(self, text: str, *, max_chars: int | None = None) -> str:
        """Strips custom api_key before DLP-sanitizing untrusted error text, and optionally bounds length."""
        working = text.replace(self.api_key, "[REDACTED_GEMINI_API_KEY]") if self.api_key else text
        sanitized = self.dlp.sanitize(working).clean_text
        if max_chars is not None and len(sanitized) > max_chars:
            return f"{sanitized[:max_chars]}...[truncated]"
        return sanitized

    def _extract_candidate_text(self, data: Any, *, require_candidate: bool) -> str:
        """Extracts non-thought text parts from a Gemini response or raises LLMCallError."""
        safe_model = self._sanitize_error_text(self.model)
        if not isinstance(data, dict) or not isinstance(data.get("candidates", []), list):
            safe_data = self._sanitize_error_text(str(data), max_chars=1000)
            raise LLMCallError(
                f"Unexpected Gemini API response structure: {safe_data}",
                details={"provider": "gemini", "model": safe_model},
            )
        candidates = data.get("candidates", [])
        if not candidates:
            if require_candidate:
                raise LLMCallError(
                    "No candidates returned from Gemini.",
                    details={"provider": "gemini", "model": safe_model},
                )
            return ""
        try:
            parts = candidates[0].get("content", {}).get("parts", [])
            return "".join([part.get("text", "") for part in parts if not part.get("thought")])
        except (KeyError, IndexError, AttributeError, TypeError) as err:
            safe_data = self._sanitize_error_text(str(data), max_chars=1000)
            raise LLMCallError(
                f"Unexpected Gemini API response structure: {safe_data}",
                details={"provider": "gemini", "model": safe_model},
            ) from err

    def _safe_http_error(self, err: Exception | None) -> LLMCallError:
        """Sanitizes HTTP errors so API keys or query params can never leak to logs."""
        safe_model = self._sanitize_error_text(self.model)
        if err is None:
            return LLMCallError(
                f"Gemini API request failed ({safe_model}): Unknown Gemini HTTP failure",
                details={"provider": "gemini", "model": safe_model},
            )
        raw_msg = str(err).strip() or repr(err)
        sanitized = self._sanitize_error_text(raw_msg)
        return LLMCallError(
            f"Gemini API request failed ({safe_model}) [{type(err).__name__}]: {sanitized}",
            details={"provider": "gemini", "model": safe_model},
        )

    @classmethod
    def _estimate_cost_usd(cls, model: str, prompt_tokens: int, output_tokens: int, thought_tokens: int) -> float:
        in_rate, out_rate = cls.ESTIMATED_RATES_PER_1M.get(model, (0.50, 2.00))
        cost = (prompt_tokens / 1_000_000.0) * in_rate + ((output_tokens + thought_tokens) / 1_000_000.0) * out_rate
        return round(cost, 6)

    def _parse_429_retry_delay(self, response: httpx.Response) -> float | None:
        """Returns retry delay in seconds for transient 429s, or None to fail-fast on hard quota limits."""
        body_text = ""
        try:
            body_text = response.text or ""
        except Exception:  # noqa: BLE001
            body_text = ""
        # Fail-fast on exhausted free-tier / zero-limit quotas (Risk R5)
        if "limit: 0" in body_text or "FreeTier" in body_text or '"limit": 0' in body_text:
            return None

        retry_after = response.headers.get("Retry-After")
        if not retry_after:
            return None
        try:
            delay = float(retry_after.strip())
        except ValueError:
            return None
        if 0 <= delay <= self.MAX_429_RETRY_AFTER_SECONDS:
            return delay
        return None

    async def _emit_telemetry(self, data: Any, latency_ms: float) -> None:
        """Extracts usageMetadata and emits TELEMETRY_RECORDED (M-04)."""
        if not isinstance(data, dict):
            return
        usage = data.get("usageMetadata")
        if not isinstance(usage, dict):
            return
        prompt_tokens = int(usage.get("promptTokenCount", 0) or 0)
        output_tokens = int(usage.get("candidatesTokenCount", 0) or 0)
        thought_tokens = int(usage.get("thoughtsTokenCount", 0) or 0)
        total_tokens = int(usage.get("totalTokenCount", prompt_tokens + output_tokens + thought_tokens) or 0)
        est_cost = self._estimate_cost_usd(self.model, prompt_tokens, output_tokens, thought_tokens)

        record = {
            "provider": "gemini",
            "model": self.model,
            "prompt_tokens": prompt_tokens,
            "output_tokens": output_tokens,
            "thought_tokens": thought_tokens,
            "total_tokens": total_tokens,
            "estimated_cost_usd": est_cost,
            "latency_ms": round(latency_ms, 1),
        }
        self.last_usage = record
        self.telemetry_history.append(record)

        if self._event_bus is not None:
            event = TelemetryRecordedEvent(
                session_id=self._session_id,
                provider="gemini",
                model=self.model,
                prompt_tokens=prompt_tokens,
                output_tokens=output_tokens,
                thought_tokens=thought_tokens,
                total_tokens=total_tokens,
                estimated_cost_usd=est_cost,
                latency_ms=round(latency_ms, 1),
                payload=record,
            )
            await self._event_bus.publish(event)

    async def _post_with_retry(self, url: str, payload: dict[str, object], timeout: float) -> dict:  # noqa: ASYNC109  # forwarded to httpx; not an asyncio deadline
        """Executes POST request with bounded backoff on 5xx and short Retry-After 429s."""
        last_err: Exception | None = None
        client = self._get_client()
        start_time = time.perf_counter()

        for attempt in range(self.max_retries + 1):
            try:
                response = await client.post(url, headers=self._build_headers(), json=payload, timeout=timeout)
                if response.status_code == 429 and attempt < self.max_retries:
                    delay = self._parse_429_retry_delay(response)
                    if delay is not None:
                        await asyncio.sleep(delay)
                        continue
                if response.status_code in self.RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                response.raise_for_status()
                try:
                    data = response.json()
                except (json.JSONDecodeError, ValueError) as err:
                    raise self._safe_http_error(err) from None
                latency_ms = (time.perf_counter() - start_time) * 1000.0
                await self._emit_telemetry(data, latency_ms)
                return data
            except httpx.HTTPStatusError as err:
                last_err = err
                if err.response.status_code == 429 and attempt < self.max_retries:
                    delay = self._parse_429_retry_delay(err.response)
                    if delay is not None:
                        await asyncio.sleep(delay)
                        continue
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
        raise self._safe_http_error(last_err)

    async def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> str:
        if not self.api_key:
            raise ConfigurationError(
                "GEMINI_API_KEY is not set in environment or config.",
                details={"missing": "GEMINI_API_KEY", "provider": "gemini"},
            )

        clean_prompt = self.dlp.sanitize(prompt).clean_text
        url = self._build_endpoint()

        contents = []
        if system_prompt:
            clean_sys = self.dlp.sanitize(system_prompt).clean_text
            contents.append({"role": "user", "parts": [{"text": f"SYSTEM INSTRUCTION: {clean_sys}"}]})
            contents.append({"role": "model", "parts": [{"text": "Understood. I will follow these instructions strictly."}]})

        contents.append({"role": "user", "parts": [{"text": clean_prompt}]})

        payload: dict[str, object] = {
            "contents": contents,
            "generationConfig": self._build_generation_config(
                temperature=temperature,
                max_tokens=max_tokens,
            ),
        }

        data = await self._post_with_retry(url, payload, timeout=60.0)
        return self._extract_candidate_text(data, require_candidate=False)

    async def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        system_prompt: str | None = None,
        temperature: float = 0.1,
    ) -> T:
        """Forces structured output matching the provided Pydantic schema."""
        if not self.api_key:
            raise ConfigurationError(
                "GEMINI_API_KEY is not set in environment or config.",
                details={"missing": "GEMINI_API_KEY", "provider": "gemini"},
            )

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

        payload: dict[str, object] = {
            "contents": contents,
            "generationConfig": self._build_generation_config(
                temperature=temperature,
                max_tokens=8192,
                response_mime_type="application/json",
            ),
        }

        data = await self._post_with_retry(url, payload, timeout=90.0)
        raw_text = self._extract_candidate_text(data, require_candidate=True).strip()

        raw_text = raw_text.removeprefix("```json")
        raw_text = raw_text.removeprefix("```")
        raw_text = raw_text.removesuffix("```")
        raw_text = raw_text.strip()

        try:
            parsed_dict = json.loads(raw_text)
            return schema.model_validate(parsed_dict)
        except (json.JSONDecodeError, ValidationError) as err:
            safe_raw = self._sanitize_error_text(raw_text, max_chars=1000)
            raise LLMCallError(
                f"Failed to validate Gemini structured output against {schema.__name__}.\nRaw text: {safe_raw}",
                details={"provider": "gemini", "model": self._sanitize_error_text(self.model), "schema": schema.__name__},
            ) from err
