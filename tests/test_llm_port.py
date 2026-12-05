"""Requirement 18: LLM_Port lives in luna.core and layering is checked automatically."""

import ast
import inspect
from pathlib import Path

import luna
from luna.core.ports.llm import BaseLLMProvider

LUNA_ROOT = Path(luna.__file__).parent


def test_llm_port_is_defined_in_core() -> None:
    assert BaseLLMProvider.__module__ == "luna.core.ports.llm"
    assert inspect.isabstract(BaseLLMProvider)
    assert BaseLLMProvider.__abstractmethods__ == {"generate", "generate_structured"}


def test_core_llm_port_imports_nothing_from_luna() -> None:
    tree = ast.parse((LUNA_ROOT / "core" / "ports" / "llm.py").read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
        elif isinstance(node, ast.Import):
            imported.extend(a.name for a in node.names)
    assert not [m for m in imported if m == "luna" or m.startswith("luna.")]


def test_every_provider_adapter_implements_the_core_port() -> None:
    from luna.adapters.llm import (
        AntigravityNativeProvider,
        GeminiProvider,
        OpenAICompatibleProvider,
    )

    for provider in (GeminiProvider, OpenAICompatibleProvider, AntigravityNativeProvider):
        assert issubclass(provider, BaseLLMProvider)
