"""Universal OpenAI-Compatible API Provider Adapter for Luna Harness.

Supports:
- DeepSeek API (deepseek-chat, deepseek-reasoner R1)
- Local vLLM on-premise servers (http://localhost:8000/v1)
- Local Ollama servers (http://localhost:11434/v1)
- OpenAI (gpt-4o, gpt-4o-mini, o1, o3-mini)
- Groq, OpenRouter, Together AI

Addresses:
- S-03: Multi-LLM Diversity / Cross-Model Adversarial Audit
- Q-05: Sycophancy & Confirmation Bias elimination
- M-04: Token/cost telemetry, bounded 5xx/429 retry, loop-safe AsyncClient pooling
- Architectural Invariant 4: Universal Model Abstraction & Model Sovereignty
"""

import asyncio
import json
import time
from typing import Any, ClassVar, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from luna.core.errors import LLMCallError
from luna.core.events import EventBus, TelemetryRecordedEvent
from luna.core.ports.llm import BaseLLMProvider
from luna.core.security.dlp import ZeroTrustDLP
from luna.settings import LunaSettings, reveal
from luna.settings_context import current as current_settings

T = TypeVar("T", bound=BaseModel)


class OpenAICompatibleProvider(BaseLLMProvider):
    """Universal OpenAI-Compatible LLM Gateway with Zero-Trust DLP, Retry & Telemetry."""

    RETRYABLE_STATUS_CODES: ClassVar[frozenset[int]] = frozenset({500, 502, 503, 504})
    MAX_429_RETRY_AFTER_SECONDS: ClassVar[float] = 10.0

    # Estimated USD rates per 1M tokens: (input_per_1m, output_per_1m)
    ESTIMATED_RATES_PER_1M: ClassVar[dict[str, tuple[float, float]]] = {
        "gpt-4o-mini": (0.15, 0.60),
        "gpt-4o": (2.50, 10.00),
        "deepseek-chat": (0.27, 1.10),
        "deepseek-reasoner": (0.55, 2.19),
    }

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        dlp: ZeroTrustDLP | None = None,
        timeout: float = 90.0,
        max_retries: int = 2,
        event_bus: EventBus | None = None,
        session_id: str = "global",
        client: httpx.AsyncClient | None = None,
        settings: LunaSettings | None = None,
    ) -> None:
        # Fallback to the OpenAI / DeepSeek settings, or a local dummy key for vLLM/Ollama (Requirement 19.2).
        env = (settings or current_settings()) if not (api_key and model and base_url) else None
        self.api_key = api_key or (env and (reveal(env.openai_api_key) or reveal(env.deepseek_api_key))) or "dummy-local-key"
        self.model = model or (env and (env.openai_model or env.deepseek_model)) or "gpt-4o-mini"
        self.base_url = (base_url or (env and env.openai_base_url) or "https://api.openai.com/v1").rstrip("/")
        self.dlp = dlp or ZeroTrustDLP()
        self.timeout = timeout
        self.max_retries = max(0, max_retries)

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
        """Returns a loop-safe reusable AsyncClient."""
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
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _sanitize_error_text(self, text: str, *, max_chars: int | None = None) -> str:
        """Strips custom api_key before DLP-sanitizing untrusted error text, and optionally bounds length."""
        working = (
            text.replace(self.api_key, "[REDACTED_API_KEY]")
            if self.api_key and self.api_key != "dummy-local-key"
            else text
        )
        sanitized = self.dlp.sanitize(working).clean_text
        if max_chars is not None and len(sanitized) > max_chars:
            return f"{sanitized[:max_chars]}...[truncated]"
        return sanitized

    def _extract_choice_content(self, data: Any, *, require_choice: bool) -> str:
        """Extracts trimmed message content from an OpenAI-compatible response or raises LLMCallError."""
        safe_model = self._sanitize_error_text(self.model)
        if not isinstance(data, dict) or not isinstance(data.get("choices", []), list):
            safe_data = self._sanitize_error_text(str(data), max_chars=1000)
            raise LLMCallError(
                f"Unexpected OpenAI-compatible API response structure ({safe_model}): {safe_data}",
                details={"provider": "openai_compatible", "model": safe_model},
            )
        choices = data.get("choices", [])
        if not choices:
            if require_choice:
                raise LLMCallError(
                    f"No choices returned from OpenAI-compatible provider ({safe_model}).",
                    details={"provider": "openai_compatible", "model": safe_model},
                )
            return ""
        try:
            content = choices[0].get("message", {}).get("content", "")
            if not isinstance(content, str):
                safe_data = self._sanitize_error_text(str(data), max_chars=1000)
                raise LLMCallError(
                    f"Unexpected OpenAI-compatible message content ({safe_model}): {safe_data}",
                    details={"provider": "openai_compatible", "model": safe_model},
                )
            return content.strip()
        except (KeyError, IndexError, AttributeError, TypeError) as err:
            safe_data = self._sanitize_error_text(str(data), max_chars=1000)
            raise LLMCallError(
                f"Unexpected OpenAI-compatible API response structure ({safe_model}): {safe_data}",
                details={"provider": "openai_compatible", "model": safe_model},
            ) from err

    def _safe_http_error(self, err: Exception | None) -> LLMCallError:
        """Redacts secrets before propagating HTTP failures."""
        safe_model = self._sanitize_error_text(self.model)
        if err is None:
            return LLMCallError(
                f"OpenAI-compatible API request failed ({safe_model}): Unknown OpenAI-compatible HTTP failure",
                details={"provider": "openai_compatible", "model": safe_model},
            )
        raw_msg = str(err).strip() or repr(err)
        sanitized = self._sanitize_error_text(raw_msg)
        return LLMCallError(
            f"OpenAI-compatible API request failed ({safe_model}) [{type(err).__name__}]: {sanitized}",
            details={"provider": "openai_compatible", "model": safe_model},
        )

    def _parse_429_retry_delay(self, response: httpx.Response) -> float | None:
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

    @classmethod
    def _estimate_cost_usd(cls, model: str, prompt_tokens: int, output_tokens: int, thought_tokens: int) -> float:
        in_rate, out_rate = cls.ESTIMATED_RATES_PER_1M.get(model, (0.0, 0.0))
        cost = (prompt_tokens / 1_000_000.0) * in_rate + ((output_tokens + thought_tokens) / 1_000_000.0) * out_rate
        return round(cost, 6)

    async def _emit_telemetry(self, data: Any, latency_ms: float) -> None:
        """Extracts OpenAI usage block and emits TELEMETRY_RECORDED."""
        if not isinstance(data, dict):
            return
        usage = data.get("usage")
        if not isinstance(usage, dict):
            return
        prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
        output_tokens = int(usage.get("completion_tokens", 0) or 0)
        details = usage.get("completion_tokens_details") or {}
        thought_tokens = int(details.get("reasoning_tokens", 0) or 0) if isinstance(details, dict) else 0
        total_tokens = int(usage.get("total_tokens", prompt_tokens + output_tokens) or 0)
        est_cost = self._estimate_cost_usd(self.model, prompt_tokens, output_tokens, thought_tokens)

        record = {
            "provider": "openai_compatible",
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
                provider="openai_compatible",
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

    async def _post_with_retry(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Executes POST with bounded exponential backoff on 5xx and short Retry-After 429s."""
        last_err: Exception | None = None
        client = self._get_client()
        start_time = time.perf_counter()

        for attempt in range(self.max_retries + 1):
            try:
                response = await client.post(url, json=payload, headers=self._build_headers(), timeout=self.timeout)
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
        """Generates plain text completion via OpenAI chat completions endpoint."""
        url = f"{self.base_url}/chat/completions"

        # Outbound DLP sanitization
        clean_prompt = self.dlp.sanitize(prompt).clean_text

        messages: list[dict[str, str]] = []
        if system_prompt:
            clean_sys = self.dlp.sanitize(system_prompt).clean_text
            messages.append({"role": "system", "content": clean_sys})

        messages.append({"role": "user", "content": clean_prompt})

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        data = await self._post_with_retry(url, payload)
        return self._extract_choice_content(data, require_choice=False)

    async def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        system_prompt: str | None = None,
        temperature: float = 0.1,
    ) -> T:
        """Forces structured output adhering strictly to Pydantic schema."""
        url = f"{self.base_url}/chat/completions"
        json_schema = schema.model_json_schema()

        augmented_system = (
            f"{system_prompt or ''}\n\n"
            f"You MUST respond ONLY with valid JSON conforming strictly to this schema:\n"
            f"{json.dumps(json_schema, indent=2)}\n"
            f"Do NOT include markdown formatting or backticks like ```json. Return raw JSON only."
        )

        clean_prompt = self.dlp.sanitize(prompt).clean_text
        clean_sys = self.dlp.sanitize(augmented_system).clean_text

        messages = [
            {"role": "system", "content": clean_sys},
            {"role": "user", "content": clean_prompt},
        ]

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }

        data = await self._post_with_retry(url, payload)
        raw_text = self._extract_choice_content(data, require_choice=True)

        # Clean potential markdown wrapping
        raw_text = raw_text.removeprefix("```json")
        raw_text = raw_text.removeprefix("```")
        raw_text = raw_text.removesuffix("```")
        raw_text = raw_text.strip()

        try:
            parsed_dict = json.loads(raw_text)
            return schema.model_validate(parsed_dict)
        except (json.JSONDecodeError, ValidationError) as err:
            safe_raw = self._sanitize_error_text(raw_text, max_chars=1000)
            safe_model = self._sanitize_error_text(self.model)
            raise LLMCallError(
                f"Failed to validate {safe_model} structured output against {schema.__name__}.\nRaw text: {safe_raw}",
                details={"provider": "openai_compatible", "model": safe_model, "schema": schema.__name__},
            ) from err
