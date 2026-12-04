"""Approval_Guard wired into every approval path (Requirements 1, 3)."""
from __future__ import annotations

from pathlib import Path

import pytest

from luna.adapters.llm.antigravity import AntigravityNativeProvider
from luna.agents.delivery_manager import DeliveryManager
from luna.core.errors import HumanApprovalRequiredError
from luna.core.events import EventBus, EventType, HITLResolvedEvent
from luna.core.persistence import SessionStorage
from luna.core.rework import HITLAction
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_approval_request, session_approval_request
from luna.core.state import PipelineStatus, SessionState
from luna.core.tickets import ChangeRequest, CRStatus, DoorType, TicketManager, TicketStorage
from tests.approval_fakes import HmacFakeApprover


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

# --- Session checkpoints (task 4.3) -------------------------------------------------------


DOORS = {"type1": "type_1_one_way", "type2": "type_2_two_way"}


def _session_env(tmp_path: Path, gate_type: str, door: str, guard: ApprovalGuard | None):
    storage = SessionStorage(tmp_path / "sessions")
    sid = f"s-{gate_type.replace('_', '-')}"
    storage.save(
        SessionState(
            session_id=sid,
            title="t",
            status=PipelineStatus.HITL_PENDING,
            artifacts={
                "requirement": "Xây API hoàn tiền",
                "planning_spec": {"tasks_breakdown": []},
                "bezos_door_classification": {"door_type": DOORS[door], "reasons": ["Public API"]},
            },
            pending_checkpoint={
                "checkpoint_id": f"hitl-{gate_type}-{sid}",
                "phase": "b0_planning",
                "gate_type": gate_type,
                "title": "Checkpoint",
                "description": "d",
            },
        )
    )
    bus = EventBus()
    dm = DeliveryManager(
        llm=AntigravityNativeProvider(allow_demo_fallback=True), event_bus=bus, storage=storage, approval_guard=guard
    )
    return storage, bus, dm, sid


async def _expect_credential_required(tmp_path: Path, gate_type: str) -> None:
    approver = HmacFakeApprover()
    storage, _, dm, sid = _session_env(tmp_path, gate_type, "type1", ApprovalGuard(approver))
    with pytest.raises(HumanApprovalRequiredError) as err:
        await dm.resolve_hitl(sid, HITLAction.APPROVE, reason="agent", claimed_name="Lead", resume=False)
    assert err.value.details["denial_reason"] == "CREDENTIAL_MISSING"
    assert storage.get(sid).status == PipelineStatus.HITL_PENDING
    credential = approver.issue(session_approval_request(storage.get(sid)), ttl_seconds=300)
    done = await dm.resolve_hitl(sid, HITLAction.APPROVE, reason="owner", credential=credential, resume=False)
    assert done.status == PipelineStatus.RUNNING
    assert done.pending_checkpoint is None
    assert done.artifacts["type1_door_approved"] is True
    entry = done.human_feedback_history[-1]
    assert entry["identity"] == "fake-owner" and entry["identity_verification"] == "verified"
    assert entry["key_fingerprint"] == approver.fingerprint


async def test_session_type1_door_requires_credential(tmp_path: Path) -> None:
    await _expect_credential_required(tmp_path, "type1_door")


async def test_planning_gate_with_type1_plan_requires_credential(tmp_path: Path) -> None:
    await _expect_credential_required(tmp_path, "planning_gate")


async def test_dependency_audit_with_type1_plan_requires_credential(tmp_path: Path) -> None:
    await _expect_credential_required(tmp_path, "dependency_audit")


async def test_planning_gate_with_type2_plan_needs_no_credential(tmp_path: Path) -> None:
    _, _, dm, sid = _session_env(tmp_path, "planning_gate", "type2", ApprovalGuard(HmacFakeApprover()))
    done = await dm.resolve_hitl(sid, HITLAction.APPROVE, reason="ok", resume=False)
    assert done.status == PipelineStatus.RUNNING
    assert done.human_feedback_history[-1]["identity_verification"] == "unverified"


@pytest.mark.parametrize("gate_type", ["intake_gate", "intake_self_evaluated"])
async def test_intake_checkpoints_need_no_credential_and_record_unverified(tmp_path: Path, gate_type: str) -> None:
    _, _, dm, sid = _session_env(tmp_path, gate_type, "type1", None)
    done = await dm.resolve_hitl(sid, HITLAction.APPROVE, reason="ok", claimed_name="Lukas", resume=False)
    assert done.status == PipelineStatus.RUNNING
    entry = done.human_feedback_history[-1]
    assert entry["identity"] == "unknown"
    assert entry["identity_verification"] == "unverified"
    assert entry["channel"] == "cli_unverified"
    assert entry["claimed_name"] == "Lukas"
    assert done.audit_log[-1]["action"] == "HITL_APPROVE"


async def test_session_reject_records_rejected_audit(tmp_path: Path) -> None:
    _, _, dm, sid = _session_env(tmp_path, "type1_door", "type1", None)
    done = await dm.resolve_hitl(sid, HITLAction.REJECT, reason="no", resume=False)
    assert done.status == PipelineStatus.CANCELLED
    assert done.human_feedback_history[-1]["outcome"] == "rejected"
    assert done.human_feedback_history[-1]["identity"] == "unknown"


async def test_denied_session_approval_changes_nothing_but_audit(tmp_path: Path) -> None:
    storage, bus, dm, sid = _session_env(tmp_path, "type1_door", "type1", ApprovalGuard(HmacFakeApprover()))
    before = storage.get(sid).model_dump(mode="json")
    with pytest.raises(HumanApprovalRequiredError):
        await dm.resolve_hitl(sid, HITLAction.APPROVE, reason="agent", resume=True)
    after = storage.get(sid).model_dump(mode="json")
    for key in ("audit_log", "updated_at", "revision"):
        before.pop(key)
        after.pop(key)
    assert before == after
    log = storage.get(sid).audit_log
    assert log[-1]["action"] == "HITL_APPROVAL_DENIED"
    assert log[-1]["details"]["outcome"] == "denied"
    assert not any(isinstance(e, HITLResolvedEvent) for e in bus.history)
    assert [e.event_type for e in bus.history] == [EventType.APPROVAL_DENIED]


# --- Property 1: no approval path bypasses the guard (task 4.6) --------------------------

FP1 = "SHA256:" + "1" * 64


class SpyGuard(ApprovalGuard):
    """Returns a fixed outcome and records the on-disk status at the moment it is asked."""

    def __init__(self, accept: bool, probe) -> None:
        super().__init__(None)
        self.accept = accept
        self.probe = probe
        self.calls: list[str] = []

    def authorize(self, request, credential, *, entry_point, **kwargs):  # type: ignore[override]
        from luna.core.security.approval_audit import build_audit_record
        from luna.core.security.approval_guard import ApprovalDecision

        self.calls.append(self.probe())
        if self.accept:
            audit = build_audit_record(
                outcome="approved", entry_point=entry_point, verified_label="spy", key_fingerprint=FP1,
                credential_ref="0" * 16,
            )
            return ApprovalDecision(accepted=True, denial_reason=None, audit=audit)
        audit = build_audit_record(outcome="denied", entry_point=entry_point, denial_reason="CREDENTIAL_MISSING")
        return ApprovalDecision(accepted=False, denial_reason="CREDENTIAL_MISSING", audit=audit)


SESSION_KINDS = ["type1_door", "planning_gate", "dependency_audit"]
ENTRY_CASES = (
    [("cli_approve", k) for k in SESSION_KINDS]
    + [("delivery_manager", k) for k in SESSION_KINDS]
    + [("run_interactive", "type1_door")]
    + [("cli_cr_approve", "cr"), ("mcp_tool", "cr"), ("ticket_manager", "cr")]
)


def _run_case(entry: str, kind: str, accept: bool, tmp_path: Path, monkeypatch) -> tuple[SpyGuard, str]:
    import asyncio

    from typer.testing import CliRunner

    from luna.adapters.approval import wiring
    from luna.adapters.mcp.server import LunaMCPService
    from luna.cli import app

    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    monkeypatch.setenv("LUNA_WATCHDOG_TIMEOUT", "300")
    monkeypatch.delenv("LUNA_APPROVAL_TOKEN", raising=False)
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: HmacFakeApprover(unavailable=True))
    sessions = SessionStorage(tmp_path / "sessions")
    tickets = TicketStorage(tmp_path / "tickets")
    runner = CliRunner()

    if kind == "cr":
        manager = TicketManager(storage=tickets, session_storage=sessions)
        cr = manager.create_cr("Đổi schema", "Thêm cột", door_type=DoorType.TYPE_1)
        manager.assess_cr(cr.ticket_id, impact_summary="DB")
        def probe() -> str:
            return tickets.get_cr(cr.ticket_id).status.value

        spy = SpyGuard(accept, probe)
        if entry == "cli_cr_approve":
            monkeypatch.setattr(wiring, "make_guard", lambda approver: spy)
            runner.invoke(app, ["cr", "approve", cr.ticket_id, "--reason", "x"])
        elif entry == "mcp_tool":
            svc = LunaMCPService(workspace_root=tmp_path, sessions_dir=tmp_path / "sessions", tickets_dir=tmp_path / "tickets")
            svc.ticket_manager.approval_guard = spy
            svc.ticket_manage("cr", "approve", ticket_id=cr.ticket_id, reason="x")
        else:
            manager.approval_guard = spy
            try:
                manager.approve_cr(cr.ticket_id, reason="x")
            except HumanApprovalRequiredError:
                pass
        return spy, probe()

    if entry == "run_interactive":
        sid = "p1-run"
        def probe() -> str:
            current = sessions.get(sid)
            return current.status.value if current else "absent"

        spy = SpyGuard(accept, probe)
        monkeypatch.setattr(wiring, "make_guard", lambda approver: spy)
        runner.invoke(
            app,
            ["run", "Demo VietQR", "--offline-demo", "--session-id", sid, "-i"],
            input="approve\nok\nreject\nhuỷ\n",
        )
        return spy, probe()

    _, _, dm, sid = _session_env(tmp_path, kind, "type1", None)
    def probe() -> str:
        return sessions.get(sid).status.value

    spy = SpyGuard(accept, probe)
    if entry == "cli_approve":
        monkeypatch.setattr(wiring, "make_guard", lambda approver: spy)
        runner.invoke(app, ["approve", sid, "--reason", "x", "--no-resume"])
    else:
        dm.approval_guard = spy
        try:
            asyncio.run(dm.resolve_hitl(sid, HITLAction.APPROVE, reason="x", resume=False))
        except HumanApprovalRequiredError:
            pass
    return spy, probe()


PENDING = {"HITL_PENDING", "hitl_pending"}


@pytest.mark.parametrize("accept", [False, True], ids=["denied", "accepted"])
@pytest.mark.parametrize(("entry", "kind"), ENTRY_CASES)
def test_property1_no_entry_point_bypasses_guard(entry, kind, accept, tmp_path: Path, monkeypatch) -> None:
    spy, final_status = _run_case(entry, kind, accept, tmp_path, monkeypatch)
    assert len(spy.calls) >= 1, "guard was never asked"
    assert spy.calls[0] in PENDING, "state changed before the guard was asked"
    if entry != "run_interactive":
        assert len(spy.calls) == 1
    if accept:
        assert final_status not in PENDING
    elif entry == "run_interactive":
        assert final_status == "cancelled"  # denied, then the script chose reject
    else:
        assert final_status in PENDING
