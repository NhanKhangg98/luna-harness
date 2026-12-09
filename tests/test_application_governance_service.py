"""Requirement 20.1, 23.2: GovernanceService implements ticket, task and approval operations once.

Every ticket action has one success case and one error case at the service level (task 25.2). The
table `TICKET_CASES` is checked against `GovernanceService.TICKET_ACTIONS` (task 28.2).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from luna.application.governance import GovernanceService
from luna.application.parsing import parse_enum, parse_optional_enum
from luna.core.errors import HumanApprovalRequiredError, InvalidInputError, LunaError, NotFoundError
from luna.core.events import EventType, HITLResolvedEvent
from luna.core.persistence import SessionStorage
from luna.core.rework import HITLAction
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_approval_request, session_approval_request
from luna.core.state import PipelineStatus, SessionState
from luna.core.tasks import TaskStatus
from luna.core.tickets import BugSeverity, BugStatus, CRStatus, DoorType, TicketStorage
from tests.approval_fakes import HmacFakeApprover
from tests.ticket_helpers import create_type2_cr


@pytest.fixture
def approver() -> HmacFakeApprover:
    return HmacFakeApprover()


@pytest.fixture
def svc(tmp_path: Path, approver: HmacFakeApprover) -> GovernanceService:
    sessions = SessionStorage(tmp_path / "sessions")
    sessions.save(SessionState(session_id="s1", title="t"))
    return GovernanceService(
        session_storage=sessions,
        ticket_storage=TicketStorage(tmp_path / "tickets"),
        approval_guard=ApprovalGuard(approver),
    )


# ---- builders: each returns the id of a ticket in a known state ------------------------------------
def _cr(svc: GovernanceService, door: str = "type_2") -> str:
    # cũ → mới (1B): cũ `create_cr(door_type="type_2")` tạo thẳng CR Type-2; mới điều đó cần chữ ký người duyệt
    # (xem tests/test_door_classification_credential.py), nên builder lấy CR Type-2 đời cũ.
    if door == "type_2":
        return create_type2_cr(svc, "Rate limit", "60 req/min").ticket_id
    return svc.create_cr("Rate limit", "60 req/min", door_type=door).ticket_id


def _assessed(svc: GovernanceService, door: str = "type_2") -> str:
    tid = _cr(svc, door)
    svc.assess_cr(tid, "touches gateway")
    return tid


def _approved(svc: GovernanceService) -> str:
    tid = _assessed(svc)
    svc.approve_cr(tid, "ok")
    return tid


def _bug(svc: GovernanceService) -> str:
    return svc.create_bug("Crash", "NPE on login").ticket_id


def _triaged(svc: GovernanceService) -> str:
    tid = _bug(svc)
    svc.triage_bug(tid, severity="high")
    return tid


def _in_progress(svc: GovernanceService) -> str:
    tid = _triaged(svc)
    svc.start_bug(tid)
    return tid


def _verified(svc: GovernanceService) -> str:
    tid = _in_progress(svc)
    svc.verify_bug(tid, "pytest tests/test_login.py: 12 passed")
    return tid


@dataclass(frozen=True)
class Case:
    kind: str
    action: str
    ok: Callable[[GovernanceService], Any]
    check: Callable[[Any], bool]
    error: Callable[[GovernanceService], Any]
    raises: type[Exception]
    code: str | None = None


TICKET_CASES: list[Case] = [
    Case("cr", "create",
         # cũ → mới (1B): cũ " TYPE_2 " (tạo thẳng Type-2); mới " TYPE_1 ": vẫn kiểm cách đọc chữ hoa và khoảng trắng.
         lambda s: s.create_cr("T", "D", door_type=" TYPE_1 "),
         lambda r: r.status == CRStatus.OPEN and r.door_type == DoorType.TYPE_1,
         lambda s: s.create_cr("T", "D", door_type="type_9"), InvalidInputError, "VALIDATION_ERROR"),
    Case("cr", "assess",
         lambda s: s.assess_cr(_cr(s, "type_1"), "DB schema"),
         lambda r: r.status == CRStatus.HITL_PENDING,
         lambda s: s.assess_cr(_cr(s), "x", door_type="three"), InvalidInputError, "VALIDATION_ERROR"),
    Case("cr", "approve",
         lambda s: s.approve_cr(_assessed(s), "Type-2 ok"),
         lambda r: r.status == CRStatus.APPROVED,
         lambda s: s.approve_cr(_assessed(s, "type_1"), "agent"), HumanApprovalRequiredError, "HUMAN_APPROVAL_REQUIRED"),
    Case("cr", "reject",
         lambda s: s.reject_cr(_assessed(s), "not now"),
         lambda r: r.status == CRStatus.REJECTED,
         lambda s: s.reject_cr(_approved(s), "too late"), ValueError),
    Case("cr", "apply",
         lambda s: s.apply_cr(_approved(s), spec_version="2.0"),
         lambda r: r.status == CRStatus.APPLIED and r.spec_version == "2.0",
         lambda s: s.apply_cr(_cr(s)), ValueError),
    Case("cr", "list",
         lambda s: (_approved(s), _cr(s), s.list_crs(status=" approved "))[-1],
         lambda r: [t.status for t in r] == [CRStatus.APPROVED],
         lambda s: s.list_crs(status="DONE"), InvalidInputError, "VALIDATION_ERROR"),
    Case("cr", "show",
         lambda s: s.show_cr(_cr(s)),
         lambda r: r.ticket_id == "CR-001",
         lambda s: s.show_cr("CR-404"), NotFoundError, "NOT_FOUND"),
    Case("bug", "create",
         lambda s: s.create_bug("T", "D", severity=" high "),
         lambda r: r.severity == BugSeverity.HIGH and r.status == BugStatus.OPEN,
         lambda s: s.create_bug("T", "D", severity="urgent"), InvalidInputError, "VALIDATION_ERROR"),
    Case("bug", "triage",
         lambda s: s.triage_bug(_bug(s), severity="critical", root_cause="race"),
         lambda r: r.status == BugStatus.TRIAGED and r.severity == BugSeverity.CRITICAL,
         lambda s: s.triage_bug(_triaged(s)), ValueError),
    Case("bug", "start",
         lambda s: s.start_bug(_triaged(s)),
         lambda r: r.status == BugStatus.IN_PROGRESS,
         lambda s: s.start_bug(_bug(s)), ValueError),
    Case("bug", "verify",
         lambda s: s.verify_bug(_in_progress(s), "pytest: 3 passed", resolution="lock"),
         lambda r: r.status == BugStatus.VERIFIED and r.evidence_refs,
         lambda s: s.verify_bug(_in_progress(s), "   "), ValueError),
    Case("bug", "close",
         lambda s: s.close_bug(_verified(s)),
         lambda r: r.status == BugStatus.CLOSED,
         lambda s: s.close_bug(_in_progress(s)), ValueError),
    Case("bug", "list",
         lambda s: (_bug(s), s.create_bug("B", "D", severity="LOW"), s.list_bugs(severity="low"))[-1],
         lambda r: [t.severity for t in r] == [BugSeverity.LOW],
         lambda s: s.list_bugs(status="FIXED"), InvalidInputError, "VALIDATION_ERROR"),
    Case("bug", "show",
         lambda s: s.show_bug(_bug(s)),
         lambda r: r.ticket_id == "BUG-001",
         lambda s: s.show_bug("BUG-404"), NotFoundError, "NOT_FOUND"),
]
_CASE_IDS = [f"{c.kind}-{c.action}" for c in TICKET_CASES]


@pytest.mark.parametrize("case", TICKET_CASES, ids=_CASE_IDS)
def test_ticket_action_succeeds(case: Case, svc: GovernanceService) -> None:
    assert case.check(case.ok(svc))


@pytest.mark.parametrize("case", TICKET_CASES, ids=_CASE_IDS)
def test_ticket_action_fails_with_its_error(case: Case, svc: GovernanceService) -> None:
    with pytest.raises(case.raises) as info:
        case.error(svc)
    if case.code is not None:
        assert isinstance(info.value, LunaError)
        assert info.value.code == case.code


def test_every_ticket_action_has_a_service_level_test() -> None:
    """Task 28.2: an action the service offers without an entry in TICKET_CASES fails here."""
    covered = {(c.kind, c.action) for c in TICKET_CASES}
    assert covered == set(GovernanceService.TICKET_ACTIONS)
    for kind, action in GovernanceService.TICKET_ACTIONS:
        method = f"{action}_{kind}s" if action == "list" else f"{action}_{kind}"
        assert callable(getattr(GovernanceService, method)), method


def test_type1_cr_denial_leaves_it_pending(svc: GovernanceService) -> None:
    tid = _assessed(svc, "type_1")
    with pytest.raises(HumanApprovalRequiredError):
        svc.approve_cr(tid, "agent")
    assert svc.show_cr(tid).status == CRStatus.HITL_PENDING


def test_type1_cr_with_valid_credential_is_approved(svc: GovernanceService, approver: HmacFakeApprover) -> None:
    tid = _assessed(svc, "type_1")
    credential = approver.issue(cr_approval_request(svc.show_cr(tid)), ttl_seconds=60)
    approved = svc.approve_cr(tid, "owner", credential=credential)
    assert approved.status == CRStatus.APPROVED
    assert approved.decision_actor == "fake-owner"


# ---- actor recorded for the channel -----------------------------------------------------------------
def test_channel_actor_is_recorded_and_core_defaults_are_kept(tmp_path: Path) -> None:
    sessions, tickets = SessionStorage(tmp_path / "s"), TicketStorage(tmp_path / "t")
    mcp = GovernanceService(session_storage=sessions, ticket_storage=tickets, actor="MCPAdapter")
    cli = GovernanceService(session_storage=sessions, ticket_storage=tickets)
    a = mcp.create_cr("A", "d")
    b = cli.create_cr("B", "d")
    assert a.history[-1]["actor"] == "MCPAdapter"
    assert b.history[-1]["actor"] == "User"  # TicketManager.create_cr default, as before
    c = cli.assess_cr(b.ticket_id, "x", actor="unknown")
    assert c.history[-1]["actor"] == "unknown"


# ---- PlanTask tracker -------------------------------------------------------------------------------
@pytest.fixture
def planned(svc: GovernanceService) -> GovernanceService:
    session = svc.session_storage.get("s1")
    assert session is not None
    session.artifacts.planning_spec = {
        "feature_name": "F",
        "architecture_overview": "A",
        "tasks_breakdown": [
            {"task_id": "TASK-01", "title": "Core", "layer": "core", "dependencies": [], "acceptance_criteria": ["ok"]},
            {"task_id": "TASK-02", "title": "API", "layer": "api", "dependencies": ["TASK-01"], "acceptance_criteria": []},
        ],
    }
    svc.session_storage.save(session)
    return svc


TASK_CASES = [
    ("init", lambda s: s.init_tasks("s1"), lambda r: [t.task_id for t in r] == ["TASK-01", "TASK-02"],
     lambda s: s.init_tasks("missing-session"), ValueError),
    ("add", lambda s: s.add_task("s1", task_id="TASK-09", title="Docs", dependencies=["TASK-01"]),
     lambda r: r.task_id == "TASK-09", lambda s: s.add_task("s1", task_id="TASK-10", title="X", dependencies=["NOPE"]),
     ValueError),
    ("list", lambda s: s.list_tasks("s1", status=" pending "),
     lambda r: r.summary["total"] == 2 and len(r.tasks) == 2, lambda s: s.list_tasks("s1", status="later"),
     InvalidInputError),
    ("start", lambda s: s.start_task("s1", "TASK-01", owner="dev"), lambda r: r.status == TaskStatus.IN_PROGRESS,
     lambda s: s.start_task("s1", "TASK-02"), ValueError),
    ("done", lambda s: (s.start_task("s1", "TASK-01"), s.complete_task("s1", "TASK-01", evidence="pytest ok"))[-1],
     lambda r: r.status == TaskStatus.DONE, lambda s: s.complete_task("s1", "TASK-01", evidence=" "), ValueError),
    ("block", lambda s: s.block_task("s1", "TASK-02", reason="waits for CR"), lambda r: r.status == TaskStatus.BLOCKED,
     lambda s: s.block_task("s1", "TASK-404", reason="x"), ValueError),
]


@pytest.mark.parametrize(("action", "ok", "check", "error", "raises"), TASK_CASES, ids=[c[0] for c in TASK_CASES])
def test_task_action_succeeds_and_fails(action, ok, check, error, raises, planned: GovernanceService) -> None:
    if action != "init":
        planned.init_tasks("s1")
    assert check(ok(planned))
    with pytest.raises(raises):
        error(planned)


def test_every_task_action_has_a_service_level_test() -> None:
    assert [c[0] for c in TASK_CASES] == list(GovernanceService.TASK_ACTIONS)


# ---- session checkpoints (moved from DeliveryManager.resolve_hitl) -----------------------------------
def _pending_session(svc: GovernanceService, sid: str, gate_type: str, door: str = "type_1_one_way") -> None:
    svc.session_storage.save(
        SessionState(
            session_id=sid,
            title="t",
            status=PipelineStatus.HITL_PENDING,
            artifacts={
                "requirement": "Xây API hoàn tiền",
                "planning_spec": {"tasks_breakdown": []},
                "bezos_door_classification": {"door_type": door, "reasons": ["Public API"]},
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


def test_type1_session_approval_without_credential_is_denied_and_changes_nothing(svc: GovernanceService) -> None:
    _pending_session(svc, "h1", "type1_door")
    before = svc.session_storage.get("h1").model_dump(mode="json")
    with pytest.raises(HumanApprovalRequiredError) as info:
        asyncio.run(svc.resolve_session_checkpoint("h1", HITLAction.APPROVE, reason="agent"))
    assert info.value.details["denial_reason"] == "CREDENTIAL_MISSING"
    after = svc.session_storage.get("h1").model_dump(mode="json")
    for key in ("audit_log", "updated_at", "revision"):
        before.pop(key)
        after.pop(key)
    assert before == after
    assert [e.event_type for e in svc.event_bus.history] == [EventType.APPROVAL_DENIED]


def test_type1_session_approval_with_credential_resolves_without_resuming(
    svc: GovernanceService, approver: HmacFakeApprover
) -> None:
    _pending_session(svc, "h2", "type1_door")
    credential = approver.issue(session_approval_request(svc.session_storage.get("h2")), ttl_seconds=60)
    resolved = asyncio.run(svc.resolve_session_checkpoint("h2", "APPROVE", reason="owner", credential=credential))
    assert resolved.action == HITLAction.APPROVE and resolved.resumable
    assert resolved.session.status == PipelineStatus.RUNNING
    assert resolved.session.artifacts.type1_door_approved is True
    assert resolved.session.human_feedback_history[-1].identity == "fake-owner"
    assert any(isinstance(e, HITLResolvedEvent) for e in svc.event_bus.history)


def test_session_reject_cancels_and_is_not_resumable(svc: GovernanceService) -> None:
    _pending_session(svc, "h3", "type1_door")
    resolved = asyncio.run(svc.resolve_session_checkpoint("h3", HITLAction.REJECT, reason="no"))
    assert not resolved.resumable
    assert svc.session_storage.get("h3").status == PipelineStatus.CANCELLED


def test_session_feedback_appends_to_requirement(svc: GovernanceService) -> None:
    _pending_session(svc, "h4", "intake_gate")
    resolved = asyncio.run(
        svc.resolve_session_checkpoint("h4", HITLAction.FEEDBACK, feedback="thêm OTP", claimed_name="lukas")
    )
    assert resolved.resumable
    assert "[BỔ SUNG TỪ LUKAS]: thêm OTP" in resolved.session.artifacts.requirement


def test_resolving_a_session_that_is_not_pending_fails(svc: GovernanceService) -> None:
    with pytest.raises(ValueError, match="HITL_PENDING"):
        asyncio.run(svc.resolve_session_checkpoint("s1", HITLAction.APPROVE))


def test_delivery_manager_resolve_hitl_delegates_to_the_service(
    svc: GovernanceService, monkeypatch: pytest.MonkeyPatch
) -> None:
    from luna.agents.delivery_manager import DeliveryManager
    from tests.llm_fakes import NoCallLLM

    calls: list[str] = []
    original = GovernanceService.resolve_session_checkpoint

    async def spy(self, session_id, *args, **kwargs):
        calls.append(session_id)
        return await original(self, session_id, *args, **kwargs)

    monkeypatch.setattr(GovernanceService, "resolve_session_checkpoint", spy)
    _pending_session(svc, "h5", "type1_door")
    dm = DeliveryManager(llm=NoCallLLM(), storage=svc.session_storage)
    done = asyncio.run(dm.resolve_hitl("h5", HITLAction.REJECT, reason="no", resume=True))
    assert calls == ["h5"]
    assert done.status == PipelineStatus.CANCELLED  # reject never resumes, as before


# ---- the shared enum parser (Requirement 20.4) ---------------------------------------------------------
@pytest.mark.parametrize("raw", ["type_2", "TYPE_2", "  Type_2 ", "TYPE_2\t"])
def test_parse_enum_ignores_case_and_surrounding_whitespace(raw: str) -> None:
    assert parse_enum(DoorType, raw, "door_type") is DoorType.TYPE_2


def test_parse_enum_accepts_member_names_and_members() -> None:
    assert parse_enum(BugSeverity, "critical", "severity") is BugSeverity.CRITICAL
    assert parse_enum(BugSeverity, BugSeverity.LOW, "severity") is BugSeverity.LOW


def test_parse_enum_error_names_field_and_allowed_values() -> None:
    with pytest.raises(InvalidInputError) as info:
        parse_enum(DoorType, "type_3", "door_type")
    assert info.value.code == "VALIDATION_ERROR"
    assert info.value.details == {"field": "door_type", "value": "type_3", "allowed": ["type_1", "type_2"]}
    assert isinstance(info.value, ValueError)  # old `except ValueError` callers still catch it


def test_parse_optional_enum_treats_none_and_blank_as_not_given() -> None:
    assert parse_optional_enum(DoorType, None, "door_type") is None
    assert parse_optional_enum(DoorType, "  ", "door_type") is None


# ---- Requirement 20.5 (task 25.5): a Type-1 approval through the service asks the guard before any change --
class _SpyGuard(ApprovalGuard):
    """Fixed outcome; records the on-disk status at the moment it is asked."""

    def __init__(self, accept: bool, probe: Callable[[], str]) -> None:
        super().__init__(None)
        self.accept = accept
        self.probe = probe
        self.seen: list[str] = []

    def authorize(self, request, credential, *, entry_point, **kwargs):  # type: ignore[override]
        from luna.core.security.approval_audit import build_audit_record
        from luna.core.security.approval_guard import ApprovalDecision

        self.seen.append(self.probe())
        if self.accept:
            audit = build_audit_record(
                outcome="approved", entry_point=entry_point, verified_label="spy",
                key_fingerprint="SHA256:" + "1" * 64, credential_ref="0" * 16,
            )
            return ApprovalDecision(accepted=True, denial_reason=None, audit=audit)
        audit = build_audit_record(outcome="denied", entry_point=entry_point, denial_reason="CREDENTIAL_MISSING")
        return ApprovalDecision(accepted=False, denial_reason="CREDENTIAL_MISSING", audit=audit)


@pytest.mark.parametrize("accept", [False, True], ids=["denied", "accepted"])
@pytest.mark.parametrize("target", ["cr", "type1_door", "planning_gate", "dependency_audit"])
def test_type1_approval_through_service_calls_guard_before_state_change(
    target: str, accept: bool, svc: GovernanceService
) -> None:
    if target == "cr":
        tid = _assessed(svc, "type_1")
        spy = _SpyGuard(accept, lambda: svc.ticket_storage.get_cr(tid).status.value)
        svc.ticket_manager.approval_guard = spy

        def act() -> Any:
            return svc.approve_cr(tid, "x")

        def final() -> str:
            return svc.ticket_storage.get_cr(tid).status.value
    else:
        _pending_session(svc, "g1", target)
        spy = _SpyGuard(accept, lambda: svc.session_storage.get("g1").status.value)
        svc.approval_guard = spy

        def act() -> Any:
            return asyncio.run(svc.resolve_session_checkpoint("g1", HITLAction.APPROVE, reason="x"))

        def final() -> str:
            return svc.session_storage.get("g1").status.value

    if accept:
        act()
    else:
        with pytest.raises(HumanApprovalRequiredError):
            act()

    assert len(spy.seen) == 1, "the guard must be asked exactly once"
    assert spy.seen[0].upper() == "HITL_PENDING", "state changed before the guard was asked"
    assert (final().upper() == "HITL_PENDING") is (not accept)
