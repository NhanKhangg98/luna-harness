"""Req 14: the Linter config enables the required rule groups; complexity baseline is consistent."""

from __future__ import annotations

import subprocess
import sys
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

def test_ruff_check_exits_zero() -> None:
    """14.2: with the repository's own config, `ruff check luna tests` exits 0."""
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "luna", "tests", "--no-cache"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
