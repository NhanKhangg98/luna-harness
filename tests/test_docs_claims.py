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


def test_readme_describes_approver_mechanism_and_known_limits() -> None:
    """24.5 (rewritten in task 14): cũ -> mới. Cũ: README nêu cổng dựa trên TTY và agent vượt được
    (24.4). Mới: README mô tả cơ chế Approver_Port + Signing_Key_Approver và đủ ba giới hạn, không
    còn câu cũ."""
    text = _readme()
    for mechanism in (
        "Approval_Guard",
        "Approver_Port",
        "Signing_Key_Approver",
        "passphrase trên console",
        "Presigned_Approval_Token",
        "luna approver presign",
    ):
        assert mechanism in text, mechanism
    # Limit 1: key replacement is not prevented, only detected later
    assert "Thay khoá không bị ngăn trước, chỉ được phát hiện sau" in text
    assert "luna-approvers.json" in text and "Key_Fingerprint" in text
    assert "LUNA_APPROVER_KEY_FINGERPRINT" in text and "git diff" in text
    # Limit 2: a console prompt does not prove a human
    assert "không chứng minh có người" in text
    # Limit 3: offline guessing of a weak passphrase
    assert "dò ngoại tuyến" in text
    assert "cùng một tài khoản hệ điều hành" in text
    # The old TTY sentence is gone
    assert "dựa trên phát hiện TTY" not in text
    assert "Giới hạn hiện tại của cổng duyệt Type-1" not in text


def test_readme_says_test_live_targets_need_their_own_dependencies() -> None:
    """17.2 (Owner option a, 2026-12-05): fastapi is no longer installed with Luna, so the README
    says a `test-live` target and its libraries must live in Luna's environment."""
    text = README.read_text(encoding="utf-8")
    assert "python -m uvicorn" in text
    assert "phải được cài cùng môi trường với Luna" in text
    assert "`fastapi`" in text

# --- Requirement 24 (remaining criteria), task 30 ---------------------------------------------

import asyncio  # noqa: E402
import re  # noqa: E402

ARCHITECTURE = REPO / "docs" / "ARCHITECTURE.md"
AGENTS = REPO / "AGENTS.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_docs_describe_intake_as_llm_raw_scores_then_python_scaffold() -> None:
    """24.1: README, ARCHITECTURE and AGENTS say the LLM gives raw per-dimension scores and Python caps,
    weights and derives the verdict. README and ARCHITECTURE no longer carry the bare "LLM chi trich xuat"
    sentence. AGENTS keeps the wording of principle 1 and only gains a status line."""
    for path in (README, ARCHITECTURE, AGENTS):
        text = _read(path)
        for needle in ("điểm thô", "cap điểm", "nhân trọng số", "verdict"):
            assert needle in text, f"{path.name}: {needle}"
    for path in (README, ARCHITECTURE):
        assert "LLM chỉ trích xuất" not in _read(path), path.name
    agents = _read(AGENTS)
    assert "LLM chỉ sinh trích xuất thông tin; **toàn bộ phép tính trọng số" in agents
    assert "Hiện trạng: ở B0 Intake" in agents


def _registered_mcp_tool_count(tmp_path: Path) -> int:
    from luna.adapters.mcp.server import create_mcp_server

    server = create_mcp_server(workspace_root=tmp_path, sessions_dir=tmp_path / "sessions", tickets_dir=tmp_path / "tickets")
    return len(asyncio.run(server.list_tools()))


_TOOL_COUNT_RE = re.compile(r"(\d+)\s+tools?\b")


def _tool_count_mismatches(texts: dict[str, str], registered: int) -> list[str]:
    bad: list[str] = []
    for name, text in texts.items():
        for match in _TOOL_COUNT_RE.finditer(text):
            if int(match.group(1)) != registered:
                bad.append(f"{name}: '{match.group(0)}' != {registered}")
    return bad


def test_mcp_tool_count_in_prose_matches_registered_tools(tmp_path: Path) -> None:
    """24.2, 24.3: every "<n> tool" in README, ARCHITECTURE and AGENTS equals the number of tools
    create_mcp_server registers; the checker is shown to catch a changed number in a temporary copy."""
    registered = _registered_mcp_tool_count(tmp_path)
    texts = {p.name: _read(p) for p in (README, ARCHITECTURE, AGENTS)}
    assert any(_TOOL_COUNT_RE.search(t) for t in texts.values())
    assert _tool_count_mismatches(texts, registered) == []
    mutated = {name: text.replace(f"{registered} tool", f"{registered - 1} tool") for name, text in texts.items()}
    assert _tool_count_mismatches(mutated, registered), "checker must flag a wrong number"


def test_docs_state_local_runtime_scope_and_docker_unverified() -> None:
    """24.6, 24.7: HardenedLocalRuntime is process-level isolation with env filtering and no filesystem
    or network limit; DockerSandboxRuntime is stated as not yet verified running."""
    for path in (README, ARCHITECTURE):
        text = _read(path)
        assert "cô lập mức tiến trình" in text, path.name
        assert "không giới hạn filesystem và mạng" in text, path.name
        assert "chưa được kiểm chứng chạy thật" in text, path.name


def test_docs_state_break_rule_count_matching_catalog() -> None:
    """24.8: docs describe `luna break` as a pattern-matching rule set and quote the number of rules in
    SASTScanner.RULE_CATALOG."""
    from luna.phases.b5_breaker.sast import SASTScanner

    count = len(SASTScanner.RULE_CATALOG)
    for path in (README, ARCHITECTURE):
        text = _read(path)
        assert f"bộ {count} rule so khớp mẫu" in text, path.name
        assert "regex" in text and "RULE_CATALOG" in text, path.name

def test_docs_state_language_convention() -> None:
    """25.7: README states the language convention of criteria 25.4 and 25.6."""
    text = _read(README)
    start = text.index("## 🗣️ Quy Ước Ngôn Ngữ")
    section = text[start : text.index("\n---", start)]
    assert "Tiếng Việt" in section and "thông điệp hiển thị cho người dùng" in section
    assert "Tiếng Anh" in section
    for item in ("log", "thông điệp exception", "mã lỗi", "khoá JSON"):
        assert item in section, item
