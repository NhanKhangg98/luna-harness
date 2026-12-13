"""Wave 3 tests: N1 (Owner 3A — honest trust_level) and BL-04b (Owner 4A — no actor='Lead'/'Owner' defaults)."""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import luna
from luna.adapters.mcp.server import TYPE1_REQUIRED_ROLE
from luna.application.governance import GovernanceService
from luna.cli import app
from luna.core.events import HITL_REQUIRED_ROLE, UNKNOWN_ACTOR, BaseEvent, EventBus, EventType
from luna.core.kb import KBWorker, KnowledgeTier, SQLiteKBStore
from luna.core.persistence import SessionStorage
from luna.core.rework import HITLAction
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import session_approval_request
from luna.core.state import PhaseName, PipelineStatus, SessionState, SessionTrustLevel
from luna.core.tasks import TaskTracker
from luna.core.tickets import BugSeverity, ChangeRequest, DoorType, TicketManager, TicketStorage
from luna.flywheel import GoldenDataHarvester

RUNNER = CliRunner()

# ---- N1 (Owner 3A): CLI_APPROVED_UNVERIFIED vs signature-verified HUMAN_VERIFIED ----------------


@pytest.mark.parametrize("gate_type", ["intake_gate", "intake_self_evaluated"])
@pytest.mark.parametrize("initial_trust", [SessionTrustLevel.SELF_EVALUATED, SessionTrustLevel.UNVERIFIED])
def test_n1_unverified_intake_approval_sets_cli_approved_unverified_not_human_verified(
    tmp_path: Path, gate_type: str, initial_trust: SessionTrustLevel
) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    session = SessionState(
        session_id=f"n1-{gate_type}-{initial_trust.value}",
        title="Intake session",
        status=PipelineStatus.HITL_PENDING,
        trust_level=initial_trust,
        artifacts={"requirement": "Build payment API"},
        gate_results={
            "Readiness_Gate_6Dim": {
                "score": 4.2,
                "verdict": "PASS",
                "threshold": 3.5,
                "trust_level": initial_trust.value,
                "verified": False if initial_trust == SessionTrustLevel.SELF_EVALUATED else None,
            }
        },
        pending_checkpoint={
            "checkpoint_id": f"hitl-{gate_type}-n1",
            "phase": "b0_intake",
            "gate_type": gate_type,
            "title": "Confirm intake",
            "description": "d",
        },
    )
    storage.save(session)
    service = GovernanceService(session_storage=storage, event_bus=EventBus())

    asyncio.run(
        service.resolve_session_checkpoint(
            session.session_id, HITLAction.APPROVE, reason="cli confirm", claimed_name="Lukas", entry_point="cli"
        )
    )
    # Reload from disk to prove persistence roundtrip (not just in-memory mutation).
    stored = storage.get(session.session_id)
    assert stored is not None
    assert stored.trust_level == SessionTrustLevel.CLI_APPROVED_UNVERIFIED
    assert stored.gate_results["Readiness_Gate_6Dim"].trust_level == "cli_approved_unverified"
    assert stored.gate_results["Readiness_Gate_6Dim"].verified is False
    assert stored.audit_log[-1].details["channel"] == "cli_unverified"
    assert stored.audit_log[-1].details["identity"] == UNKNOWN_ACTOR


def test_n1_cli_approved_unverified_unlocks_tasks_and_cr_but_cannot_poison_kb(tmp_path: Path) -> None:
    sessions_dir = tmp_path / ".luna" / "sessions"
    storage = SessionStorage(sessions_dir)
    session = SessionState(
        session_id="n1-workflow",
        title="Confirmed via CLI only",
        status=PipelineStatus.RUNNING,
        trust_level=SessionTrustLevel.CLI_APPROVED_UNVERIFIED,
        artifacts={
            "requirement": "Add export endpoint",
            "planning_spec": {
                "tasks_breakdown": [
                    {
                        "task_id": "T-1",
                        "title": "Core export",
                        "layer": "core",
                        "dependencies": [],
                        "acceptance_criteria": ["ok"],
                    }
                ]
            },
        },
    )
    storage.save(session)

    # 1. TaskTracker.init_from_plan accepts CLI_APPROVED_UNVERIFIED (only blocks SELF_EVALUATED).
    tracker = TaskTracker(session_storage=storage)
    tasks = tracker.init_from_plan("n1-workflow")
    assert [t.task_id for t in tasks] == ["T-1"]

    # 2. TicketManager cross-locks accept CLI_APPROVED_UNVERIFIED for both approve_cr and apply_cr.
    t_storage = TicketStorage(tmp_path / ".luna" / "tickets")
    cr = ChangeRequest(
        ticket_id="CR-001", title="Minor tweak", description="d", session_id="n1-workflow", door_type=DoorType.TYPE_2
    )
    cr.status = cr.status.IMPACT_ASSESSED
    t_storage.save(cr)
    tm = TicketManager(storage=t_storage, session_storage=storage, event_bus=EventBus())
    approved_cr = tm.approve_cr("CR-001", reason="ok")
    assert approved_cr.status.value == "APPROVED"
    applied_cr = tm.apply_cr("CR-001")
    assert applied_cr.status.value == "APPLIED"

    # 3. KBWorker MUST reject cli_approved_unverified (sync + PHASE_COMPLETED), while positive control writes.
    bus = EventBus()
    with SQLiteKBStore(tmp_path / "kb.sqlite") as store:
        worker = KBWorker(tmp_path, store, event_bus=bus)
        worker.attach(bus)
        report = worker.sync(bootstrap=False)
        assert report.skipped_unverified >= 1
        bus.publish_sync(
            BaseEvent(
                session_id="n1-workflow",
                event_type=EventType.PHASE_COMPLETED,
                payload={"phase": "b0_intake", "trust_level": "cli_approved_unverified", "summary": "should skip"},
            )
        )
        # Positive control: human_verified PHASE_COMPLETED MUST write to KB (proves listener is active).
        bus.publish_sync(
            BaseEvent(
                session_id="n1-verified-ctrl",
                event_type=EventType.PHASE_COMPLETED,
                payload={"phase": "b0_planning", "trust_level": "human_verified", "summary": "verified fact"},
            )
        )
        all_t2 = store.list_units(tier=KnowledgeTier.TIER_2_SYSTEM_REALITY)
        assert not [u for u in all_t2 if "n1-workflow" in u.source_uri or "n1-workflow" in u.title]
        assert any(u.source_uri == "event:phase:n1-verified-ctrl:b0_planning" for u in all_t2)


@pytest.mark.parametrize("gate_type", ["type1_door", "dependency_audit", "planning_gate"])
def test_n1_signed_type1_gates_promote_to_human_verified_and_preserve_blind_reviewed(
    tmp_path: Path, signing_kit, gate_type: str
) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    guard = ApprovalGuard(signing_kit.approver)
    service = GovernanceService(session_storage=storage, approval_guard=guard, event_bus=EventBus())

    # 1. CLI_APPROVED_UNVERIFIED promoted to HUMAN_VERIFIED upon signed Type-1 approval.
    sid = f"n1-promote-{gate_type}"
    s_t1 = SessionState(
        session_id=sid,
        title="Type-1 plan",
        status=PipelineStatus.HITL_PENDING,
        trust_level=SessionTrustLevel.CLI_APPROVED_UNVERIFIED,
        artifacts={
            "requirement": "Add auth",
            "bezos_door_classification": {"door_type": "type_1_one_way", "reasons": ["auth"]},
        },
        pending_checkpoint={
            "checkpoint_id": f"hitl-{gate_type}-{sid}",
            "phase": "b0_planning",
            "gate_type": gate_type,
            "title": "Type-1 approval",
            "description": "d",
        },
    )
    storage.save(s_t1)
    cred = signing_kit.approver.issue(session_approval_request(s_t1), ttl_seconds=300)
    asyncio.run(
        service.resolve_session_checkpoint(
            sid, HITLAction.APPROVE, reason="owner signed", credential=cred, entry_point="cli"
        )
    )
    reloaded = storage.get(sid)
    assert reloaded is not None and reloaded.trust_level == SessionTrustLevel.HUMAN_VERIFIED

    # 2. BLIND_REVIEWED is preserved (never downgraded to HUMAN_VERIFIED) on signed Type-1 approval.
    sid_br = f"n1-blind-keep-{gate_type}"
    s_br = SessionState(
        session_id=sid_br,
        title="Blind reviewed plan",
        status=PipelineStatus.HITL_PENDING,
        trust_level=SessionTrustLevel.BLIND_REVIEWED,
        artifacts={
            "requirement": "Add auth",
            "bezos_door_classification": {"door_type": "type_1_one_way", "reasons": ["auth"]},
        },
        pending_checkpoint={
            "checkpoint_id": f"hitl-{gate_type}-{sid_br}",
            "phase": "b0_planning",
            "gate_type": gate_type,
            "title": "Type-1 approval",
            "description": "d",
        },
    )
    storage.save(s_br)
    cred_br = signing_kit.approver.issue(session_approval_request(s_br), ttl_seconds=300)
    asyncio.run(
        service.resolve_session_checkpoint(
            sid_br, HITLAction.APPROVE, reason="owner signed", credential=cred_br, entry_point="cli"
        )
    )
    reloaded_br = storage.get(sid_br)
    assert reloaded_br is not None and reloaded_br.trust_level == SessionTrustLevel.BLIND_REVIEWED


@pytest.mark.parametrize("gate_type", ["planning_gate", "dependency_audit"])
def test_n1_type2_unverified_planning_and_dependency_gates_never_promote_to_human_verified(
    tmp_path: Path, gate_type: str
) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    service = GovernanceService(session_storage=storage, event_bus=EventBus())
    sid = f"n1-t2-{gate_type}"
    s_t2 = SessionState(
        session_id=sid,
        title="Type-2 plan",
        status=PipelineStatus.HITL_PENDING,
        trust_level=SessionTrustLevel.CLI_APPROVED_UNVERIFIED,
        artifacts={
            "requirement": "Refactor helper",
            "bezos_door_classification": {"door_type": "type_2_two_way", "reasons": ["internal"]},
        },
        pending_checkpoint={
            "checkpoint_id": f"hitl-{gate_type}-t2",
            "phase": "b0_planning",
            "gate_type": gate_type,
            "title": "Type-2 gate",
            "description": "d",
        },
    )
    storage.save(s_t2)
    asyncio.run(service.resolve_session_checkpoint(sid, HITLAction.APPROVE, reason="ok", entry_point="cli"))
    reloaded = storage.get(sid)
    assert reloaded is not None and reloaded.trust_level == SessionTrustLevel.CLI_APPROVED_UNVERIFIED


def test_n1_unverified_intake_never_downgrades_high_trust_or_flips_unverified_readiness_true(
    tmp_path: Path,
) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    service = GovernanceService(session_storage=storage, event_bus=EventBus())

    for high_trust in (SessionTrustLevel.BLIND_REVIEWED, SessionTrustLevel.HUMAN_VERIFIED):
        sid = f"n1-keep-{high_trust.value}"
        s_keep = SessionState(
            session_id=sid,
            title="Already verified session with unverified intake gate",
            status=PipelineStatus.HITL_PENDING,
            trust_level=high_trust,
            artifacts={"requirement": "r"},
            gate_results={
                "Readiness_Gate_6Dim": {
                    "score": 4.0,
                    "verdict": "PASS",
                    "threshold": 3.5,
                    "trust_level": "self_evaluated",
                    "verified": False,
                }
            },
            pending_checkpoint={
                "checkpoint_id": f"hitl-intake-{sid}",
                "phase": "b0_intake",
                "gate_type": "intake_gate",
                "title": "Intake",
                "description": "d",
            },
        )
        storage.save(s_keep)
        asyncio.run(service.resolve_session_checkpoint(sid, HITLAction.APPROVE, reason="ok", entry_point="cli"))
        reloaded = storage.get(sid)
        assert reloaded is not None
        assert reloaded.trust_level == high_trust
        # Unverified CLI intake MUST NEVER flip Readiness_Gate_6Dim.verified from False to True!
        assert reloaded.gate_results["Readiness_Gate_6Dim"].verified is False
        assert reloaded.gate_results["Readiness_Gate_6Dim"].trust_level == "cli_approved_unverified"


def test_n1_golden_harvester_blocks_unverified_self_evaluated_and_cli_approved_unverified(tmp_path: Path) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    harvester = GoldenDataHarvester(storage=storage, output_dir=tmp_path / "golden", min_quality_score=3.8)

    def _make_session(sid: str, trust: SessionTrustLevel) -> SessionState:
        return SessionState(
            session_id=sid,
            title="Checkout service",
            status=PipelineStatus.COMPLETED,
            trust_level=trust,
            artifacts={
                "requirement": "Build deterministic checkout workflow with idempotency keys and audit.",
                "intake_analysis": {
                    "topic": "Checkout",
                    "dimensions": [],
                    "weighted_score": 4.5,
                    "verdict": "PASS",
                    "follow_up_questions": [],
                    "next_steps": [],
                },
                "breaker_report": {"sast_critical_count": 0, "robustness_score": 4.8},
            },
        )

    for blocked in (
        SessionTrustLevel.UNVERIFIED,
        SessionTrustLevel.SELF_EVALUATED,
        SessionTrustLevel.CLI_APPROVED_UNVERIFIED,
    ):
        ok, reason = harvester.is_session_golden(_make_session(f"g-{blocked.value}", blocked))
        assert ok is False, f"{blocked} must be blocked from Golden Dataset"
        assert blocked.value in reason

    for allowed in (SessionTrustLevel.HUMAN_VERIFIED, SessionTrustLevel.BLIND_REVIEWED):
        ok, _ = harvester.is_session_golden(_make_session(f"g-{allowed.value}", allowed))
        assert ok is True, f"{allowed} should be allowed into Golden Dataset"


def test_n1_cli_approve_warns_when_approval_token_given_on_non_type1_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))
    storage = SessionStorage(sessions_dir)
    storage.save(
        SessionState(
            session_id="n1-tok-warn",
            title="Self evaluated",
            status=PipelineStatus.HITL_PENDING,
            trust_level=SessionTrustLevel.SELF_EVALUATED,
            artifacts={"requirement": "r"},
            pending_checkpoint={
                "checkpoint_id": "hitl-intake-n1-tok-warn",
                "phase": "b0_intake",
                "gate_type": "intake_self_evaluated",
                "title": "Intake",
                "description": "d",
            },
        )
    )
    res = RUNNER.invoke(app, ["approve", "n1-tok-warn", "--reason", "ok", "--approval-token", "unused-token"])
    assert res.exit_code == 0, res.stdout
    assert "--approval-token" in res.stdout
    reloaded = storage.get("n1-tok-warn")
    assert reloaded is not None and reloaded.trust_level == SessionTrustLevel.CLI_APPROVED_UNVERIFIED


def test_n1_luna_show_renders_cli_approved_unverified(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))
    SessionStorage(sessions_dir).save(
        SessionState(
            session_id="n1-show",
            title="CLI confirmed",
            status=PipelineStatus.RUNNING,
            trust_level=SessionTrustLevel.CLI_APPROVED_UNVERIFIED,
            completed_phases=[PhaseName.INTAKE.value],
        )
    )
    res_txt = RUNNER.invoke(app, ["show", "n1-show"])
    assert res_txt.exit_code == 0, res_txt.stdout
    assert "CLI_APPROVED_UNVERIFIED" in res_txt.stdout
    res_json = RUNNER.invoke(app, ["show", "n1-show", "--json"])
    assert res_json.exit_code == 0, res_json.stdout
    assert json.loads(res_json.stdout)["session"]["trust_level"] == "cli_approved_unverified"


# ---- BL-04b (Owner 4A): zero actor="Lead"/"Owner" defaults across luna/ + HITL_REQUIRED_ROLE ---


def _extract_default_literal(expr: ast.expr | None) -> str | None:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return expr.value
    if isinstance(expr, ast.Call):
        func_name = expr.func.attr if isinstance(expr.func, ast.Attribute) else getattr(expr.func, "id", "")
        if func_name in {"Option", "Argument", "Field"}:
            if expr.args and isinstance(expr.args[0], ast.Constant) and isinstance(expr.args[0].value, str):
                return expr.args[0].value
            for kw in expr.keywords:
                if kw.arg == "default" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    return kw.value.value
    return None


def test_bl04b_no_function_or_field_in_luna_has_lead_or_owner_default() -> None:
    """AST canary across ALL of `luna/`: no bare default, typer.Option, or Field may default to 'Lead' or 'Owner'."""
    pkg_root = Path(luna.__file__).parent
    forbidden = {"Lead", "Owner"}
    offenders: list[str] = []
    for path in sorted(pkg_root.rglob("*.py")):
        rel = path.relative_to(pkg_root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defaults = [*node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)]
                for default in defaults:
                    lit = _extract_default_literal(default)
                    if lit in forbidden:
                        offenders.append(f"{rel}:{node.lineno}:{node.name} default={lit!r}")
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "actor":
                lit = _extract_default_literal(node.value)
                if lit in forbidden:
                    offenders.append(f"{rel}:{node.lineno}:field actor default={lit!r}")
    assert offenders == []


def test_bl04b_cli_feedback_without_actor_does_not_impersonate_lead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))
    storage = SessionStorage(sessions_dir)
    storage.save(
        SessionState(
            session_id="fb-no-actor",
            title="Needs feedback",
            status=PipelineStatus.HITL_PENDING,
            is_synthetic=True,
            artifacts={"requirement": "Xây dựng API thanh toán QR."},
            pending_checkpoint={
                "checkpoint_id": "hitl-intake-fb-no-actor",
                "phase": "b0_intake",
                "gate_type": "intake_gate",
                "title": "Need clarification",
                "description": "d",
            },
        )
    )
    res = RUNNER.invoke(app, ["feedback", "fb-no-actor", "Thêm kiểm tra OTP 6 số", "--offline-demo"])
    # Pipeline resume may stop at HITL_PENDING (exit 2) or complete (exit 0), but must not crash (exit 1).
    assert res.exit_code in (0, 2), res.stdout
    reloaded = storage.get("fb-no-actor")
    assert reloaded is not None
    assert reloaded.human_feedback_history
    entry = reloaded.human_feedback_history[-1]
    assert entry.actor == UNKNOWN_ACTOR
    assert entry.claimed_name == ""
    assert "[BỔ SUNG TỪ NGƯỜI DÙNG]: Thêm kiểm tra OTP 6 số" in (reloaded.artifacts.requirement or "")
    assert "[BỔ SUNG TỪ LEAD]" not in (reloaded.artifacts.requirement or "")


def test_bl04b_six_task_and_ticket_methods_default_to_unknown_and_keep_explicit_actor(tmp_path: Path) -> None:
    s_storage = SessionStorage(tmp_path / "sessions")
    s_storage.save(
        SessionState(
            session_id="bl04b-s",
            title="t",
            status=PipelineStatus.RUNNING,
            trust_level=SessionTrustLevel.BLIND_REVIEWED,
            artifacts={
                "planning_spec": {
                    "tasks_breakdown": [
                        {
                            "task_id": "T-1",
                            "title": "First",
                            "layer": "core",
                            "dependencies": [],
                            "acceptance_criteria": ["ok"],
                        }
                    ]
                }
            },
        )
    )
    tracker = TaskTracker(session_storage=s_storage)
    tracker.init_from_plan("bl04b-s")
    tracker.add_task("bl04b-s", "T-2", "Second")
    sess = s_storage.get("bl04b-s")
    assert sess is not None
    assert sess.audit_log[-2].actor == UNKNOWN_ACTOR
    assert sess.audit_log[-1].actor == UNKNOWN_ACTOR
    tracker.add_task("bl04b-s", "T-3", "Third", actor="alice")
    sess2 = s_storage.get("bl04b-s")
    assert sess2 is not None and sess2.audit_log[-1].actor == "alice"

    t_storage = TicketStorage(tmp_path / "tickets")
    tm = TicketManager(storage=t_storage, event_bus=EventBus())
    cr = ChangeRequest(ticket_id="CR-001", title="t", description="d", door_type=DoorType.TYPE_2)
    t_storage.save(cr)
    cr_assessed = tm.assess_cr("CR-001", impact_summary="low")
    assert cr_assessed.history[-1]["actor"] == UNKNOWN_ACTOR
    tm.approve_cr("CR-001", reason="ok")
    cr_applied = tm.apply_cr("CR-001")
    assert cr_applied.history[-1]["actor"] == UNKNOWN_ACTOR

    bug = tm.create_bug(title="b", description="d", severity=BugSeverity.LOW)
    bug_triaged = tm.triage_bug(bug.ticket_id, root_cause="typo")
    assert bug_triaged.history[-1]["actor"] == UNKNOWN_ACTOR
    tm.start_bug(bug.ticket_id)
    tm.verify_bug(bug.ticket_id, evidence="pytest green")
    bug_closed = tm.close_bug(bug.ticket_id)
    assert bug_closed.history[-1]["actor"] == UNKNOWN_ACTOR


def test_bl04b_hitl_required_role_aligned_with_mcp() -> None:
    assert HITL_REQUIRED_ROLE == "Owner or Lead"
    assert TYPE1_REQUIRED_ROLE == HITL_REQUIRED_ROLE
