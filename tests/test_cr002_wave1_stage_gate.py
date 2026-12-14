"""Wave 1 Tests for CR-002: Trust Level, `luna evaluate` Hardening & Gate 2 Prerequisite Guard."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.adapters.mcp.server import LunaMCPService
from luna.cli import app
from luna.core.persistence import SessionStorage
from luna.core.state import PhaseName, PipelineStatus, SessionState, SessionTrustLevel
from luna.core.tasks import TaskTracker

runner = CliRunner()


def _make_intake_payload(score: float, *, gaps: list[str] | None = None) -> dict:
    dims = [
        ("scope_context", "Scope & Context"),
        ("business_flow", "Business Flow"),
        ("data_validation", "Data & Validation"),
        ("integration_api", "Integration & API"),
        ("security_nfr", "Security & NFR"),
        ("ui_behavior", "UI Behavior"),
    ]
    return {
        "topic": "CR-002 Test Feature",
        "dimensions": [
            {
                "dimension_key": key,
                "dimension_name": name,
                "score": score,
                "captured": ["Captured requirement detail"],
                "gaps": gaps if gaps is not None else [],
            }
            for key, name in dims
        ],
        "weighted_score": 1.0,
        "verdict": "FAIL",
        "follow_up_questions": [],
        "next_steps": ["Next"],
    }


def _sample_planning_spec() -> dict:
    return {
        "feature_name": "CR-002 Test",
        "architecture_overview": "Headless gate guard",
        "tasks_breakdown": [
            {
                "task_id": "TASK-01",
                "title": "Implement core guard",
                "layer": "core",
                "dependencies": [],
                "acceptance_criteria": ["Unit tests pass"],
            }
        ],
    }


def test_evaluate_pass_marks_self_evaluated_and_stops_at_hitl_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))
    payload_file = tmp_path / "bridge.json"
    payload_file.write_text(json.dumps(_make_intake_payload(4.2)), encoding="utf-8")

    res = runner.invoke(app, ["evaluate", str(payload_file), "--session-id", "cr002-eval-pass"])
    assert res.exit_code == 2, f"Expected exit code 2 (HITL_PENDING), got {res.exit_code}: {res.stdout}"
    assert "SELF-EVALUATED" in res.stdout

    storage = SessionStorage(storage_dir=sessions_dir)
    sess = storage.get("cr002-eval-pass")
    assert sess is not None
    assert sess.status == PipelineStatus.HITL_PENDING
    assert sess.trust_level == SessionTrustLevel.SELF_EVALUATED
    assert sess.pending_checkpoint is not None
    assert sess.pending_checkpoint.gate_type == "intake_self_evaluated"
    assert sess.gate_results["Readiness_Gate_6Dim"].verified is False
    assert sess.gate_results["Readiness_Gate_6Dim"].trust_level == "self_evaluated"


def test_evaluate_fail_and_warn_states(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))

    fail_file = tmp_path / "fail.json"
    fail_file.write_text(json.dumps(_make_intake_payload(1.5, gaps=["Missing everything"])), encoding="utf-8")
    res_fail = runner.invoke(app, ["evaluate", str(fail_file), "--session-id", "cr002-eval-fail"])
    assert res_fail.exit_code == 1
    sess_fail = SessionStorage(storage_dir=sessions_dir).get("cr002-eval-fail")
    assert sess_fail is not None
    assert sess_fail.status == PipelineStatus.FAILED
    assert sess_fail.trust_level == SessionTrustLevel.SELF_EVALUATED

    warn_file = tmp_path / "warn.json"
    warn_file.write_text(json.dumps(_make_intake_payload(3.0, gaps=["Minor gap"])), encoding="utf-8")
    res_warn = runner.invoke(app, ["evaluate", str(warn_file), "--session-id", "cr002-eval-warn"])
    assert res_warn.exit_code == 0
    sess_warn = SessionStorage(storage_dir=sessions_dir).get("cr002-eval-warn")
    assert sess_warn is not None
    assert sess_warn.status == PipelineStatus.RUNNING
    assert sess_warn.trust_level == SessionTrustLevel.SELF_EVALUATED


def test_approve_self_evaluated_session_works_without_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    payload_file = tmp_path / "bridge.json"
    payload_file.write_text(json.dumps(_make_intake_payload(4.2)), encoding="utf-8")
    res_eval = runner.invoke(app, ["evaluate", str(payload_file), "--session-id", "cr002-approve-ok"])
    assert res_eval.exit_code == 2

    res_approve = runner.invoke(
        app,
        ["approve", "cr002-approve-ok", "--reason", "Owner verified Gate 1 Intake", "--actor", "Lukas"],
    )
    assert res_approve.exit_code == 0, res_approve.stdout

    sess = SessionStorage(storage_dir=sessions_dir).get("cr002-approve-ok")
    assert sess is not None
    # cũ -> mới (N1, Owner 3A): duyệt Gate 1 qua CLI không có chữ ký nay đặt CLI_APPROVED_UNVERIFIED
    # và Readiness_Gate_6Dim.verified = False (chỉ nâng lên HUMAN_VERIFIED khi có chữ ký xác thực).
    assert sess.trust_level == SessionTrustLevel.CLI_APPROVED_UNVERIFIED
    assert sess.status == PipelineStatus.RUNNING
    assert sess.pending_checkpoint is None
    assert PhaseName.INTAKE.value in sess.completed_phases
    assert sess.gate_results["Readiness_Gate_6Dim"].verified is False
    assert sess.gate_results["Readiness_Gate_6Dim"].trust_level == "cli_approved_unverified"


def test_adversarial_task_init_blocks_self_evaluated_hitl_and_terminal_sessions(tmp_path: Path) -> None:
    storage = SessionStorage(storage_dir=tmp_path / "sessions")
    tracker = TaskTracker(session_storage=storage)

    # 1. SELF_EVALUATED even with injected planning_spec and RUNNING status -> BLOCKED
    s_self = SessionState(
        session_id="adv-self-eval",
        title="Injected Spec on Self Eval",
        status=PipelineStatus.RUNNING,
        trust_level=SessionTrustLevel.SELF_EVALUATED,
        artifacts={"planning_spec": _sample_planning_spec()},
    )
    storage.save(s_self)
    with pytest.raises(ValueError, match="SELF_EVALUATED"):
        tracker.init_from_plan("adv-self-eval")

    # 2. HITL_PENDING even if HUMAN_VERIFIED -> BLOCKED (Design not yet approved)
    s_hitl = SessionState(
        session_id="adv-hitl",
        title="Unapproved Design Spec",
        status=PipelineStatus.HITL_PENDING,
        trust_level=SessionTrustLevel.HUMAN_VERIFIED,
        artifacts={"planning_spec": _sample_planning_spec()},
    )
    storage.save(s_hitl)
    with pytest.raises(ValueError, match="HITL_PENDING"):
        tracker.init_from_plan("adv-hitl")

    # 3. Terminal FAILED / CANCELLED / SUPERSEDED -> BLOCKED
    for bad_status in (PipelineStatus.FAILED, PipelineStatus.CANCELLED, PipelineStatus.SUPERSEDED):
        sid = f"adv-{bad_status.value}"
        storage.save(
            SessionState(
                session_id=sid,
                title=f"Bad {bad_status.value}",
                status=bad_status,
                trust_level=SessionTrustLevel.BLIND_REVIEWED,
                artifacts={"planning_spec": _sample_planning_spec()},
            )
        )
        with pytest.raises(ValueError, match=bad_status.value):
            tracker.init_from_plan(sid)

    # 4. HUMAN_VERIFIED + RUNNING -> ALLOWED
    s_ok = SessionState(
        session_id="adv-ok",
        title="Verified and Approved",
        status=PipelineStatus.RUNNING,
        trust_level=SessionTrustLevel.HUMAN_VERIFIED,
        artifacts={"planning_spec": _sample_planning_spec()},
    )
    storage.save(s_ok)
    tasks = tracker.init_from_plan("adv-ok")
    assert len(tasks) == 1
    assert tasks[0].task_id == "TASK-01"


def test_mcp_evaluate_intake_marks_self_evaluated_and_hitl_pending(tmp_path: Path) -> None:
    svc = LunaMCPService(workspace_root=tmp_path)
    raw = svc.evaluate_intake(json.dumps(_make_intake_payload(4.2)), session_id="mcp-cr002-eval")
    envelope = json.loads(raw)
    assert envelope["ok"] is True
    data = envelope["data"]
    assert data["verdict"] == "PASS"
    assert data["status"] == "hitl_pending"
    assert data["trust_level"] == "self_evaluated"
    assert data["verified"] is False
    assert data["next_action"] == "HUMAN_SIGN_OFF_REQUIRED"


def test_legacy_session_json_backward_compatibility() -> None:
    legacy_raw = {
        "session_id": "legacy-001",
        "title": "Old Session",
        "status": "completed",
        "current_phase": "b0_intake",
    }
    sess = SessionState.model_validate(legacy_raw)
    assert sess.trust_level == SessionTrustLevel.UNVERIFIED
    assert sess.ticket_id is None
    assert sess.parent_session_id is None
    assert sess.superseded_by is None


def test_show_displays_trust_level_and_lineage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))
    storage = SessionStorage(storage_dir=sessions_dir)
    storage.save(
        SessionState(
            session_id="cr002-show-lineage",
            title="Show Lineage Test",
            status=PipelineStatus.RUNNING,
            trust_level=SessionTrustLevel.HUMAN_VERIFIED,
            ticket_id="CR-002",
            parent_session_id="cr002-old",
        )
    )
    res = runner.invoke(app, ["show", "cr002-show-lineage"])
    assert res.exit_code == 0, res.stdout
    assert "HUMAN_VERIFIED" in res.stdout
    assert "Ticket=CR-002" in res.stdout
    assert "Parent=cr002-old" in res.stdout
