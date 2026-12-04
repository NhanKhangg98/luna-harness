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
