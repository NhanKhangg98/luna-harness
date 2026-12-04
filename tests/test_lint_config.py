"""Req 14: the Linter config enables the required rule groups; complexity baseline is consistent."""

from __future__ import annotations

import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PYPROJECT = REPO / "pyproject.toml"

REQUIRED_RULES = {
    "I", "B", "UP", "ASYNC", "RUF006", "RUF012", "RUF100", "C901", "PLR0912", "PLR0915", "TID",
}  # fmt: skip
KEPT_RULES = {"E", "F", "W"}


def _lint() -> dict:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["tool"]["ruff"]["lint"]


def test_required_rule_groups_are_enabled() -> None:
    selected = set(_lint()["select"])
    assert REQUIRED_RULES <= selected
    assert KEPT_RULES <= selected
    ignored = set(_lint()["ignore"])
    assert not (REQUIRED_RULES & ignored), "a required rule group must not be ignored"


def test_complexity_threshold_is_15() -> None:
    assert _lint()["mccabe"]["max-complexity"] == 15
