"""Contract test locking Gate 5 pre-release hard requirements across governance docs."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SKILL_MD = REPO / ".agents" / "skills" / "luna" / "SKILL.md"
AGENTS_MD = REPO / "AGENTS.md"
GEMINI_MD = REPO / "GEMINI.md"
QUALITY_METHODS_MD = REPO / "docs" / "AI-NATIVE-QUALITY-METHODS.md"

_STANDALONE_GO = re.compile(r"(?<!NO-)\bGO\b")


def _extract_gate5_section(text: str) -> str:
    marker = "5. **Gate 5"
    assert marker in text, "SKILL.md must define a dedicated Gate 5 numbered item"
    start = text.index(marker)
    end_marker = "### Mid-Flight Scope Changes"
    assert end_marker in text[start:], f"SKILL.md Gate 5 must terminate at '{end_marker}'"
    end = text.index(end_marker, start)
    return text[start:end]


def test_skill_md_enforces_gate5_live_e2e_and_blind_review_go() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    assert "## 3. Hard Stage-Gate Protocol" in text
    assert "Gate 5: Verify (Full Tests + Live E2E + Blind Review GO) & Doc-Sync" in text

    gate5 = _extract_gate5_section(text)
    assert "🛑 HITL" in gate5
    assert "HARD STOP" in gate5

    # 5.1 Full test suite & static checks
    for token in ("FULL test suite", "zero silent skip", "ruff", "mypy", "luna break", "luna schema --check"):
        assert token in gate5, f"Missing 5.1 verification token in Gate 5: {token}"

    # 5.2 Live E2E via real OS processes (not unit tests / CliRunner / mocks / in-process calls)
    for token in (
        "Live E2E",
        "real OS processes",
        "CLI",
        "MCP",
        "stdio",
        "Hook",
        "CliRunner",
        "mocks",
        "in-process",
        "NEVER sufficient",
        "WAIVED",
    ):
        assert token in gate5, f"Missing Live E2E requirement token in Gate 5: {token}"

    # 5.3 Independent Blind Adversarial Code Review with standalone GO (0 BLOCKER) and full rework re-run
    assert _STANDALONE_GO.search(gate5), "Gate 5 must explicitly require standalone GO verdict"
    for token in (
        "Blind Adversarial Code Review",
        "fresh-context",
        "0 BLOCKER",
        "NO-GO",
        "Full Test Suite & Static Checks (5.1)",
        "Live E2E (5.2)",
        "Blind Review (5.3)",
        "Doc-Sync (5.4)",
    ):
        assert token in gate5, f"Missing Blind Review requirement token in Gate 5: {token}"

    # 5.4 Deterministic Doc-Sync & rule-file protection
    for token in ("docs check --json", "AGENTS.md", "GEMINI.md", "SKILL.md", "read-only", "MUST NEVER be modified via `--write`"):
        assert token in gate5, f"Missing Doc-Sync requirement token in Gate 5: {token}"


def test_related_docs_align_with_gate5_release_bar() -> None:
    for doc_path in (AGENTS_MD, GEMINI_MD, QUALITY_METHODS_MD):
        text = doc_path.read_text(encoding="utf-8")
        assert _STANDALONE_GO.search(text), f"{doc_path.name} must explicitly require standalone GO verdict"
        for token in (
            "Gate 5",
            "Zero-Silent-Skip",
            "Live E2E",
            "stdio",
            "Hook",
            "Blind Adversarial Code Review",
            "0 BLOCKER",
            "NO-GO",
            "docs check --json",
            "🛑 HITL",
        ):
            assert token in text, f"{doc_path.name} is missing Gate 5 requirement token: {token}"
        assert "context sạch" in text, f"{doc_path.name} must state clean/fresh context independence"
