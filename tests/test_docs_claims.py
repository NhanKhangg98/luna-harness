"""Requirement 24 (docs tell the truth about the code): prose claims in README.md.

These claims live outside the Doc-Sync marker regions, so `test_docs_in_sync`
does not cover them.
"""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
README = REPO / "README.md"


def _readme() -> str:
    return README.read_text(encoding="utf-8")


def test_readme_states_tty_gate_limitation() -> None:
    """24.4: while Requirement 2 is unreleased, README says the Type-1 gate is TTY-based and bypassable."""
    text = _readme()
    assert "Giới hạn hiện tại của cổng duyệt Type-1" in text
    assert "dựa trên phát hiện TTY" in text
    assert "một agent chạy cùng shell vượt qua được" in text
