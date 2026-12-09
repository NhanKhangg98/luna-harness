"""Unit, CLI, and Negative/Adversarial Tests for CR & Bug Ticket Lifecycle (Wave 5A)."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.core.errors import HumanApprovalRequiredError
from luna.core.events import EventBus, EventType
from luna.core.persistence import SessionStorage
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_approval_request
from luna.core.state import SessionState
from luna.core.tickets import (
    BugSeverity,
    BugStatus,
    CRStatus,
    DoorType,
    TicketManager,
    TicketStorage,
    validate_ticket_id,
)
from tests.storage_helpers import env_session_storage

# cũ → mới (1B): cũ `create_cr(door_type=TYPE_2)` tạo thẳng CR Type-2; mới điều đó cần chữ ký người duyệt,
# nên test (không nói về phân loại) lấy một CR Type-2 đời cũ qua `create_type2_cr`.
from tests.ticket_helpers import create_type2_cr

# cũ → mới (task 24.2): cũ `SessionStorage()` / `TicketStorage()` tự đọc LUNA_STORAGE_DIR / LUNA_TICKETS_DIR;
# mới lớp lõi không đọc môi trường, nên test lấy thư mục từ LunaSettings (tests/storage_helpers.py).

runner = CliRunner()


def _make_env(
    tmp_path: Path, guard: ApprovalGuard | None = None
) -> tuple[SessionStorage, TicketStorage, EventBus, TicketManager, SessionState]:
    sess_storage = SessionStorage(storage_dir=tmp_path / "sessions")
    ticket_storage = TicketStorage(tickets_dir=tmp_path / "tickets")
    bus = EventBus()
    manager = TicketManager(
        storage=ticket_storage, event_bus=bus, session_storage=sess_storage, approval_guard=guard
    )
    session = SessionState(session_id="sess-cr-01", title="Test v0.3 Session")
    sess_storage.save(session)
    return sess_storage, ticket_storage, bus, manager, session


def test_cr_type1_full_lifecycle_and_spec_version_bump(tmp_path: Path, signing_kit) -> None:
    sess_storage, ticket_storage, bus, manager, session = _make_env(tmp_path, ApprovalGuard(signing_kit.approver))

    cr = manager.create_cr(
        title="Add OAuth2 PKCE",
        description="Switch login flow from basic auth to OAuth2 PKCE.",
        session_id=session.session_id,
        door_type=DoorType.TYPE_1,
        affected_task_ids=["TASK-01", "TASK-02"],
    )
    assert cr.ticket_id == "CR-001"
    assert cr.status == CRStatus.OPEN

    assessed = manager.assess_cr(
        "CR-001",
        impact_summary="Changes auth schema and API token contract.",
    )
    assert assessed.status == CRStatus.HITL_PENDING

    # cũ -> mới (task 4.2): cũ duyệt Type-1 chỉ với actor="Lukas" và decision_actor == "Lukas";
    # mới cần credential, decision_actor là nhãn khoá đã kiểm, "Lukas" nằm ở decision_claimed_name.
    credential = signing_kit.approver.issue(cr_approval_request(assessed), ttl_seconds=300)
    approved = manager.approve_cr(
        "CR-001", reason="Owner reviewed security benefits.", credential=credential, claimed_name="Lukas"
    )
    assert approved.status == CRStatus.APPROVED
    assert approved.decision_actor == "lukas"
    assert approved.decision_claimed_name == "Lukas"
    assert approved.approval_channel == "signed_key"
    assert approved.history[-1]["details"]["key_fingerprint"] == signing_kit.fingerprint

    applied = manager.apply_cr("CR-001")
    assert applied.status == CRStatus.APPLIED
    assert applied.spec_version == "1.1"

    updated_session = sess_storage.get(session.session_id)
    assert updated_session is not None
    assert updated_session.spec_version == "1.1"
    assert any(entry.action == "CR_APPLIED" for entry in updated_session.audit_log)
    assert ticket_storage.list_open_for_session(session.session_id) == []

    event_types = [ev.event_type for ev in bus.history]
    assert EventType.TICKET_CREATED in event_types
    assert EventType.HITL_REQUESTED in event_types
    assert EventType.TICKET_TRANSITIONED in event_types


def test_cr_type2_direct_approve_after_assess(tmp_path: Path) -> None:
    _, _, _, manager, _ = _make_env(tmp_path)
    cr = create_type2_cr(manager, "Refactor helper", "Internal rename only.")
    assessed = manager.assess_cr(cr.ticket_id, impact_summary="Zero contract change.")
    assert assessed.status == CRStatus.IMPACT_ASSESSED

    # cũ -> mới (task 4.2): cũ truyền allow_type1_approval=False; mới không còn tham số này,
    # Type-2 duyệt không cần credential và audit ghi unverified.
    approved = manager.approve_cr(cr.ticket_id, reason="Low risk internal refactor.")
    assert approved.status == CRStatus.APPROVED
    assert approved.decision_actor == "unknown"
    assert approved.approval_channel == "cli_unverified"
    assert approved.history[-1]["details"]["identity_verification"] == "unverified"


def test_bug_full_lifecycle_and_evidence_gate(tmp_path: Path) -> None:
    _, ticket_storage, _, manager, session = _make_env(tmp_path)
    bug = manager.create_bug(
        title="Timeout leak on retry",
        description="HTTP client does not close socket on 503.",
        severity=BugSeverity.HIGH,
        session_id=session.session_id,
        repro_steps="Run retry test against mock 503.",
    )
    assert bug.ticket_id == "BUG-001"
    assert bug.status == BugStatus.OPEN

    triaged = manager.triage_bug("BUG-001", severity=BugSeverity.CRITICAL, root_cause="Missing context manager.")
    assert triaged.status == BugStatus.TRIAGED
    assert triaged.severity == BugSeverity.CRITICAL

    started = manager.start_bug("BUG-001")
    assert started.status == BugStatus.IN_PROGRESS

    verified = manager.verify_bug("BUG-001", evidence="pytest tests/test_retry.py: 12 passed", resolution="Added async with.")
    assert verified.status == BugStatus.VERIFIED
    assert len(verified.evidence_refs) == 1

    closed = manager.close_bug("BUG-001")
    assert closed.status == BugStatus.CLOSED
    assert ticket_storage.list_open_for_session(session.session_id) == []


# --- Negative & Adversarial Tests ---


@pytest.mark.parametrize("bad_id", ["", "../CR-001", "CR-1", "BUG-001/../../etc", "cr-001", "TASK-001"])
def test_validate_ticket_id_blocks_traversal_and_malformed(bad_id: str) -> None:
    with pytest.raises(ValueError):
        validate_ticket_id(bad_id)


def test_cr_adversarial_transitions_and_mcp_type1_approval_block(tmp_path: Path, signing_kit) -> None:
    _, ticket_storage, _, manager, _ = _make_env(tmp_path, ApprovalGuard(signing_kit.approver))
    cr = manager.create_cr("Schema breaking change", "Drop legacy column.", door_type=DoorType.TYPE_1)

    # Cannot approve directly from OPEN (skipping assess)
    with pytest.raises(ValueError, match="HITL_PENDING"):
        manager.approve_cr(cr.ticket_id, reason="Skip assess")

    # Cannot apply before APPROVED
    with pytest.raises(ValueError, match="APPROVED"):
        manager.apply_cr(cr.ticket_id)

    manager.assess_cr(cr.ticket_id, impact_summary="Breaks old snapshots.")

    # cũ -> mới (task 4.2): cũ PermissionError khi allow_type1_approval=False rồi duyệt Type-1 không cần gì;
    # mới HumanApprovalRequiredError với entry_point="mcp", không credential cũng bị từ chối,
    # có credential mới được duyệt.
    credential = signing_kit.approver.issue(cr_approval_request(ticket_storage.get_cr(cr.ticket_id)), ttl_seconds=300)
    with pytest.raises(HumanApprovalRequiredError) as mcp_err:
        manager.approve_cr(cr.ticket_id, reason="Self-approved by agent", entry_point="mcp", credential=credential)
    assert mcp_err.value.code == "HUMAN_APPROVAL_REQUIRED"
    assert mcp_err.value.details["denial_reason"] == "ENTRY_POINT_FORBIDDEN"

    with pytest.raises(HumanApprovalRequiredError) as cli_err:
        manager.approve_cr(cr.ticket_id, reason="No credential")
    assert cli_err.value.details["denial_reason"] == "CREDENTIAL_MISSING"
    assert ticket_storage.get_cr(cr.ticket_id).status == CRStatus.HITL_PENDING

    # Empty approval reason rejected
    with pytest.raises(ValueError, match="reason"):
        manager.approve_cr(cr.ticket_id, reason="   ")

    manager.approve_cr(cr.ticket_id, reason="Human signed off", credential=credential)
    manager.apply_cr(cr.ticket_id)

    # Cannot reject terminal APPLIED CR
    with pytest.raises(ValueError, match="terminal"):
        manager.reject_cr(cr.ticket_id, reason="Too late")


def test_bug_adversarial_fake_close_and_nonexistent_session(tmp_path: Path) -> None:
    _, _, _, manager, _ = _make_env(tmp_path)

    # Fail-closed when linking to non-existent session
    with pytest.raises(ValueError, match="does not exist"):
        manager.create_bug("Orphan", "Desc", session_id="ghost-session")

    bug = manager.create_bug("Silent skip", "Tests skipped silently.")

    # Cannot skip directly to start/verify/close
    with pytest.raises(ValueError):
        manager.start_bug(bug.ticket_id)
    with pytest.raises(ValueError):
        manager.close_bug(bug.ticket_id)

    manager.triage_bug(bug.ticket_id)
    manager.start_bug(bug.ticket_id)

    # Empty/whitespace verification evidence blocked (L-04)
    with pytest.raises(ValueError, match="evidence"):
        manager.verify_bug(bug.ticket_id, evidence="   ")


def test_ticket_dlp_redacts_secrets(tmp_path: Path) -> None:
    _, _, _, manager, _ = _make_env(tmp_path)
    secret_key = "AIzaSyD" + "A" * 32
    bug = manager.create_bug(
        title=f"Leak {secret_key}",
        description="Contact admin@company.com with token ghp_" + "x" * 36,
    )
    assert secret_key not in bug.title
    assert "ghp_" not in bug.description
    assert "admin@company.com" not in bug.description


def test_concurrent_ticket_allocation_has_no_id_collisions(tmp_path: Path) -> None:
    _, _, _, manager, _ = _make_env(tmp_path)

    def _create(idx: int) -> str:
        cr = manager.create_cr(title=f"Concurrent CR {idx}", description=f"Change {idx}")
        return cr.ticket_id

    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(_create, range(10)))

    assert len(set(ids)) == 10
    assert sorted(ids) == [f"CR-{i:03d}" for i in range(1, 11)]


def test_cli_cr_bug_json_and_show_integration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))

    sess = SessionState(session_id="cli-sess-01", title="CLI Ticket Test")
    env_session_storage().save(sess)

    # Create CR with --json
    res_create = runner.invoke(
        app,
        [
            "cr",
            "create",
            "--title",
            "Add Rate Limit",
            "--desc",
            "Enforce 60 req/min",
            "--session-id",
            "cli-sess-01",
            "--json",
        ],
    )
    assert res_create.exit_code == 0, res_create.output
    data = json.loads(res_create.output)
    assert data["ok"] is True
    assert data["ticket"]["ticket_id"] == "CR-001"

    # Assess Type-1 CR -> HITL_PENDING with exit code 2
    res_assess = runner.invoke(
        app,
        ["cr", "assess", "CR-001", "--impact", "Updates API gateway config", "--json"],
    )
    assert res_assess.exit_code == 2
    assess_data = json.loads(res_assess.output)
    assert assess_data["ticket"]["status"] == "HITL_PENDING"

    # Create Bug linked to session
    res_bug = runner.invoke(
        app,
        [
            "bug",
            "create",
            "--title",
            "500 on empty payload",
            "--desc",
            "Unhandled KeyError",
            "--severity",
            "HIGH",
            "--session-id",
            "cli-sess-01",
            "--json",
        ],
    )
    assert res_bug.exit_code == 0
    bug_data = json.loads(res_bug.output)
    assert bug_data["ticket"]["ticket_id"] == "BUG-001"

    # `luna show --json` includes both open tickets
    res_show = runner.invoke(app, ["show", "cli-sess-01", "--json"])
    assert res_show.exit_code == 0
    show_data = json.loads(res_show.output)
    assert show_data["ok"] is True
    open_ids = {t["ticket_id"] for t in show_data["open_tickets"]}
    assert open_ids == {"CR-001", "BUG-001"}

    # Bug verify fails with exit code 1 when evidence is blank
    runner.invoke(app, ["bug", "triage", "BUG-001", "--json"])
    runner.invoke(app, ["bug", "start", "BUG-001", "--json"])
    res_bad_verify = runner.invoke(app, ["bug", "verify", "BUG-001", "--evidence", "   ", "--json"])
    assert res_bad_verify.exit_code == 1
    assert json.loads(res_bad_verify.output)["ok"] is False
