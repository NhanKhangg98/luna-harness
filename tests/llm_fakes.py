"""LLM_Port fakes for tests that need a provider but never call the model (Wave C, task 23.3).

Before task 23.3 these tests built agents without `llm` and got a silent `GeminiProvider()`
they never used. Without that default they must pass a provider; `NoCallLLM` fails loudly
if a test that claims not to call the model does call it.
"""

from typing import TypeVar

from pydantic import BaseModel

from luna.core.ports.llm import BaseLLMProvider

T = TypeVar("T", bound=BaseModel)


class NoCallLLM(BaseLLMProvider):
    """A provider that must never be called."""

    async def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> str:
        raise AssertionError("NoCallLLM.generate was called")

    async def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        system_prompt: str | None = None,
        temperature: float = 0.1,
    ) -> T:
        raise AssertionError("NoCallLLM.generate_structured was called")
