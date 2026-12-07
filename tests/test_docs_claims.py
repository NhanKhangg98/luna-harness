"""Requirement 24 (docs tell the truth about the code): prose claims in README.md.

These claims live outside the Doc-Sync marker regions, so `test_docs_in_sync`
does not cover them.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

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
    agents = _read(AGENTS)
    assert "### Quy Ước Ngôn Ngữ" in agents and "luna/adapters/cli/messages.py" in agents
    assert "LLM chỉ sinh trích xuất thông tin; **toàn bộ phép tính trọng số" in agents, "the wording of principle 1 is unchanged"

# --- Requirement 27 (README for a first run) ---------------------------------------------------------

_QUICKSTART = re.compile(r"<!-- QUICKSTART:START -->(.*?)<!-- QUICKSTART:END -->", re.DOTALL)


def quickstart_rows() -> list[tuple[str, int]]:
    """(command, expected exit code) rows of the machine-readable table between the QUICKSTART markers."""
    block = _QUICKSTART.search(_read(README))
    assert block is not None, "README has no QUICKSTART markers"
    rows: list[tuple[str, int]] = []
    for line in block.group(1).splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[0].isdigit():
            command = cells[1].strip("`")
            rows.append((command, int(cells[2])))
    return rows


def test_readme_has_three_sections() -> None:
    """27.5: README has the three sections, in this order."""
    headings = [line.lstrip("# ").strip() for line in _read(README).splitlines() if line.startswith("## ")]
    wanted = ["Bắt đầu trong 10 phút", "Tích hợp IDE", "Tham chiếu lệnh"]
    positions = [next(i for i, h in enumerate(headings) if name in h) for name in wanted]
    assert positions == sorted(positions)


def test_quickstart_marks_at_most_six_commands() -> None:
    """27.6: the main path is at most six commands, each with an exit code a machine can read."""
    rows = quickstart_rows()
    assert 1 <= len(rows) <= 6
    for command, exit_code in rows:
        assert command.startswith("luna "), command
        assert exit_code in (0, 1, 2), command


def test_readme_explains_api_key_tiers_weights_caps_and_pain_codes(tmp_path: Path) -> None:
    """27.8: where to get a key, free vs paid, the weights, the caps and the pain codes the CLI shows.
    The numbers in the README are checked against the code, not only quoted."""
    from luna.phases.b0_intake.analyzer import IntakeAnalyzer
    from luna.phases.b0_intake.models import DIMENSION_WEIGHTS, DimensionScore

    text = _read(README)
    assert "Google AI Studio" in text and "GEMINI_API_KEY" in text
    assert "`paid`" in text and "`free`" in text and "LUNA_TIER_PROFILE" in text
    # weights: the README table equals DIMENSION_WEIGHTS
    weights = {
        m.group(1): int(m.group(2)) / 100
        for m in re.finditer(r"^\| `(\w+)` \| (\d+)% \|$", text, re.MULTILINE)
    }
    assert weights == DIMENSION_WEIGHTS
    # caps: each README row, replayed on the real scaffold, gives the README value; just below the threshold nothing happens
    cap_rows = re.findall(r"^\| ([\d,]+) \| (.+?) \| ([\d,]+) \|$", text, re.MULTILINE)
    cap_rows = [(float(a.replace(",", ".")), why, float(c.replace(",", "."))) for a, why, c in cap_rows if "," in a]
    assert len(cap_rows) == 3
    for claimed, why, capped in cap_rows:
        captured = [] if "rỗng" in why else ["x"]
        gaps = ["g1", "g2", "g3"] if "3 khoảng trống" in why else (["g1"] if "còn khoảng trống" in why else [])
        dim = DimensionScore(dimension_key="scope_context", dimension_name="s", score=claimed, captured=captured, gaps=gaps)
        IntakeAnalyzer._cap_claimed_score(dim, "scope_context", captured, gaps)
        assert dim.score == capped, (claimed, why)
        below = DimensionScore(dimension_key="scope_context", dimension_name="s", score=claimed - 0.1, captured=captured, gaps=gaps)
        IntakeAnalyzer._cap_claimed_score(below, "scope_context", captured, gaps)
        assert below.capped_from is None, (claimed - 0.1, why)
    # pain codes: every code a CLI string shows is in the README table
    table = set(re.findall(r"^\| `([A-Z]-\d{2})` \|", text, re.MULTILINE))
    shown: set[str] = set()
    paths = [REPO / "luna" / "cli.py", *sorted((REPO / "luna" / "adapters" / "cli").glob("*.py"))]
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                shown.update(re.findall(r"\b[A-Z]-\d{2}\b", node.value))
    assert shown, "the CLI shows no pain code: the table would be empty"
    assert shown <= table, sorted(shown - table)

def test_changelog_states_library_behaviour_changes_that_the_code_shows() -> None:
    """BL-15, BL-16 (release notes): the CHANGELOG says what a library user now sees, and the code does that."""
    from luna.adapters.llm.antigravity import AntigravityNativeProvider
    from luna.adapters.llm.tiering import ModelTierRegistry
    from luna.agents.delivery_manager import DeliveryManager
    from luna.core.errors import ConfigurationError

    changelog = _read(REPO / "CHANGELOG.md")
    assert "BL-15" in changelog and "ModelTierRegistry.pipeline_providers" in changelog
    assert hasattr(ModelTierRegistry, "pipeline_providers")
    assert "BL-16" in changelog and "CONFIGURATION_ERROR" in changelog and 'details.missing = "storage"' in changelog
    manager = DeliveryManager(llm=AntigravityNativeProvider(allow_demo_fallback=True))
    with pytest.raises(ConfigurationError) as caught:
        _ = manager.storage
    assert caught.value.code == "CONFIGURATION_ERROR" and caught.value.details.get("missing") == "storage"
    assert "CHANGELOG.md" in _read(README)

def test_docs_state_ide_assets_are_samples_and_verification_status() -> None:
    """28.6: the docs say the files are samples whose effect depends on the IDE, and state what was verified for
    each IDE. The Kiro exit codes in the trial table are the ones the gate script uses."""
    import importlib.util

    assets = _read(REPO / "ide-assets" / "README.md")
    readme = _read(README)
    for text in (assets, readme):
        assert "mẫu" in text and "phụ thuộc IDE" in text
    assert "Chưa chạy thật" in assets or "chưa chạy thật" in assets
    assert "chưa chạy thật trong Claude Code" in readme
    assert "đã chạy thật trong Kiro IDE" in readme and "đã chạy thật trong Kiro IDE" in assets
    assert "docs.grok.com" in assets and "mcpServers" in assets, "the Cursor source and format are stated"
    spec = importlib.util.spec_from_file_location("luna_gate_docs", REPO / "ide-assets" / "hooks" / "luna_gate.py")
    assert spec is not None and spec.loader is not None
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    section = assets[assets.index("## Hook Kiro: kết quả chạy thật") : assets.index("## Nguồn của")]
    rows = dict(re.findall(r"^\| `(\w+)` \| `(\d)` \|", section, re.MULTILINE))
    assert set(rows) == {"PreToolUse", "PostFileSave", "Stop"}
    for event, code in rows.items():
        assert gate.BLOCKING_EXIT[("kiro", event)] == int(code), event
