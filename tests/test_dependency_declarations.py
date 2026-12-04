"""Package metadata: runtime dependencies Luna imports are declared with a cap."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def _runtime_dependencies() -> list[str]:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    return list(data["project"]["dependencies"])


def test_cryptography_declared_with_major_cap() -> None:
    """2.12 / D1: cryptography is a declared runtime dependency, pinned `>=42,<52`."""
    specs = [d for d in _runtime_dependencies() if re.match(r"^cryptography\b", d)]
    assert specs == ["cryptography>=42,<52"]


def _dev_extra() -> list[str]:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    return list(data["project"]["optional-dependencies"]["dev"])


def test_mypy_declared_in_dev_extra() -> None:
    """13.1 / D19: mypy is declared in the dev extra with a major cap and configured."""
    specs = [d for d in _dev_extra() if re.match(r"^mypy\b", d)]
    assert specs == ["mypy>=1.10,<3"]
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    assert data["tool"]["mypy"]["ignore_missing_imports"] is True

def test_hypothesis_declared_in_dev_extra() -> None:
    """16.1 / D22: hypothesis is declared in the dev extra with a major cap."""
    specs = [d for d in _dev_extra() if re.match(r"^hypothesis\b", d)]
    assert specs == ["hypothesis>=6,<7"]

def test_every_runtime_dependency_has_major_cap() -> None:
    """17.1 / D23: every runtime dependency (and the `mcp` extra) is declared with an upper bound."""
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    specs = _runtime_dependencies() + list(data["project"]["optional-dependencies"]["mcp"])
    uncapped = [s for s in specs if not re.search(r"<\s*\d", s)]
    assert uncapped == [], f"no upper bound: {uncapped}"
