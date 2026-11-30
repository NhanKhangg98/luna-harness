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
- Architectural Invariant 4: Universal Model Abstraction & Model Sovereignty
"""

import json
import os
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from luna.core.security.dlp import ZeroTrustDLP

from .base import BaseLLMProvider

T = TypeVar("T", bound=BaseModel)


class OpenAICompatibleProvider(BaseLLMProvider):
    """Universal OpenAI-Compatible LLM Gateway with Zero-Trust DLP sanitization."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        dlp: ZeroTrustDLP | None = None,
        timeout: float = 90.0,
    ) -> None:
        # Fallback to OPENAI_API_KEY, DEEPSEEK_API_KEY, or local dummy key for vLLM/Ollama
        self.api_key = (
            api_key
            or os.getenv("OPENAI_API_KEY")
            or os.getenv("DEEPSEEK_API_KEY")
            or "dummy-local-key"
        )
        self.model = model or os.getenv("OPENAI_MODEL") or os.getenv("DEEPSEEK_MODEL") or "gpt-4o-mini"
        self.base_url = (base_url or os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.dlp = dlp or ZeroTrustDLP()
        self.timeout = timeout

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

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

            choices = data.get("choices", [])
            if not choices:
                return ""
            return choices[0].get("message", {}).get("content", "").strip()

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

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()

            choices = data.get("choices", [])
            if not choices:
                raise RuntimeError(f"No choices returned from OpenAI-compatible provider ({self.model}).")

            raw_text = choices[0].get("message", {}).get("content", "").strip()

            # Clean potential markdown wrapping
            raw_text = raw_text.removeprefix("```json")
            raw_text = raw_text.removeprefix("```")
            raw_text = raw_text.removesuffix("```")
            raw_text = raw_text.strip()

            try:
                parsed_dict = json.loads(raw_text)
                return schema.model_validate(parsed_dict)
            except (json.JSONDecodeError, ValidationError) as err:
                raise RuntimeError(
                    f"Failed to validate {self.model} structured output against {schema.__name__}.\nRaw text: {raw_text}"
                ) from err
