"""Gemini API Provider Adapter for Luna Harness."""

import json
import os
from typing import Any, Dict, Optional, Type, TypeVar
import httpx
from pydantic import BaseModel, ValidationError

from .base import BaseLLMProvider

T = TypeVar("T", bound=BaseModel)


class GeminiProvider(BaseLLMProvider):
    """Native Gemini Adapter using high-performance Async HTTP."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.base_url = base_url.rstrip("/")

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> str:
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not set in environment or config.")

        url = f"{self.base_url}/models/{self.model}:generateContent?key={self.api_key}"

        contents = []
        if system_prompt:
            contents.append({"role": "user", "parts": [{"text": f"SYSTEM INSTRUCTION: {system_prompt}"}]})
            contents.append({"role": "model", "parts": [{"text": "Understood. I will follow these instructions strictly."}]})

        contents.append({"role": "user", "parts": [{"text": prompt}]})

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
            data = response.json()

            try:
                candidates = data.get("candidates", [])
                if not candidates:
                    return ""
                parts = candidates[0].get("content", {}).get("parts", [])
                return "".join([part.get("text", "") for part in parts])
            except (KeyError, IndexError) as err:
                raise RuntimeError(f"Unexpected Gemini API response structure: {data}") from err

    async def generate_structured(
        self,
        prompt: str,
        schema: Type[T],
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
    ) -> T:
        """Forces structured output matching the provided Pydantic schema."""
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is not set in environment or config.")

        url = f"{self.base_url}/models/{self.model}:generateContent?key={self.api_key}"

        json_schema = schema.model_json_schema()
        augmented_system = (
            f"{system_prompt or ''}\n\n"
            f"You MUST respond ONLY with valid JSON conforming strictly to this schema:\n"
            f"{json.dumps(json_schema, indent=2)}\n"
            f"Do NOT include markdown formatting or backticks like ```json. Return raw JSON only."
        )

        contents = [
            {"role": "user", "parts": [{"text": f"SYSTEM INSTRUCTION:\n{augmented_system}\n\nUSER PROMPT:\n{prompt}"}]}
        ]

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
            },
        }

        async with httpx.AsyncClient(timeout=90.0) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
            data = response.json()

            candidates = data.get("candidates", [])
            if not candidates:
                raise RuntimeError("No candidates returned from Gemini.")

            raw_text = "".join(
                [part.get("text", "") for part in candidates[0].get("content", {}).get("parts", [])]
            ).strip()

            # Clean potential markdown wrapping if returned
            if raw_text.startswith("```json"):
                raw_text = raw_text[7:]
            if raw_text.startswith("```"):
                raw_text = raw_text[3:]
            if raw_text.endswith("```"):
                raw_text = raw_text[:-3]
            raw_text = raw_text.strip()

            try:
                parsed_dict = json.loads(raw_text)
                return schema.model_validate(parsed_dict)
            except (json.JSONDecodeError, ValidationError) as err:
                raise RuntimeError(
                    f"Failed to validate Gemini structured output against {schema.__name__}.\nRaw text: {raw_text}"
                ) from err
