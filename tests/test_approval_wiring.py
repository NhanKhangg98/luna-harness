"""Approval_Guard wired into every approval path (Requirements 1, 3)."""
from __future__ import annotations

from pathlib import Path

import pytest

from luna.core.errors import HumanApprovalRequiredError
from luna.core.events import EventBus, EventType
from luna.core.persistence import SessionStorage
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_approval_request
from luna.core.tickets import ChangeRequest, CRStatus, DoorType, TicketManager, TicketStorage


def _cr_env(tmp_path: Path, guard: ApprovalGuard | None) -> tuple[TicketManager, EventBus, ChangeRequest]:
    bus = EventBus()
    manager = TicketManager(
        storage=TicketStorage(tmp_path / "tickets"),
        event_bus=bus,
        session_storage=SessionStorage(tmp_path / "sessions"),
        approval_guard=guard,
    )
    cr = manager.create_cr("Đổi schema", "Thêm cột", door_type=DoorType.TYPE_1)
    cr = manager.assess_cr(cr.ticket_id, impact_summary="Ảnh hưởng DB")
    return manager, bus, cr


def test_cr_type1_without_credential_stays_hitl_pending_and_records_denial(tmp_path: Path, signing_kit) -> None:
    manager, bus, cr = _cr_env(tmp_path, ApprovalGuard(signing_kit.approver))
    with pytest.raises(HumanApprovalRequiredError) as err:
        manager.approve_cr(cr.ticket_id, reason="agent tries", claimed_name="Lead", claimed_signoff="ok")
    assert err.value.code == "HUMAN_APPROVAL_REQUIRED"
    stored = manager.storage.get_cr(cr.ticket_id)
    assert stored.status == CRStatus.HITL_PENDING
    denied = stored.history[-1]
    assert denied["action"] == "CR_APPROVAL_DENIED"
    assert denied["details"]["outcome"] == "denied"
    assert denied["details"]["denial_reason"] == "CREDENTIAL_MISSING"
    assert denied["details"]["identity"] == "unknown"
    assert denied["details"]["claimed_name"] == "Lead"
    assert stored.decision_actor == ""
    denial_events = [e for e in bus.history if e.event_type == EventType.APPROVAL_DENIED]
    assert len(denial_events) == 1
    assert denial_events[0].payload["denial_reason"] == "CREDENTIAL_MISSING"
    assert denial_events[0].payload["checkpoint_id"] == "cr-cr-001"


def test_cr_type1_with_valid_credential_is_approved(tmp_path: Path, signing_kit) -> None:
    manager, _, cr = _cr_env(tmp_path, ApprovalGuard(signing_kit.approver))
    credential = signing_kit.approver.issue(cr_approval_request(cr), ttl_seconds=300)
    approved = manager.approve_cr(cr.ticket_id, reason="Owner ok", credential=credential, claimed_name="Lukas")
    assert approved.status == CRStatus.APPROVED
    assert approved.decision_actor == "lukas"
    assert approved.approval_channel == "signed_key"
    details = approved.history[-1]["details"]
    assert details["identity_verification"] == "verified"
    assert details["key_fingerprint"] == signing_kit.fingerprint
    assert len(details["credential_ref"]) == 16


def test_cr_type1_without_guard_is_denied(tmp_path: Path, signing_kit) -> None:
    manager, _, cr = _cr_env(tmp_path, None)
    credential = signing_kit.approver.issue(cr_approval_request(cr), ttl_seconds=300)
    with pytest.raises(HumanApprovalRequiredError) as err:
        manager.approve_cr(cr.ticket_id, reason="no guard", credential=credential)
    assert err.value.details["denial_reason"] == "APPROVER_UNAVAILABLE"
    assert manager.storage.get_cr(cr.ticket_id).status == CRStatus.HITL_PENDING


def test_cr_reject_records_rejected_audit(tmp_path: Path, signing_kit) -> None:
    manager, _, cr = _cr_env(tmp_path, ApprovalGuard(signing_kit.approver))
    rejected = manager.reject_cr(cr.ticket_id, reason="not now", claimed_name="Lukas")
    assert rejected.status == CRStatus.REJECTED
    assert rejected.decision_actor == "unknown"
    assert rejected.decision_claimed_name == "Lukas"
    details = rejected.history[-1]["details"]
    assert rejected.history[-1]["action"] == "CR_REJECTED"
    assert details["outcome"] == "rejected"
    assert details["identity_verification"] == "unverified"
    assert details["channel"] == "cli_unverified"


def test_cr_content_change_after_presign_invalidates_credential(tmp_path: Path, signing_kit) -> None:
    manager, _, cr = _cr_env(tmp_path, ApprovalGuard(signing_kit.approver))
    credential = signing_kit.approver.issue(cr_approval_request(cr), ttl_seconds=300)
    stored = manager.storage.get_cr(cr.ticket_id)
    stored.impact_summary = "Ảnh hưởng DB và API"
    manager.storage.save(stored)
    with pytest.raises(HumanApprovalRequiredError) as err:
        manager.approve_cr(cr.ticket_id, reason="stale", credential=credential)
    assert err.value.details["denial_reason"] == "CONTENT_HASH_MISMATCH"


def test_mcp_type1_hits_guard_before_preconditions_cli_keeps_order(tmp_path: Path, signing_kit) -> None:
    """Owner decision 2026-12-04 (A): MCP -> guard first; CLI -> preconditions first."""
    from luna.core.state import PipelineStatus, SessionState, SessionTrustLevel

    sessions = SessionStorage(tmp_path / "sessions")
    sessions.save(
        SessionState(
            session_id="sess-self",
            title="t",
            status=PipelineStatus.HITL_PENDING,
            trust_level=SessionTrustLevel.SELF_EVALUATED,
        )
    )
    bus = EventBus()
    manager = TicketManager(
        storage=TicketStorage(tmp_path / "tickets"),
        event_bus=bus,
        session_storage=sessions,
        approval_guard=ApprovalGuard(signing_kit.approver),
    )
    cr = manager.create_cr("Đổi schema", "Thêm cột", session_id="sess-self", door_type=DoorType.TYPE_1)
    manager.assess_cr(cr.ticket_id, impact_summary="DB")
    with pytest.raises(HumanApprovalRequiredError) as err:
        manager.approve_cr(cr.ticket_id, reason="", entry_point="mcp")
    assert err.value.details["denial_reason"] == "ENTRY_POINT_FORBIDDEN"
    assert manager.storage.get_cr(cr.ticket_id).history[-1]["action"] == "CR_APPROVAL_DENIED"
    assert any(e.event_type == EventType.APPROVAL_DENIED for e in bus.history)
    with pytest.raises(ValueError, match="CR_SESSION_BLOCKED"):
        manager.approve_cr(cr.ticket_id, reason="cli caller", entry_point="cli")
    assert manager.storage.get_cr(cr.ticket_id).status == CRStatus.HITL_PENDING