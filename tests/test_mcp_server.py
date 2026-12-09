"""Unit, FastMCP Integration, and Adversarial Security Tests for Luna MCP Server (Wave 5C)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from luna.adapters.mcp import security as mcp_security
from luna.adapters.mcp import server as mcp_server_mod
from luna.adapters.mcp.security import WorkspaceGuard
from luna.adapters.mcp.server import LunaMCPService, create_mcp_server
from luna.cli import app

runner = CliRunner()


def _extract_json_from_mcp_result(raw_result: Any) -> dict[str, Any]:
    """Extracts JSON dict returned by FastMCP.call_tool across tuple/list/content-block shapes."""
    if isinstance(raw_result, tuple):
        raw_result = raw_result[0]
    if isinstance(raw_result, list) and raw_result:
        first = raw_result[0]
        text = getattr(first, "text", first)
        return json.loads(text)
    if isinstance(raw_result, str):
        return json.loads(raw_result)
    raise AssertionError(f"Unexpected MCP result shape: {type(raw_result)} -> {raw_result!r}")


def _sample_intake_json(topic: str = "Payment API v1") -> str:
    return json.dumps({
        "topic": topic,
        "dimensions": [
            {"dimension_key": "scope_context", "dimension_name": "Scope", "score": 4.2, "captured": ["Clear goal"], "gaps": []},
            {"dimension_key": "business_flow", "dimension_name": "Flow", "score": 4.0, "captured": ["State machine"], "gaps": []},
            {"dimension_key": "data_validation", "dimension_name": "Data", "score": 4.0, "captured": ["Schema"], "gaps": []},
            {"dimension_key": "integration_api", "dimension_name": "API", "score": 4.1, "captured": ["REST JSON"], "gaps": []},
            {"dimension_key": "security_nfr", "dimension_name": "Security", "score": 4.3, "captured": ["JWT + DLP"], "gaps": []},
            {"dimension_key": "ui_behavior", "dimension_name": "UI", "score": 4.0, "captured": ["JSON CLI"], "gaps": []},
        ],
        "weighted_score": 1.0,
        "verdict": "FAIL",
        "follow_up_questions": [],
        "next_steps": ["Proceed to Planning"],
    })


# ============================================================================
# 1. FastMCP Registration, Minimal Tool Surface (T-01) & Zero Stdout (T-05)
# ============================================================================


@pytest.mark.asyncio
async def test_fastmcp_registers_exact_seven_tools_with_zero_stdout(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mcp = create_mcp_server(workspace_root=tmp_path)
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}

    assert tool_names == {
        "luna_evaluate_intake",
        "luna_session_status",
        "luna_list_sessions",
        "luna_task_update",
        "luna_ticket_manage",
        "luna_sast_scan",
        "luna_verify_tests",
        "luna_kb_search",
    }
    # Zero stdout pollution guaranteed for stdio JSON-RPC framing (R2 / T-05)
    assert capsys.readouterr().out == ""


# ============================================================================
# 2. End-to-End Flow Across All 7 Tools via FastMCP.call_tool
# ============================================================================


@pytest.mark.asyncio
async def test_fastmcp_all_seven_tools_end_to_end(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LUNA_STORAGE_DIR", raising=False)
    monkeypatch.delenv("LUNA_TICKETS_DIR", raising=False)

    # Seed workspace files
    (tmp_path / "src").mkdir()
    clean_py = tmp_path / "src" / "clean.py"
    clean_py.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")

    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    test_file = tests_dir / "test_add.py"
    test_file.write_text("def test_add():\n    assert 1 + 1 == 2\n", encoding="utf-8")

    mcp = create_mcp_server(workspace_root=tmp_path)

    # 1. luna_evaluate_intake (with secret in topic to verify DLP)
    res_intake = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_evaluate_intake",
            {"payload_json": _sample_intake_json("Leak ghp_" + "x" * 36), "session_id": "mcp-sess-01"},
        )
    )
    assert res_intake["ok"] is True
    assert res_intake["data"]["verdict"] == "PASS"
    assert res_intake["data"]["weighted_score"] >= 3.5
    assert "ghp_" not in json.dumps(res_intake)

    # 2. luna_list_sessions
    res_list = _extract_json_from_mcp_result(await mcp.call_tool("luna_list_sessions", {"limit": 10}))
    assert res_list["ok"] is True
    assert res_list["data"]["count"] == 1

    # 3. luna_task_update: add -> start -> done (with evidence) -> list
    r_add = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_task_update",
            {"session_id": "mcp-sess-01", "action": "add", "task_id": "TASK-01", "title": "Core"},
        )
    )
    assert r_add["ok"] is True

    # Empty evidence blocked (Q-06 / Q-09)
    r_fake_done = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_task_update",
            {"session_id": "mcp-sess-01", "action": "done", "task_id": "TASK-01", "evidence": "   "},
        )
    )
    assert r_fake_done["ok"] is False
    # cũ → mới (task 25.4, Owner 3A): cũ TASK_GUARD_BLOCKED (chỉ MCP); mới VALIDATION_ERROR như CLI.
    assert r_fake_done["error"]["code"] == "VALIDATION_ERROR"

    r_done = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_task_update",
            {"session_id": "mcp-sess-01", "action": "done", "task_id": "TASK-01", "evidence": "pytest 100%"},
        )
    )
    assert r_done["ok"] is True
    assert r_done["data"]["task"]["status"] == "DONE"

    # 4. luna_ticket_manage: Type-1 CR create -> assess -> approve BLOCKED on MCP (R1 / A-01)
    r_cr = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_ticket_manage",
            {
                "ticket_kind": "cr",
                "action": "create",
                "title": "Change Auth Contract",
                "description": "Switch to mTLS",
                "session_id": "mcp-sess-01",
                "door_type": "type_1",
            },
        )
    )
    assert r_cr["ok"] is True
    assert r_cr["data"]["ticket"]["ticket_id"] == "CR-001"

    r_assess = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_ticket_manage",
            {
                "ticket_kind": "cr",
                "action": "assess",
                "ticket_id": "CR-001",
                "impact_summary": "Breaking TLS handshake for clients",
            },
        )
    )
    assert r_assess["ok"] is True
    assert r_assess["data"]["ticket"]["status"] == "HITL_PENDING"

    # AI MUST NOT be allowed to self-approve Type-1 CR via MCP!
    r_self_approve = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_ticket_manage",
            {
                "ticket_kind": "cr",
                "action": "approve",
                "ticket_id": "CR-001",
                "reason": "AI tried to approve itself",
            },
        )
    )
    assert r_self_approve["ok"] is False
    assert r_self_approve["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"

    # BUG create -> triage -> start -> verify -> close
    r_bug = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_ticket_manage",
            {
                "ticket_kind": "bug",
                "action": "create",
                "title": "Null pointer",
                "description": "Crashes on None",
                "severity": "HIGH",
                "session_id": "mcp-sess-01",
            },
        )
    )
    assert r_bug["ok"] is True
    bug_id = r_bug["data"]["ticket"]["ticket_id"]
    await mcp.call_tool("luna_ticket_manage", {"ticket_kind": "bug", "action": "triage", "ticket_id": bug_id})
    await mcp.call_tool("luna_ticket_manage", {"ticket_kind": "bug", "action": "start", "ticket_id": bug_id})
    r_ver = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_ticket_manage",
            {"ticket_kind": "bug", "action": "verify", "ticket_id": bug_id, "evidence": "pytest fixed"},
        )
    )
    assert r_ver["ok"] is True
    r_cls = _extract_json_from_mcp_result(
        await mcp.call_tool("luna_ticket_manage", {"ticket_kind": "bug", "action": "close", "ticket_id": bug_id})
    )
    assert r_cls["ok"] is True
    assert r_cls["data"]["ticket"]["status"] == "CLOSED"

    # 5. luna_sast_scan on clean file attached to session
    r_sast = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_sast_scan",
            {"file_path": "src/clean.py", "session_id": "mcp-sess-01"},
        )
    )
    assert r_sast["ok"] is True
    assert r_sast["data"]["verdict"] == "PASS"

    # 6. luna_verify_tests: cũ -> mới (task 9.3): cũ MCP `snapshot` thành công rồi `verify` PASS;
    #    mới MCP `snapshot` bị từ chối (HUMAN_APPROVAL_REQUIRED), Baseline đã ký được tạo qua fixture,
    #    sau đó `verify` PASS và phát hiện sửa tệp như cũ.
    r_snap = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_verify_tests",
            {"action": "snapshot", "test_dir": "tests", "session_id": "mcp-sess-01"},
        )
    )
    assert r_snap["ok"] is False
    assert r_snap["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"
    from luna.core.persistence import SessionStorage
    from tests.cli_fakes import patch_verify_tests_signer, seed_signed_baseline

    signer = patch_verify_tests_signer(monkeypatch, tmp_path / "keyhome")
    seed_signed_baseline(
        SessionStorage(tmp_path / ".luna" / "sessions"), "mcp-sess-01", tests_dir, tmp_path, signer
    )

    r_v_ok = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_verify_tests",
            {"action": "verify", "test_dir": "tests", "session_id": "mcp-sess-01"},
        )
    )
    assert r_v_ok["ok"] is True
    assert r_v_ok["data"]["is_valid"] is True

    test_file.write_text("def test_add():\n    assert True  # cheated\n", encoding="utf-8")
    r_v_tamper = _extract_json_from_mcp_result(
        await mcp.call_tool(
            "luna_verify_tests",
            {"action": "verify", "test_dir": "tests", "session_id": "mcp-sess-01"},
        )
    )
    assert r_v_tamper["ok"] is True
    assert r_v_tamper["data"]["is_valid"] is False
    assert r_v_tamper["data"]["tampered_files"]

    # 7. luna_session_status reflects completed task + open Type-1 CR
    r_status = _extract_json_from_mcp_result(
        await mcp.call_tool("luna_session_status", {"session_id": "mcp-sess-01"})
    )
    assert r_status["ok"] is True
    assert r_status["data"]["task_summary"]["done"] == 1
    assert len(r_status["data"]["open_tickets"]) == 1  # CR-001 still HITL_PENDING

    # Still zero stdout noise across all 7 tool executions!
    assert capsys.readouterr().out == ""


# ============================================================================
# 3. Adversarial Workspace Confinement & Fail-Closed CLI Tests (T-03 / S-02)
# ============================================================================


def test_workspace_guard_blocks_traversal_uri_non_py_and_symlink_escape(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside_py = tmp_path / "outside_secret.py"
    outside_py.write_text("SECRET = 'top-secret'\n", encoding="utf-8")
    inside_txt = workspace / "readme.txt"
    inside_txt.write_text("hello", encoding="utf-8")

    service = LunaMCPService(workspace_root=workspace)

    # Path traversal blocked
    r_trav = json.loads(service.sast_scan("../outside_secret.py"))
    assert r_trav["ok"] is False
    assert r_trav["error"]["code"] == "WORKSPACE_ACCESS_DENIED"

    # Absolute path outside workspace blocked
    r_abs = json.loads(service.sast_scan(str(outside_py)))
    assert r_abs["ok"] is False
    assert r_abs["error"]["code"] == "WORKSPACE_ACCESS_DENIED"

    # URI scheme / SSRF attempt blocked
    r_uri = json.loads(service.sast_scan("file:///etc/passwd"))
    assert r_uri["ok"] is False
    assert r_uri["error"]["code"] == "WORKSPACE_ACCESS_DENIED"

    # Non-.py file rejected for SAST
    r_txt = json.loads(service.sast_scan("readme.txt"))
    assert r_txt["ok"] is False
    assert r_txt["error"]["code"] == "WORKSPACE_ACCESS_DENIED"

    # Traversal on verify_tests blocked
    r_dir_trav = json.loads(service.verify_tests("snapshot", ".."))
    assert r_dir_trav["ok"] is False
    assert r_dir_trav["error"]["code"] == "WORKSPACE_ACCESS_DENIED"

    # Deterministic symlink escape test (works even on Windows without SeCreateSymbolicLinkPrivilege)
    fake_link = workspace / "link.py"
    fake_link.write_text("x = 1\n", encoding="utf-8")
    orig_resolve = Path.resolve

    def _simulated_symlink_resolve(self: Path, strict: bool = False) -> Path:
        if self.name == "link.py":
            return outside_py.resolve()
        return orig_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", _simulated_symlink_resolve)
    guard = WorkspaceGuard(workspace)
    with pytest.raises(ValueError, match="resolves outside workspace_root"):
        guard.resolve_path("link.py", allowed_suffixes=(".py",))


def test_mcp_cli_fail_closed_when_sdk_missing_or_invalid_workspace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Invalid workspace path fails closed with exit code 1 and zero Rich banner
    r_bad_ws = runner.invoke(app, ["mcp", "serve", "--workspace", str(tmp_path / "does-not-exist")])
    assert r_bad_ws.exit_code == 1
    assert "LUNA-HARNESS" not in r_bad_ws.output  # No stdout banner!
    assert "ERROR:" in r_bad_ws.output

    # Missing optional `[mcp]` package fails closed with install hint
    def _missing_mcp() -> Any:
        raise RuntimeError('Fail-Closed: Optional dependency \'mcp\' is not installed. Install it with: pip install "luna-harness[mcp]"')

    monkeypatch.setattr(mcp_server_mod, "_import_fastmcp", _missing_mcp)
    r_missing = runner.invoke(app, ["mcp", "serve", "--workspace", str(tmp_path)])
    assert r_missing.exit_code == 1
    assert 'pip install "luna-harness[mcp]"' in r_missing.output
    assert "LUNA-HARNESS" not in r_missing.output


def test_mcp_security_module_helpers() -> None:
    err = json.loads(mcp_security.mcp_error("TEST_ERR", "Secret ghp_" + "z" * 36, hint="Try again"))
    assert err["ok"] is False
    assert err["error"]["code"] == "TEST_ERR"
    assert "ghp_" not in err["error"]["message"]
