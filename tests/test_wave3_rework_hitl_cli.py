"""Wave 3 Adversarial & Lifecycle Verification Suite (Bounded Rework, Debate, HITL Resume & CLI).

Covers:
- O1/O2/O3 (W3-01/W3-02): Bounded rework convergence on Round 2, Blind Review grounded with raw_requirement,
  Stagnation & Max-Rounds Circuit Breaker (A-02)
- H10 (W3-02/W3-03): HITL 4 actions (approve, feedback, edit, reject), exact-phase checkpoint resume
  (never re-running already-completed phases), Slopsquatting blocking at Planning, PipelineStatus.FAILED on crash
- H12 & CI Exit Codes (W3-03): Real `luna doctor`, exit code 2 on HITL_PENDING, exit code 1 on FAIL/misconfig
"""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.agents.delivery_manager import DeliveryManager
from luna.agents.planning_reviewer_agent import PlanningReviewVerdict
from luna.agents.reviewer_agent import ReviewVerdict
from luna.cli import app
from luna.core.errors import HumanApprovalRequiredError
from luna.core.events import EventBus, HITLResolvedEvent
from luna.core.persistence import SessionStorage
from luna.core.ports.approver import encode_token
from luna.core.ports.llm import BaseLLMProvider
from luna.core.rework import (
    CritiqueItem,
    CritiqueSeverity,
    HITLAction,
    ReworkCircuitBreaker,
    ReworkRoundRecord,
)
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import session_approval_request
from luna.core.state import PhaseName, PipelineStatus
from luna.core.watchdog import WatchdogTimer
from luna.phases.b0_intake.models import DimensionScore, IntakeAnalysisResult, IntakeVerdict
from luna.phases.b0_planning.models import APIContract, PlanningSpec, PlanTask
from tests.approval_fakes import HmacFakeApprover


class ReworkLifecycleLLM(BaseLLMProvider):
    """Deterministic multi-round mock simulating critique convergence, Type-1 door, slopsquatting & crashes."""

    def __init__(
        self,
        pass_on_round: int = 2,
        type1_door: bool = False,
        include_unvetted_pkg: bool = False,
        fail_with_error: bool = False,
    ) -> None:
        self.pass_on_round = pass_on_round
        self.type1_door = type1_door
        self.include_unvetted_pkg = include_unvetted_pkg
        self.fail_with_error = fail_with_error
        self.intake_calls = 0
        self.review_calls = 0
        self.planning_calls = 0
        self.last_intake_prompt = ""
        self.last_review_prompt = ""

    async def generate(self, prompt: str, system_prompt=None, temperature=0.2, max_tokens=4096) -> str:
        return "ok"

    async def generate_structured(self, prompt: str, schema, system_prompt=None, temperature=0.1):
        if self.fail_with_error:
            raise RuntimeError("Simulated crash with secret AIzaSyA12345678901234567890123456789012")

        if schema == IntakeAnalysisResult:
            self.intake_calls += 1
            self.last_intake_prompt = prompt
            passed = self.intake_calls >= self.pass_on_round or "BỔ SUNG TỪ LEAD" in prompt
            score = 4.3 if passed else 2.5
            return IntakeAnalysisResult(
                topic="VietQR Refund Service",
                dimensions=[
                    DimensionScore(dimension_key="scope_context", dimension_name="Scope", score=score, captured=["Refund"], gaps=[]),
                    DimensionScore(dimension_key="business_flow", dimension_name="Flow", score=score, captured=["Timeout"], gaps=[]),
                    DimensionScore(dimension_key="data_validation", dimension_name="Data", score=score, captured=["OrderID"], gaps=[]),
                    DimensionScore(dimension_key="integration_api", dimension_name="API", score=score, captured=["Webhook"], gaps=[]),
                    DimensionScore(dimension_key="security_nfr", dimension_name="Security", score=score, captured=["HMAC"], gaps=[]),
                    DimensionScore(dimension_key="ui_behavior", dimension_name="UI", score=score, captured=["Toast"], gaps=[]),
                ],
                weighted_score=1.0,
                verdict=IntakeVerdict.FAIL,
                follow_up_questions=[],
                next_steps=["Next"],
            )

        if schema == ReviewVerdict:
            self.review_calls += 1
            self.last_review_prompt = prompt
            passed = self.intake_calls >= self.pass_on_round or "BỔ SUNG TỪ LEAD" in prompt
            if passed:
                return ReviewVerdict(
                    reviewer="BlindQA",
                    target_artifact="Intake",
                    approved=True,
                    score=4.5,
                    critical_findings=[],
                    recommendations=["All blockers resolved"],
                )
            return ReviewVerdict(
                reviewer="BlindQA",
                target_artifact="Intake",
                approved=False,
                score=2.4,
                critical_findings=["Thiếu cơ chế idempotency khi hoàn tiền"],
                recommendations=["Thêm idempotency key bắt buộc"],
            )

        if schema == PlanningSpec:
            self.planning_calls += 1
            contracts = (
                [APIContract(method="POST", endpoint="/api/v1/refund", description="Refund", request_fields=["id"], response_fields=["ok"], error_codes=["400"])]
                if self.type1_door
                else []
            )
            # cũ → mới (2C): cũ plan mặc định không có task và tổng quan 17 ký tự, nên ra Type-2; mới plan mỏng
            # như vậy là Type-1. Plan mặc định nay có một task nội bộ và tổng quan đủ dài; cạnh biên "webhook"
            # đổi thành "request" vì chữ webhook là tín hiệu Type-1.
            tasks = (
                [PlanTask(task_id="T1", title="Install helper", layer="core", dependencies=[], acceptance_criteria=["import evil_slopsquat_pkg_2026"])]
                if self.include_unvetted_pkg
                else [PlanTask(task_id="T1", title="Add refund helper", layer="core", dependencies=[], acceptance_criteria=["unit tests pass"])]
            )
            return PlanningSpec(
                feature_name="VietQR Refund",
                architecture_overview="Hexagonal service with an isolated refund adapter",
                api_contracts=contracts,
                data_model_changes=[],
                tasks_breakdown=tasks,
                edge_cases=["Duplicate request"],
                definition_of_done=["Tests green"],
            )

        if schema == PlanningReviewVerdict:
            return PlanningReviewVerdict(
                approved=True,
                score=4.6,
                architectural_risks=[],
                missing_edge_cases=[],
                recommendations=["LGTM"],
            )

        raise ValueError(schema)


def test_w3_circuit_breaker_stagnation_detection():
    """A-02: Circuit Breaker stops immediately when score stagnates and blockers do not decrease."""
    r1 = ReworkRoundRecord(
        phase="b0_intake",
        round_number=1,
        reviewer_score=2.5,
        approved=False,
        critiques=[CritiqueItem(item_id="C1", severity=CritiqueSeverity.BLOCKER, finding="Missing auth")],
    )
    r2 = ReworkRoundRecord(
        phase="b0_intake",
        round_number=2,
        reviewer_score=2.4,
        approved=False,
        critiques=[CritiqueItem(item_id="C2", severity=CritiqueSeverity.BLOCKER, finding="Missing auth")],
    )
    should_stop, reason = ReworkCircuitBreaker.should_stop([r1, r2], max_rounds=5)
    assert should_stop is True
    assert "STAGNATION_DETECTED" in reason


@pytest.mark.asyncio
async def test_w3_bounded_rework_converges_on_round_2_with_blind_review(tmp_path: Path):
    """O1/O2/O3: Producer receives Reviewer critique via Reflexion and converges on Round 2."""
    storage = SessionStorage(storage_dir=tmp_path)
    llm = ReworkLifecycleLLM(pass_on_round=2)
    dm = DeliveryManager(
        llm=llm,
        watchdog=WatchdogTimer(default_timeout_seconds=0, allow_disable=True),
        storage=storage,
        max_rework_rounds=2,
    )

    session = await dm.run_isolated(
        {"requirement": "Xây dựng dịch vụ hoàn tiền VietQR an toàn cho chuỗi bán lẻ.", "title": "VietQR Refund"},
        session_id="w3-rework-01",
    )

    assert session.status == PipelineStatus.COMPLETED
    assert llm.intake_calls == 2
    assert llm.review_calls == 2
    assert "Thiếu cơ chế idempotency" in llm.last_intake_prompt
    assert "ORIGINAL REQUIREMENT (GROUND TRUTH" in llm.last_review_prompt
    assert "VietQR" in session.artifacts.requirement
    assert len(session.rework_history) == 3  # 2 intake rounds + 1 planning round


@pytest.mark.asyncio
async def test_w3_hitl_feedback_approve_and_reject_with_exact_checkpoint_resume(tmp_path: Path):
    """H10: HITL pauses with checkpoint, feedback re-runs ONLY paused phase, approve completes without re-running Intake/Planning."""
    storage = SessionStorage(storage_dir=tmp_path)
    bus = EventBus()
    resolved_events = []
    bus.subscribe(lambda ev: resolved_events.append(ev) if isinstance(ev, HITLResolvedEvent) else None)

    llm = ReworkLifecycleLLM(pass_on_round=99, type1_door=True)
    fake_approver = HmacFakeApprover()
    dm = DeliveryManager(
        llm=llm,
        event_bus=bus,
        watchdog=WatchdogTimer(default_timeout_seconds=0, allow_disable=True),
        storage=storage,
        max_rework_rounds=2,
        approval_guard=ApprovalGuard(fake_approver),
    )

    # 1. Exhaust 2 rework rounds -> Circuit Breaker pauses at HITL_PENDING (intake_gate)
    sess = await dm.run_isolated(
        {"requirement": "Xây dựng dịch vụ hoàn tiền VietQR.", "title": "VietQR"},
        session_id="w3-hitl-01",
    )
    assert sess.status == PipelineStatus.HITL_PENDING
    assert sess.pending_checkpoint.gate_type == "intake_gate"
    assert llm.intake_calls == 2

    # 2. Human sends FEEDBACK -> Intake passes, advances to Planning, pauses at Type-1 Bezos Door
    sess_fb = await dm.resolve_hitl(
        "w3-hitl-01",
        HITLAction.FEEDBACK,
        feedback="Dùng idempotency key theo transaction_id với TTL 24h.",
        # cũ -> mới (task 4.3): resolve_hitl thôi mặc định actor="Lead"; nhãn feedback
        # "[BỔ SUNG TỪ LEAD]" giờ chỉ có khi người gọi tự khai claimed_name="Lead".
        claimed_name="Lead",
        resume=True,
    )
    assert sess_fb.status == PipelineStatus.HITL_PENDING
    assert sess_fb.pending_checkpoint.gate_type == "type1_door"
    assert PhaseName.INTAKE.value in sess_fb.completed_phases
    intake_before = llm.intake_calls
    planning_before = llm.planning_calls

    # 3. cũ -> mới (task 4.3): cũ resolve_hitl(APPROVE) trên type1_door không cần gì thì COMPLETED;
    # mới cần credential từ adapter giả, không có thì HumanApprovalRequiredError và phiên vẫn HITL_PENDING.
    with pytest.raises(HumanApprovalRequiredError):
        await dm.resolve_hitl("w3-hitl-01", HITLAction.APPROVE, reason="Agent tự duyệt", resume=True)
    assert storage.get("w3-hitl-01").status == PipelineStatus.HITL_PENDING
    credential = fake_approver.issue(session_approval_request(storage.get("w3-hitl-01")), ttl_seconds=300)

    # Human APPROVES Type-1 Door with credential -> resumes directly to COMPLETED without re-running Intake or Planning!
    sess_done = await dm.resolve_hitl(
        "w3-hitl-01",
        HITLAction.APPROVE,
        reason="Tech Lead duyệt API POST /api/v1/refund",
        credential=credential,
        resume=True,
    )
    assert sess_done.status == PipelineStatus.COMPLETED
    assert llm.intake_calls == intake_before
    assert llm.planning_calls == planning_before
    assert len(resolved_events) == 2


@pytest.mark.asyncio
async def test_w3_slopsquatting_in_plan_blocks_for_hitl_and_reject_cancels(tmp_path: Path):
    """Unvetted packages in PlanningSpec must trigger HITL_PENDING; reject transitions to CANCELLED."""
    storage = SessionStorage(storage_dir=tmp_path)
    llm = ReworkLifecycleLLM(pass_on_round=1, include_unvetted_pkg=True)
    dm = DeliveryManager(
        llm=llm,
        watchdog=WatchdogTimer(default_timeout_seconds=0, allow_disable=True),
        storage=storage,
    )

    sess = await dm.run_isolated({"requirement": "Build payment utility"}, session_id="w3-slop-01")
    assert sess.status == PipelineStatus.HITL_PENDING
    assert sess.pending_checkpoint.gate_type == "dependency_audit"

    cancelled = await dm.resolve_hitl("w3-slop-01", HITLAction.REJECT, reason="Từ chối package lạ", resume=False)
    assert cancelled.status == PipelineStatus.CANCELLED


@pytest.mark.asyncio
async def test_w3_pipeline_exception_marks_failed_and_redacts_secret(tmp_path: Path):
    """Unhandled exceptions must mark session FAILED (never stuck RUNNING) and redact secrets."""
    storage = SessionStorage(storage_dir=tmp_path)
    llm = ReworkLifecycleLLM(fail_with_error=True)
    dm = DeliveryManager(
        llm=llm,
        watchdog=WatchdogTimer(default_timeout_seconds=0, allow_disable=True),
        storage=storage,
    )

    with pytest.raises(RuntimeError):
        await dm.run_isolated({"requirement": "Test crash"}, session_id="w3-crash-01")

    saved = storage.get("w3-crash-01")
    assert saved is not None
    assert saved.status == PipelineStatus.FAILED
    raw_json = (tmp_path / "w3-crash-01.json").read_text(encoding="utf-8")
    assert "AIzaSyA123456" not in raw_json


def test_w3_cli_exit_codes_and_real_doctor(tmp_path: Path, monkeypatch):
    """H12 & CI Exit Codes: doctor fails on invalid watchdog; break returns exit 1 on vulnerable code; run --offline-demo returns exit 2 on HITL."""
    runner = CliRunner()
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))

    # 1. doctor fails closed when LUNA_WATCHDOG_TIMEOUT <= 0
    monkeypatch.setenv("LUNA_WATCHDOG_TIMEOUT", "0")
    res_doc_bad = runner.invoke(app, ["doctor"])
    assert res_doc_bad.exit_code == 1

    # 2. break returns exit 1 on SAST CRITICAL file (os.system -> LUNA-SAST-COMMAND-INJECTION CRITICAL)
    vuln_file = tmp_path / "vuln.py"
    vuln_file.write_text('import os\ndef run(x):\n    os.system(x)\n', encoding="utf-8")
    res_break = runner.invoke(app, ["break", str(vuln_file)])
    assert res_break.exit_code == 1

    # 3. run --offline-demo stops at Type-1 HITL with exit code 2, then approve completes with exit code 0
    monkeypatch.setenv("LUNA_WATCHDOG_TIMEOUT", "300")
    res_run = runner.invoke(app, ["run", "Demo VietQR", "--offline-demo", "--session-id", "cli-demo-01"])
    assert res_run.exit_code == 2

    # cũ -> mới (task 4.4): cũ `approve cli-demo-01 --offline-demo` exit 0; mới không credential exit 1
    # và phiên vẫn HITL_PENDING; kèm --approval-token hợp lệ exit 0.
    fake_approver = HmacFakeApprover(unavailable=True)
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: fake_approver)
    monkeypatch.delenv("LUNA_APPROVAL_TOKEN", raising=False)
    res_denied = runner.invoke(app, ["approve", "cli-demo-01", "--reason", "Lead duyệt demo", "--offline-demo"])
    assert res_denied.exit_code == 1
    assert "HUMAN_APPROVAL_REQUIRED" in res_denied.stdout
    demo_storage = SessionStorage(storage_dir=tmp_path / "sessions")
    assert demo_storage.get("cli-demo-01").status == PipelineStatus.HITL_PENDING

    fake_approver.unavailable = False
    token = encode_token(
        fake_approver.issue(session_approval_request(demo_storage.get("cli-demo-01")), ttl_seconds=3600)
    )
    res_approve = runner.invoke(
        app,
        ["approve", "cli-demo-01", "--reason", "Lead duyệt demo", "--offline-demo", "--approval-token", token],
    )
    assert res_approve.exit_code == 0, res_approve.stdout
