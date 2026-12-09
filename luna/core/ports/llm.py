"""LLM_Port: abstract interface for calling a model (hexagonal port of the Luna core).

Agents and phases depend on this port, never on a vendor adapter. Concrete providers
(`GeminiProvider`, `OpenAICompatibleProvider`, `AntigravityNativeProvider`) live in
`luna/adapters/llm/` and implement it. This module imports nothing from `luna.*`.

Addresses Pain Points: A-01 (model sovereignty), O-05 (swap providers without touching agents).
"""
from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class BaseLLMProvider(ABC):
    """Abstract interface decoupling the harness from specific LLM vendors."""

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> str:
        """Generates plain text response."""

    @abstractmethod
    async def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        system_prompt: str | None = None,
        temperature: float = 0.1,
    ) -> T:
        """Generates validated Pydantic model response."""
