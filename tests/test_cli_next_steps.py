

"""Requirement 26 (next-step guidance and visible integrity warnings in the CLI)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.adapters.cli import console as console_module
from luna.adapters.mcp.server import LunaMCPService
from luna.cli import app
from tests.ticket_helpers import force_type2_in

ASSESS_TYPE1 = 'luna cr assess CR-001 --impact "<đánh giá tác động>"'


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    monkeypatch.delenv("LUNA_APPROVAL_TOKEN", raising=False)
    monkeypatch.setattr(console_module.console, "_width", 140)  # a fixed width: the table must not wrap differently per runner
    return tmp_path


def _run(args: list[str]) -> tuple[int, str]:
    result = CliRunner().invoke(app, args)
    return result.exit_code, " ".join(result.stdout.split())


def _json(args: list[str]) -> tuple[int, dict]:
    result = CliRunner().invoke(app, [*args, "--json"])
    return result.exit_code, json.loads(result.stdout[result.stdout.index("{") :])


def _create(door: str = "type_1") -> None:
    """A Type-1 CR through the CLI; `door="type_2"` then sets the door on disk as a v0.3.0 CR would have it."""
    code, payload = _json(["cr", "create", "--title", "Doi kien truc", "--desc", "Chuyen sang event sourcing"])
    assert code == 0
    if door == "type_2":
        force_type2_in(Path(os.environ["LUNA_TICKETS_DIR"]), payload["ticket"]["ticket_id"])


def test_cr_create_prints_assess_command_with_impact(env: Path) -> None:
    """26.1: `cr create` ends with the next command, `luna cr assess <id> --impact "..."`."""
    code, out = _run(["cr", "create", "--title", "Doi kien truc", "--desc", "Chuyen sang event sourcing"])
    assert code == 0
    assert f"Bước kế tiếp: {ASSESS_TYPE1}" in out
    # cũ → mới (1B): cũ `--door type_2` tạo CR Type-2 và in bước kế tiếp; mới tạo Type-2 bị từ chối kèm đúng bước phải làm
    code, out = _run(["cr", "create", "--title", "Doi nho", "--desc", "Chi sua cau hinh", "--door", "type_2"])
    assert code == 1
    assert "luna cr assess" in out and "--door type_2" in out and "chữ ký" in out


def test_cr_approve_on_unassessed_cr_prints_full_assess_command(env: Path) -> None:
    """26.2: a CR that was never assessed is refused with the full `luna cr assess` command and its required option."""
    _create("type_1")
    code, out = _run(["cr", "approve", "CR-001", "--reason", "ok"])
    assert code == 1
    assert ASSESS_TYPE1 in out
    _create("type_2")
    code, out = _run(["cr", "approve", "CR-002", "--reason", "ok"])
    assert code == 1
    assert "luna cr assess CR-002" in out and "chưa được đánh giá tác động" in out
    code, payload = _json(["cr", "approve", "CR-001", "--reason", "ok"])
    assert code == 1 and payload["error"]["details"]["reason"] == "CR_NOT_ASSESSED"


def test_type2_assess_without_impact_is_accepted(env: Path) -> None:
    """26.3: Type-2 `cr assess` needs no --impact, on the CLI and through the MCP tool (same service)."""
    _create("type_2")
    code, payload = _json(["cr", "assess", "CR-001"])
    assert code == 0 and payload["ticket"]["status"] == "IMPACT_ASSESSED"
    service = LunaMCPService(workspace_root=env, sessions_dir=env / "sessions", tickets_dir=env / "tickets")
    _create("type_2")
    result = json.loads(service.ticket_manage("cr", "assess", ticket_id="CR-002"))
    assert result.get("ok") is True, result


def test_type1_assess_without_impact_is_rejected_with_hint(env: Path) -> None:
    """26.3: Type-1 `cr assess` without --impact fails, names the required option and prints the full command."""
    _create("type_1")
    code, out = _run(["cr", "assess", "CR-001"])
    assert code == 1
    assert "--impact" in out and ASSESS_TYPE1 in out
    code, payload = _json(["cr", "assess", "CR-001"])
    error = payload["error"]
    assert code == 1 and error["code"] == "VALIDATION_ERROR"
    assert error["details"]["reason"] == "IMPACT_REQUIRED" and error["details"]["option"] == "--impact"
    service = LunaMCPService(workspace_root=env, sessions_dir=env / "sessions", tickets_dir=env / "tickets")
    result = json.loads(service.ticket_manage("cr", "assess", ticket_id="CR-001"))
    assert result["ok"] is False and result["error"]["code"] == "VALIDATION_ERROR"

# --- 26.4, 26.5: integrity warning on the row of a capped dimension -------------------------------------


def _dimension(key: str, name: str, score: float, captured: list[str], gaps: list[str]) -> dict:
    return {"dimension_key": key, "dimension_name": name, "score": score, "captured": captured, "gaps": gaps}


def _evaluate(env: Path, session_id: str = "cap-1") -> str:
    payload = {
        "topic": "Thanh toan VietQR",
        "dimensions": [
            _dimension("scope_context", "Scope & Context", 4.0, ["Muc tieu ro"], []),
            # claims 4.8 with nothing captured: the scaffold caps it to 2.0
            _dimension("business_flow", "Business Flow", 4.8, [], []),
            _dimension("data_validation", "Data & Validation", 4.0, ["Schema day du"], []),
            _dimension("integration_api", "Integration & API", 4.0, ["Endpoint ro"], []),
            # claims 4.6 while one gap is open: capped to 3.5
            _dimension("security_nfr", "Security & NFR", 4.6, ["Roles ro"], ["Rate limit chua ro"]),
            _dimension("ui_behavior", "UI Behavior & DX", 4.0, ["Man hinh ro"], []),
        ],
    }
    path = env / "payload.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    result = CliRunner().invoke(app, ["evaluate", str(path), "--session-id", session_id])
    return result.stdout


def _row_block(table_text: str, name: str, next_name: str) -> str:
    lines = table_text.splitlines()
    first = next((i for i, line in enumerate(lines) if name in line), None)
    assert first is not None, table_text
    last = next((i for i, line in enumerate(lines) if i > first and next_name in line), None)
    assert last is not None, table_text
    return "\n".join(lines[first:last])


def test_capped_dimension_row_shows_integrity_warning(env: Path) -> None:
    """26.4: the row of a capped dimension carries the warning in the main intake table; a note below explains it."""
    out = _evaluate(env)
    business = _row_block(out, "Business Flow", "Data & Validation")
    assert "⚠ bị cap 4.8→2.0" in business
    security = _row_block(out, "Security & NFR", "UI Behavior")
    assert "⚠ bị cap 4.6→3.5" in security
    assert "điểm khai 4.8 bị cap xuống 2.0 (chưa có bằng chứng ở mục Đã xác định)" in " ".join(out.split())
    assert "điểm khai 4.6 bị cap xuống 3.5 (còn khoảng trống chưa giải quyết)" in " ".join(out.split())


def test_capped_dimension_json_contains_integrity_warning(env: Path) -> None:
    """26.5: `--json` output puts the warning inside the object of the capped dimension."""
    _evaluate(env)
    result = CliRunner().invoke(app, ["show", "cap-1", "--json"])
    payload = json.loads(result.stdout[result.stdout.index("{") :])
    dims = {d["dimension_key"]: d for d in payload["session"]["artifacts"]["intake_analysis"]["dimensions"]}
    business = dims["business_flow"]
    assert business["capped_from"] == 4.8 and business["score"] == 2.0
    assert business["integrity_warnings"] and "capped to 2.0" in business["integrity_warnings"][0]
    assert dims["security_nfr"]["capped_from"] == 4.6 and dims["security_nfr"]["score"] == 3.5


def test_uncapped_dimensions_show_no_warning(env: Path) -> None:
    """26.4, 26.5: dimensions the scaffold did not cap show no warning in the table or in the JSON."""
    out = _evaluate(env)
    assert out.count("⚠ bị cap ") == 2, "only the two capped rows carry the warning"
    scope = _row_block(out, "Scope & Context", "Business Flow")
    assert "cap" not in scope
    result = CliRunner().invoke(app, ["show", "cap-1", "--json"])
    payload = json.loads(result.stdout[result.stdout.index("{") :])
    dims = {d["dimension_key"]: d for d in payload["session"]["artifacts"]["intake_analysis"]["dimensions"]}
    for key in ("scope_context", "data_validation", "integration_api", "ui_behavior"):
        assert dims[key]["integrity_warnings"] == [] and dims[key]["capped_from"] is None, key


def test_model_supplied_integrity_fields_are_dropped_by_the_gate(env: Path) -> None:
    """The gate owns `integrity_warnings` and `capped_from`: values sent by the model are reset (Python decides)."""
    from luna.phases.b0_intake.analyzer import IntakeAnalyzer
    from luna.phases.b0_intake.models import IntakeAnalysisResult

    dim = _dimension("scope_context", "Scope & Context", 4.0, ["Muc tieu ro"], [])
    dim.update({"integrity_warnings": ["faked by model"], "capped_from": 5.0})
    others = [
        _dimension(key, key, 4.0, ["x"], [])
        for key in ("business_flow", "data_validation", "integration_api", "security_nfr", "ui_behavior")
    ]
    result = IntakeAnalysisResult.model_validate({"topic": "t", "dimensions": [dim, *others]})
    analyzer = IntakeAnalyzer.__new__(IntakeAnalyzer)
    analyzer.threshold = 3.5
    gated, _event = analyzer._compute_deterministic_gate(result, "s-1")
    assert gated.dimensions[0].integrity_warnings == [] and gated.dimensions[0].capped_from is None
