"""Wave 2 Tests for CR-002: Per-Ticket Session Lineage & CR Cross-Locks (Session + CRITICAL BUG)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.core.errors import HumanApprovalRequiredError
from luna.core.persistence import SessionStorage
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_approval_request
from luna.core.state import PipelineStatus, SessionState, SessionTrustLevel
from luna.core.tickets import BugSeverity, DoorType, TicketManager, TicketStorage

# cũ → mới (1B): cũ `create_cr(door_type=TYPE_2)` tạo thẳng CR Type-2; mới điều đó cần chữ ký người duyệt,
# nên test (không nói về phân loại) lấy một CR Type-2 đời cũ qua `create_type2_cr`.
from tests.ticket_helpers import create_type2_cr

runner = CliRunner()


def _make_pass_payload() -> dict:
    dims = [
        ("scope_context", "Scope & Context"),
        ("business_flow", "Business Flow"),
        ("data_validation", "Data & Validation"),
        ("integration_api", "Integration & API"),
        ("security_nfr", "Security & NFR"),
        ("ui_behavior", "UI Behavior"),
    ]
    return {
        "topic": "CR-002 Lineage Feature",
        "dimensions": [
            {"dimension_key": k, "dimension_name": n, "score": 4.2, "captured": ["Detail"], "gaps": []}
            for k, n in dims
        ],
        "weighted_score": 1.0,
        "verdict": "FAIL",
        "follow_up_questions": [],
        "next_steps": ["Next"],
    }


def _setup_managers(tmp_path: Path) -> tuple[SessionStorage, TicketStorage, TicketManager]:
    sessions = SessionStorage(storage_dir=tmp_path / "sessions")
    tickets = TicketStorage(tickets_dir=tmp_path / "tickets")
    manager = TicketManager(storage=tickets, session_storage=sessions)
    return sessions, tickets, manager


def test_parallel_independent_tickets_bind_separate_sessions_freely(tmp_path: Path) -> None:
    sessions, _, manager = _setup_managers(tmp_path)
    sessions.save(SessionState(session_id="sess-cr1", title="CR1 Session"))
    sessions.save(SessionState(session_id="sess-cr2", title="CR2 Session"))

    cr1 = manager.create_cr("Ticket 1", "Independent scope 1")
    cr2 = manager.create_cr("Ticket 2", "Independent scope 2")

    bound1 = manager.bind_session(cr1.ticket_id, "sess-cr1")
    bound2 = manager.bind_session(cr2.ticket_id, "sess-cr2")

    assert bound1.session_id == "sess-cr1"
    assert bound2.session_id == "sess-cr2"
    assert sessions.get("sess-cr1").ticket_id == cr1.ticket_id  # type: ignore[union-attr]
    assert sessions.get("sess-cr2").ticket_id == cr2.ticket_id  # type: ignore[union-attr]


def test_same_ticket_floating_session_blocked_and_valid_supersede_preserves_history(tmp_path: Path) -> None:
    sessions, _, manager = _setup_managers(tmp_path)
    sessions.save(SessionState(session_id="sess-fail-01", title="Failed Run", status=PipelineStatus.FAILED))
    sessions.save(SessionState(session_id="sess-new-02", title="Retry Run", status=PipelineStatus.RUNNING))

    cr = manager.create_cr("Hardening", "Enforce lineage", session_id="sess-fail-01")

    # 1. Floating session without supersede -> BLOCKED
    with pytest.raises(ValueError, match="SESSION_LINEAGE_VIOLATION"):
        manager.bind_session(cr.ticket_id, "sess-new-02")

    # 2. Supersede with empty reason -> BLOCKED
    with pytest.raises(ValueError, match="SESSION_LINEAGE_VIOLATION"):
        manager.bind_session(cr.ticket_id, "sess-new-02", supersede_session_id="sess-fail-01", reason="   ")

    # 3. Supersede with wrong old session ID -> BLOCKED
    with pytest.raises(ValueError, match="SESSION_LINEAGE_VIOLATION"):
        manager.bind_session(cr.ticket_id, "sess-new-02", supersede_session_id="wrong-sid", reason="retry")

    # 4. Valid supersede -> ALLOWED and preserves full history
    updated = manager.bind_session(
        cr.ticket_id,
        "sess-new-02",
        supersede_session_id="sess-fail-01",
        reason="Recovered from transient provider timeout",
        actor="Lead",
    )
    assert updated.session_id == "sess-new-02"
    assert updated.session_history == ["sess-fail-01", "sess-new-02"]

    old_sess = sessions.get("sess-fail-01")
    new_sess = sessions.get("sess-new-02")
    assert old_sess is not None and new_sess is not None
    assert old_sess.status == PipelineStatus.SUPERSEDED
    assert old_sess.superseded_by == "sess-new-02"
    assert "timeout" in old_sess.supersede_reason
    assert new_sess.parent_session_id == "sess-fail-01"
    assert new_sess.ticket_id == cr.ticket_id


def test_cli_evaluate_ticket_lineage_and_cr_show(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sessions_dir = tmp_path / "sessions"
    tickets_dir = tmp_path / "tickets"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tickets_dir))

    tm = TicketManager(storage=TicketStorage(tickets_dir), session_storage=SessionStorage(sessions_dir))
    cr = tm.create_cr("CLI Lineage CR", "Test CLI --ticket and --supersede")

    payload_file = tmp_path / "intake.json"
    payload_file.write_text(json.dumps(_make_pass_payload()), encoding="utf-8")

    # First evaluate binds s1 -> exit 2 (HITL_PENDING)
    r1 = runner.invoke(app, ["evaluate", str(payload_file), "--session-id", "s1", "--ticket", cr.ticket_id])
    assert r1.exit_code == 2, r1.stdout

    # Second evaluate with floating s2 -> BLOCKED (exit 1) and s2 NOT persisted
    r2 = runner.invoke(app, ["evaluate", str(payload_file), "--session-id", "s2", "--ticket", cr.ticket_id])
    assert r2.exit_code == 1
    assert "SESSION_LINEAGE_VIOLATION" in r2.stdout
    assert SessionStorage(sessions_dir).get("s2") is None

    # Third evaluate with valid --supersede -> exit 2 and s1 becomes SUPERSEDED
    r3 = runner.invoke(
        app,
        [
            "evaluate",
            str(payload_file),
            "--session-id",
            "s2",
            "--ticket",
            cr.ticket_id,
            "--supersede",
            "s1",
            "--supersede-reason",
            "Updated intake answers",
        ],
    )
    assert r3.exit_code == 2, r3.stdout
    assert SessionStorage(sessions_dir).get("s1").status == PipelineStatus.SUPERSEDED  # type: ignore[union-attr]
    assert SessionStorage(sessions_dir).get("s2").parent_session_id == "s1"  # type: ignore[union-attr]

    # `luna cr show` renders lineage
    r_show = runner.invoke(app, ["cr", "show", cr.ticket_id])
    assert r_show.exit_code == 0, r_show.stdout
    assert "s1 -> s2" in r_show.stdout


def test_cr_cross_lock_blocks_unverified_or_failed_session(tmp_path: Path) -> None:
    sessions, _, manager = _setup_managers(tmp_path)

    # Case A: SELF_EVALUATED session blocks approve_cr
    sessions.save(
        SessionState(
            session_id="sess-self",
            title="Self Eval",
            status=PipelineStatus.HITL_PENDING,
            trust_level=SessionTrustLevel.SELF_EVALUATED,
        )
    )
    cr_a = manager.create_cr("CR Self", "Desc", session_id="sess-self", door_type=DoorType.TYPE_1)
    manager.assess_cr(cr_a.ticket_id, "Impact A")
    with pytest.raises(ValueError, match="CR_SESSION_BLOCKED"):
        manager.approve_cr(cr_a.ticket_id, "Trying to approve unverified")

    # Case B: FAILED session blocks approve_cr
    sessions.save(
        SessionState(
            session_id="sess-failed",
            title="Failed",
            status=PipelineStatus.FAILED,
            trust_level=SessionTrustLevel.BLIND_REVIEWED,
        )
    )
    cr_b = create_type2_cr(manager, "CR Failed", "Desc", session_id="sess-failed")
    manager.assess_cr(cr_b.ticket_id, "Impact B")
    with pytest.raises(ValueError, match="CR_SESSION_BLOCKED"):
        manager.approve_cr(cr_b.ticket_id, "Trying to approve failed")


def test_cr_cross_lock_blocks_critical_bug_but_allows_low_bug(tmp_path: Path, signing_kit) -> None:
    sessions, _, manager = _setup_managers(tmp_path)
    manager.approval_guard = ApprovalGuard(signing_kit.approver)
    sessions.save(
        SessionState(
            session_id="sess-verified",
            title="Verified",
            status=PipelineStatus.RUNNING,
            trust_level=SessionTrustLevel.HUMAN_VERIFIED,
        )
    )

    cr = manager.create_cr("CR With Bugs", "Desc", session_id="sess-verified", door_type=DoorType.TYPE_1)
    manager.assess_cr(cr.ticket_id, "Impact verified")

    # LOW bug (like BUG-002) MUST NOT block CR approval
    low_bug = manager.create_bug("Low bug", "Transient timeout", severity=BugSeverity.LOW, session_id="sess-verified")
    assert low_bug.severity == BugSeverity.LOW

    # CRITICAL bug MUST block CR approval
    crit_bug = manager.create_bug(
        "Critical auth bypass",
        "Auth bypass in CLI",
        severity=BugSeverity.CRITICAL,
        session_id="sess-verified",
    )
    with pytest.raises(ValueError, match="CR_BLOCKED_BY_CRITICAL_BUG"):
        manager.approve_cr(cr.ticket_id, "Should be blocked by critical bug")

    # Closing the CRITICAL bug unblocks CR approval and apply (while LOW bug stays open)
    manager.triage_bug(crit_bug.ticket_id, root_cause="Fixed guard")
    manager.start_bug(crit_bug.ticket_id)
    manager.verify_bug(crit_bug.ticket_id, evidence="pytest 100% pass")
    manager.close_bug(crit_bug.ticket_id)

    # cũ -> mới (task 4.2): cũ duyệt Type-1 không cần gì sau khi đóng bug; mới cần credential.
    # Các ValueError của cross-lock ở trên giữ nguyên vì tiền điều kiện được kiểm trước guard.
    with pytest.raises(HumanApprovalRequiredError):
        manager.approve_cr(cr.ticket_id, "Critical bug resolved, no credential")
    credential = signing_kit.approver.issue(
        cr_approval_request(manager.storage.get_cr(cr.ticket_id)), ttl_seconds=300
    )
    approved = manager.approve_cr(cr.ticket_id, "Critical bug resolved, Owner approves", credential=credential)
    assert approved.status.value == "APPROVED"
    applied = manager.apply_cr(cr.ticket_id)
    assert applied.status.value == "APPLIED"
