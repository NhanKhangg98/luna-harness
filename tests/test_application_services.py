"""Requirement 20.1: IntakeService and VerificationService (task 25.3)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from luna.application.intake import SELF_EVALUATED_CHECKPOINT_TITLE, IntakeService
from luna.application.verification import MISSING_BASELINE, VerificationService
from luna.core.errors import InvalidSessionIdError, NotFoundError
from luna.core.persistence import SessionStorage
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.test_integrity import BASELINE_OK, TAMPERED_BASELINE, baseline_object_id
from luna.core.state import PipelineStatus, SessionState, SessionTrustLevel
from luna.core.tickets import DoorType, TicketManager, TicketStorage
from luna.phases.b0_intake.models import IntakeAnalysisResult
from tests.approval_fakes import HmacFakeApprover

DIMS = ["scope_context", "business_flow", "data_validation", "integration_api", "security_nfr", "ui_behavior"]


def _payload(score: float, topic: str = "Thanh toán VietQR") -> IntakeAnalysisResult:
    return IntakeAnalysisResult.model_validate(
        {
            "topic": topic,
            "dimensions": [
                {"dimension_key": k, "dimension_name": k, "score": score, "captured": ["c"], "gaps": []} for k in DIMS
            ],
            "weighted_score": 1.0,
            "verdict": "FAIL",
            "follow_up_questions": [],
            "next_steps": [],
        }
    )


@pytest.fixture
def storage(tmp_path: Path) -> SessionStorage:
    return SessionStorage(tmp_path / "sessions")


# ---- IntakeService -----------------------------------------------------------------------------------
def test_intake_service_evaluates_and_persists(storage: SessionStorage) -> None:
    evaluation = IntakeService(session_storage=storage, actor="NativeScaffold").evaluate(
        _payload(4.2), session_id="in-1", threshold=3.5
    )
    stored = storage.get("in-1")
    assert stored is not None and evaluation.saved_path.is_file()
    assert evaluation.verdict == "PASS"
    assert stored.status == PipelineStatus.HITL_PENDING
    assert stored.trust_level == SessionTrustLevel.SELF_EVALUATED
    assert stored.gate_results["Readiness_Gate_6Dim"]["verified"] is False
    assert stored.pending_checkpoint["gate_type"] == "intake_self_evaluated"
    assert stored.pending_checkpoint["title"] == SELF_EVALUATED_CHECKPOINT_TITLE
    assert stored.audit_log[-1]["actor"] == "NativeScaffold"
    # the deterministic gate event is in the session Event_Log, in both channels (Requirement 11)
    assert any(e["event_type"] == "gate_evaluated" for e in storage.get_events("in-1"))


@pytest.mark.parametrize(("score", "status"), [(1.5, PipelineStatus.FAILED), (3.0, PipelineStatus.RUNNING)])
def test_intake_service_fail_and_warn(storage: SessionStorage, score: float, status: PipelineStatus) -> None:
    IntakeService(session_storage=storage).evaluate(_payload(score), session_id="in-2")
    stored = storage.get("in-2")
    assert stored is not None and stored.status == status and stored.pending_checkpoint is None


def test_intake_service_overwrites_an_existing_session(storage: SessionStorage) -> None:
    service = IntakeService(session_storage=storage)
    service.evaluate(_payload(4.2), session_id="in-3")
    first = storage.get("in-3").revision
    service.evaluate(_payload(1.5), session_id="in-3")
    assert storage.get("in-3").revision > first


def test_intake_service_rejects_an_invalid_session_id_before_writing(storage: SessionStorage) -> None:
    with pytest.raises(InvalidSessionIdError):
        IntakeService(session_storage=storage).evaluate(_payload(4.2), session_id="../escape")
    assert list(storage.storage_dir.iterdir()) == []


def test_intake_service_binds_a_change_request(tmp_path: Path, storage: SessionStorage) -> None:
    tickets = TicketStorage(tmp_path / "tickets")
    cr = TicketManager(storage=tickets, session_storage=storage).create_cr("CR", "d", door_type=DoorType.TYPE_2)
    evaluation = IntakeService(session_storage=storage, ticket_storage=tickets).evaluate(
        _payload(4.2), session_id="in-4", ticket_id=cr.ticket_id
    )
    assert evaluation.session.ticket_id == cr.ticket_id
    assert tickets.get_cr(cr.ticket_id).session_id == "in-4"


def test_intake_service_redacts_secrets_before_storing(storage: SessionStorage) -> None:
    secret = "AIza" + "S" * 35
    IntakeService(session_storage=storage).evaluate(_payload(4.2, topic=f"key {secret}"), session_id="in-5")
    raw = (storage.storage_dir / "in-5.json").read_text(encoding="utf-8")
    assert secret not in raw


# ---- VerificationService: SAST ----------------------------------------------------------------------
def _py(tmp_path: Path, body: str) -> Path:
    f = tmp_path / "target.py"
    f.write_text(body, encoding="utf-8")
    return f


def test_verification_service_sast_scan(tmp_path: Path, storage: SessionStorage) -> None:
    storage.save(SessionState(session_id="v-1", title="t"))
    service = VerificationService(session_storage=storage, actor="BreakerCLI")
    outcome = service.sast_scan(_py(tmp_path, "import os\ndef run(x):\n    os.system(x)\n"), session_id="v-1")
    assert outcome.verdict == "FAIL" and outcome.report.sast_critical_count >= 1
    stored = storage.get("v-1")
    assert stored.artifacts["breaker_report"]["verdict"] == "FAIL"
    assert stored.gate_results["Adversarial_Breaker_Gate"]["verdict"] == "FAIL"
    assert stored.audit_log[-1]["action"] == "BREAKER_REPORT_ATTACHED"
    assert stored.artifacts["breaker_report"]["summary"].startswith("SAST phát hiện")
    clean = service.sast_scan(_py(tmp_path, "def add(a, b):\n    return a + b\n"))
    assert clean.verdict == "PASS" and clean.session is None


def test_verification_service_sast_scan_needs_an_existing_session(tmp_path: Path, storage: SessionStorage) -> None:
    service = VerificationService(session_storage=storage, actor="t")
    with pytest.raises(NotFoundError):
        service.sast_scan(_py(tmp_path, "x = 1\n"), session_id="missing")
    with pytest.raises(InvalidSessionIdError):
        service.sast_scan(_py(tmp_path, "x = 1\n"), session_id="../bad")


# ---- VerificationService: signed baseline ------------------------------------------------------------
def _suite(tmp_path: Path) -> Path:
    d = tmp_path / "suite"
    d.mkdir()
    (d / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    return d


def test_verification_service_verify_tests(tmp_path: Path, storage: SessionStorage) -> None:
    approver = HmacFakeApprover()
    storage.save(SessionState(session_id="v-2", title="t"))
    suite = _suite(tmp_path)
    tid = baseline_object_id(suite)
    service = VerificationService(session_storage=storage, actor="TestIntegrityCLI")
    baseline_file = tmp_path / "baseline.json"

    missing = service.verify_baseline(suite, tid, ApprovalGuard(approver), session_id="v-2", baseline_file=baseline_file)
    assert missing.status == MISSING_BASELINE and not missing.passed

    announced = []
    signed = service.snapshot_baseline(
        suite, tid, approver, session_id="v-2", baseline_file=baseline_file, announce=announced.append
    )
    assert announced and announced[0].object_id == tid
    assert storage.get("v-2").artifacts["baseline_test_suite_hash"] == signed.suite_hash

    ok = service.verify_baseline(suite, tid, ApprovalGuard(approver), session_id="v-2", baseline_file=baseline_file)
    assert ok.status == BASELINE_OK and ok.passed
    verified = storage.get("v-2").audit_log[-1]
    assert verified["action"] == "TEST_INTEGRITY_VERIFIED"
    assert set(verified["details"]) >= {"passed", "is_valid", "actual_hash", "tampered_count", "key_fingerprint"}

    (suite / "test_a.py").write_text("def test_a():\n    assert 1\n", encoding="utf-8")
    tampered = service.verify_baseline(suite, tid, ApprovalGuard(approver), session_id="v-2", baseline_file=baseline_file)
    assert tampered.status == BASELINE_OK and not tampered.passed
    assert storage.get("v-2").gate_results["Test_Integrity_Gate"]["verdict"] == "FAIL"


def test_verification_service_rejects_a_baseline_signed_by_an_unknown_key(tmp_path: Path, storage: SessionStorage) -> None:
    storage.save(SessionState(session_id="v-3", title="t"))
    suite = _suite(tmp_path)
    tid = baseline_object_id(suite)
    service = VerificationService(session_storage=storage, actor="MCPAdapter")
    service.snapshot_baseline(suite, tid, HmacFakeApprover(), session_id="v-3", baseline_file=tmp_path / "b.json")
    other = HmacFakeApprover()  # same fingerprint, its own random secret: the signature cannot verify
    rejected = service.verify_baseline(suite, tid, ApprovalGuard(other), session_id="v-3", baseline_file=tmp_path / "b.json")
    assert rejected.status != BASELINE_OK and rejected.result is None
    stored = storage.get("v-3")
    assert stored.audit_log[-1]["action"] == "TEST_INTEGRITY_BASELINE_REJECTED"  # decision 5: both channels log it
    assert stored.gate_results["Test_Integrity_Gate"]["verdict"] == "FAIL"


def test_unreadable_baseline_file_counts_as_missing(tmp_path: Path, storage: SessionStorage) -> None:
    bad = tmp_path / "baseline.json"
    bad.write_text("{not json", encoding="utf-8")
    suite = _suite(tmp_path)
    outcome = VerificationService(session_storage=storage, actor="t").verify_baseline(
        suite, baseline_object_id(suite), ApprovalGuard(None), baseline_file=bad
    )
    assert outcome.status == MISSING_BASELINE
    assert "Không đọc được file baseline" in outcome.detail
    assert TAMPERED_BASELINE != outcome.status


# ---- what CLI and MCP now store is the same, except the actor label (Owner decisions 1A, 2A) -----------
def _without_volatile(session: SessionState) -> dict:
    data = json.loads(session.model_dump_json())
    for key in ("created_at", "updated_at", "revision"):
        data.pop(key)
    for entry in data["audit_log"]:
        entry.pop("timestamp", None)
        entry.pop("actor", None)
    return data


def test_cli_and_mcp_evaluate_store_the_same_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from luna.adapters.mcp.server import LunaMCPService
    from luna.cli import app

    payload = _payload(4.2).model_dump_json()
    cli_dir, mcp_dir = tmp_path / "cli", tmp_path / "mcp"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(cli_dir))
    (tmp_path / "p.json").write_text(payload, encoding="utf-8")
    assert CliRunner().invoke(app, ["evaluate", str(tmp_path / "p.json"), "--session-id", "same"]).exit_code == 2
    LunaMCPService(workspace_root=tmp_path, sessions_dir=mcp_dir).evaluate_intake(payload, session_id="same")
    cli_session, mcp_session = SessionStorage(cli_dir).get("same"), SessionStorage(mcp_dir).get("same")
    assert cli_session.audit_log[-1]["actor"] == "NativeScaffold"
    assert mcp_session.audit_log[-1]["actor"] == "MCPAdapter"
    assert _without_volatile(cli_session) == _without_volatile(mcp_session)
