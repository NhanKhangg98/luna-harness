"""Deprecated import path: `BaseLLMProvider` now lives in `luna.core.ports.llm` (LLM_Port).

The old name keeps working through the module `__getattr__` and emits a
`DeprecationWarning` on each access (design D24).
"""

import warnings
from importlib import import_module
from typing import Any

_MOVED: dict[str, str] = {"BaseLLMProvider": "luna.core.ports.llm"}


def __getattr__(name: str) -> Any:
    target = _MOVED.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    warnings.warn(
        f"{__name__}.{name} is deprecated; import it from {target} instead",
        DeprecationWarning,
        stacklevel=2,
    )
    return getattr(import_module(target), name)
