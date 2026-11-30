"""Delivery Manager Agent (Conductor / Orchestrator).

Orchestrates the entire software delivery pipeline across isolated specialized agents.
"""

from enum import Enum
from pathlib import Path
from typing import Any

from luna.adapters.llm.base import BaseLLMProvider
from luna.adapters.llm.tiering import AgentRole, ModelTierRegistry
from luna.core.events import BaseEvent, EventBus, EventType, HITLRequestedEvent
from luna.core.persistence import SessionStorage
from luna.core.security.registry_audit import DependencyRegistryAudit
from luna.core.security.test_integrity import TestIntegrityGuard
from luna.core.state import PhaseName, PipelineStatus, SessionState
from luna.core.watchdog import WatchdogTimer
from luna.phases.b0_planning.models import PlanningSpec

from .breaker_agent import BreakerAgent


class BezosDoorType(str, Enum):
    """Classification of decision reversibility (Jeff Bezos 2015 / AI Autonomy Ladder)."""
    TYPE_1_ONE_WAY = "type_1_one_way"   # Irreversible (DB schema, Public API, Auth) -> Bắt buộc HITL duyệt
    TYPE_2_TWO_WAY = "type_2_two_way"   # Reversible (Internal code, Refactoring) -> Auto-pass if tests green


from .base import BaseAgent
from .intake_agent import IntakeAgent
from .planning_agent import PlanningAgent
from .planning_reviewer_agent import PlanningReviewerAgent
from .reviewer_agent import ReviewerAgent


class DeliveryManager(BaseAgent):
    """Central Orchestrator managing lifecycle, specialized agents, and Quality Gates."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
        storage: SessionStorage | None = None,
        threshold: float = 3.5,
        intake_llm: BaseLLMProvider | None = None,
        reviewer_llm: BaseLLMProvider | None = None,
        planning_llm: BaseLLMProvider | None = None,
        planning_reviewer_llm: BaseLLMProvider | None = None,
        breaker_llm: BaseLLMProvider | None = None,
    ) -> None:
        super().__init__(
            name="DeliveryManager",
            role="Lead AI Delivery Manager & Pipeline Conductor",
            llm=llm,
            event_bus=event_bus,
            watchdog=watchdog,
        )
        self.storage = storage or SessionStorage()
        self.threshold = threshold

        # Resolve heterogeneous model tiers for each specialized subagent
        self.intake_llm = intake_llm or ModelTierRegistry.get_provider_for_role(AgentRole.INTAKE, default_llm=llm)
        self.reviewer_llm = reviewer_llm or ModelTierRegistry.get_provider_for_role(AgentRole.REVIEWER, default_llm=llm)
        self.planning_llm = planning_llm or ModelTierRegistry.get_provider_for_role(AgentRole.PLANNING, default_llm=llm)
        self.planning_reviewer_llm = planning_reviewer_llm or ModelTierRegistry.get_provider_for_role(AgentRole.PLANNING_REVIEWER, default_llm=llm)
        self.breaker_llm = breaker_llm or ModelTierRegistry.get_provider_for_role(AgentRole.BREAKER, default_llm=llm)

        # Register specialized agents (each with its isolated model tier, context, and watchdog)
        self.intake_agent = IntakeAgent(
            llm=self.intake_llm,
            event_bus=self.event_bus,
            watchdog=self.watchdog,
            threshold=self.threshold,
        )
        self.reviewer_agent = ReviewerAgent(
            llm=self.reviewer_llm,
            event_bus=self.event_bus,
            watchdog=self.watchdog,
            pass_threshold=self.threshold,
        )
        self.planning_agent = PlanningAgent(
            llm=self.planning_llm,
            event_bus=self.event_bus,
            watchdog=self.watchdog,
        )
        self.planning_reviewer_agent = PlanningReviewerAgent(
            llm=self.planning_reviewer_llm,
            event_bus=self.event_bus,
            watchdog=self.watchdog,
            pass_threshold=self.threshold,
        )
        self.breaker_agent = BreakerAgent(
            llm=self.breaker_llm,
            event_bus=self.event_bus,
            watchdog=self.watchdog,
            pass_threshold=self.threshold,
        )

    @staticmethod
    def classify_decision_door(planning_spec: PlanningSpec) -> tuple[BezosDoorType, list[str]]:
        """Classifies technical plan into One-Way Door (Type 1) vs Two-Way Door (Type 2).

        Addresses Pain Point:
        - A-06: Agent tự tiện quyết định kiến trúc/schema không thể đảo ngược mà không hỏi người.
        Reference: Jeff Bezos 2015 Letter / 2026 AI Autonomy Ladder.
        """
        reasons: list[str] = []
        if planning_spec.data_model_changes:
            entities = ", ".join(d.entity_name for d in planning_spec.data_model_changes)
            reasons.append(f"Thay đổi cấu trúc dữ liệu / schema ({len(planning_spec.data_model_changes)} thực thể: {entities})")

        if planning_spec.api_contracts:
            endpoints = ", ".join(f"{a.method.upper()} {a.endpoint}" for a in planning_spec.api_contracts)
            reasons.append(f"Thay đổi hợp đồng API ngoại vi ({len(planning_spec.api_contracts)} endpoints: {endpoints})")

        if reasons:
            return BezosDoorType.TYPE_1_ONE_WAY, reasons
        return BezosDoorType.TYPE_2_TWO_WAY, ["Kế hoạch hoàn toàn nội bộ, có thể rollback tức thì."]

    async def execute(self, payload: dict[str, Any], session_id: str) -> SessionState:
        """Runs the orchestrated delivery pipeline from intake to verification."""
        requirement_text = payload.get("requirement", "")
        session_title = payload.get("title", requirement_text[:50].strip())

        # 1. Initialize or load session state
        session = self.storage.get(session_id) or SessionState(
            session_id=session_id,
            title=session_title,
            status=PipelineStatus.RUNNING,
            current_phase=PhaseName.INTAKE,
        )
        session.log_action(
            "DeliveryManager",
            "PIPELINE_STARTED",
            {
                "title": session_title,
                "heterogeneous_models": {
                    "intake": getattr(self.intake_llm, "model", self.intake_llm.__class__.__name__),
                    "reviewer": getattr(self.reviewer_llm, "model", self.reviewer_llm.__class__.__name__),
                    "planning": getattr(self.planning_llm, "model", self.planning_llm.__class__.__name__),
                    "planning_reviewer": getattr(self.planning_reviewer_llm, "model", self.planning_reviewer_llm.__class__.__name__),
                },
            },
        )
        self.storage.save(session)

        # Notify Phase Started: B0 Intake
        await self.event_bus.publish(
            BaseEvent(
                session_id=session_id,
                event_type=EventType.PHASE_STARTED,
                payload={"phase": PhaseName.INTAKE.value},
            )
        )

        # 2. STEP 1: Execute Intake Agent in an isolated thread/task
        session.log_action("DeliveryManager", "DISPATCH_INTAKE_AGENT")
        intake_result = await self.intake_agent.run_isolated(requirement_text, session_id=session_id)
        session.artifacts["intake_analysis"] = intake_result.model_dump()
        session.gate_results["Intake_Readiness_Gate"] = {
            "score": intake_result.weighted_score,
            "verdict": intake_result.verdict.value,
            "threshold": self.threshold,
        }

        # 3. STEP 2: Execute Independent Reviewer Agent in a separate isolated thread/task
        # Reviewer audits the intake specification independently (no context contamination!)
        session.log_action("DeliveryManager", "DISPATCH_INDEPENDENT_REVIEWER")
        review_payload = {
            "title": f"Intake_{session.title}",
            "content": intake_result.to_markdown(),
        }
        review_verdict = await self.reviewer_agent.run_isolated(review_payload, session_id=session_id)
        session.artifacts["independent_review"] = review_verdict.model_dump()

        # 4. STEP 3: Intake Quality Gate Check
        if not (intake_result.verdict.value == "PASS" and review_verdict.approved):
            # Block and request Human-in-the-Loop review
            session.status = PipelineStatus.HITL_PENDING
            session.log_action(
                "DeliveryManager",
                "INTAKE_BLOCKED_HITL_TRIGGERED",
                {
                    "intake_verdict": intake_result.verdict.value,
                    "review_score": review_verdict.score,
                    "critical_findings": review_verdict.critical_findings,
                },
            )
            hitl_event = HITLRequestedEvent(
                session_id=session_id,
                checkpoint_id=f"hitl-intake-{session_id}",
                title="Yêu cầu làm rõ thông tin trước khi chuyển sang Planning",
                description=(
                    f"Intake đạt điểm {intake_result.weighted_score}/{self.threshold}. "
                    f"Auditor phát hiện {len(review_verdict.critical_findings)} điểm rủi ro: "
                    f"{'; '.join(review_verdict.critical_findings[:2])}"
                ),
                options=["Bổ sung thông tin", "Duyệt ngoại lệ (Override)", "Hủy bỏ"],
            )
            await self.event_bus.publish(hitl_event)
            self.storage.save(session)
            return session

        # Intake passed! Transition to PLANNING
        session.current_phase = PhaseName.PLANNING
        session.log_action("DeliveryManager", "INTAKE_GATE_PASSED", {"next_phase": PhaseName.PLANNING.value})
        await self.event_bus.publish(
            BaseEvent(
                session_id=session_id,
                event_type=EventType.PHASE_STARTED,
                payload={"phase": PhaseName.PLANNING.value},
            )
        )

        # 5. STEP 4: Execute Planning Agent in an isolated thread/task
        session.log_action("DeliveryManager", "DISPATCH_PLANNING_AGENT")
        planning_spec = await self.planning_agent.run_isolated(intake_result, session_id=session_id)
        session.artifacts["planning_spec"] = planning_spec.model_dump()

        # 6. STEP 5: Execute Independent Planning Reviewer Agent in an isolated thread/task
        session.log_action("DeliveryManager", "DISPATCH_PLANNING_REVIEWER")
        plan_verdict = await self.planning_reviewer_agent.run_isolated(planning_spec, session_id=session_id)
        session.artifacts["planning_review"] = plan_verdict.model_dump()
        session.gate_results["Planning_Architecture_Gate"] = {
            "score": plan_verdict.score,
            "approved": plan_verdict.approved,
            "threshold": self.threshold,
        }

        # 7. STEP 6: Bezos Door Classification & Risk Analysis
        door_type, door_reasons = self.classify_decision_door(planning_spec)
        session.artifacts["bezos_door_classification"] = {
            "door_type": door_type.value,
            "reasons": door_reasons,
        }

        # 8. STEP 7: Dependency Registry Allowlist Audit (Slopsquatting Prevention)
        registry_audit = DependencyRegistryAudit()
        detected_pkgs: set[str] = set()
        for task in planning_spec.tasks_breakdown:
            for crit in task.acceptance_criteria:
                detected_pkgs.update(registry_audit.extract_imports_from_code(crit))
        detected_pkgs.update(registry_audit.extract_imports_from_code(planning_spec.architecture_overview))

        if detected_pkgs:
            audit_result = registry_audit.audit_packages(detected_pkgs)
            session.artifacts["dependency_registry_audit"] = audit_result.model_dump()
            if not audit_result.passed:
                session.log_action(
                    "DeliveryManager",
                    "UNVETTED_PACKAGES_DETECTED",
                    {"unvetted": audit_result.unvetted_packages, "findings": [f.model_dump() for f in audit_result.findings]},
                )

        # 9. STEP 8: Cryptographic Test Suite Baseline Integrity Snapshot
        test_dir = Path("tests")
        if test_dir.exists():
            suite_hash = TestIntegrityGuard.compute_suite_hash(test_dir)
            file_map = TestIntegrityGuard.get_test_files_map(test_dir)
            session.artifacts["baseline_test_suite_hash"] = suite_hash
            session.artifacts["baseline_test_files_map"] = file_map
            session.log_action(
                "DeliveryManager",
                "TEST_INTEGRITY_SNAPSHOT_CAPTURED",
                {"suite_hash": suite_hash, "file_count": len(file_map)},
            )

        # 10. STEP 9: Planning Quality Gate Check
        if not plan_verdict.approved:
            # Plan rejected by Independent Reviewer
            session.status = PipelineStatus.HITL_PENDING
            session.log_action(
                "DeliveryManager",
                "PLANNING_BLOCKED_HITL_TRIGGERED",
                {
                    "plan_score": plan_verdict.score,
                    "architectural_risks": plan_verdict.architectural_risks,
                },
            )
            hitl_event = HITLRequestedEvent(
                session_id=session_id,
                checkpoint_id=f"hitl-planning-{session_id}",
                title="Yêu cầu hiệu chỉnh kiến trúc kỹ thuật trước khi chuyển sang Build",
                description=(
                    f"Plan đạt điểm {plan_verdict.score}/{self.threshold}. "
                    f"Architect Auditor cảnh báo: {'; '.join(plan_verdict.architectural_risks[:2])}"
                ),
                options=["Chỉnh sửa kiến trúc", "Duyệt ngoại lệ (Override)", "Hủy bỏ"],
            )
            await self.event_bus.publish(hitl_event)
        elif door_type == BezosDoorType.TYPE_1_ONE_WAY:
            # Plan approved by reviewer, but it's a Type-1 One-Way Door (DB Schema / Public API)
            # Enterprise Autonomy Ladder requires Human Lead Sign-off before Build
            session.status = PipelineStatus.HITL_PENDING
            session.log_action(
                "DeliveryManager",
                "TYPE_1_ONE_WAY_DOOR_HITL_TRIGGERED",
                {
                    "door_reasons": door_reasons,
                    "score": plan_verdict.score,
                },
            )
            hitl_event = HITLRequestedEvent(
                session_id=session_id,
                checkpoint_id=f"hitl-type1-approval-{session_id}",
                title="Phê duyệt quyết định Type-1 (Không thể đảo ngược - One-Way Door)",
                description=(
                    f"Kế hoạch kỹ thuật đạt {plan_verdict.score}/{self.threshold} điểm, nhưng chứa các thay đổi "
                    f"không thể hoàn tác: {'; '.join(door_reasons)}. Cần Lead Developer hoặc Solution Architect duyệt trước khi tiến hành code."
                ),
                options=["Phê duyệt tiến hành Build", "Yêu cầu chỉnh sửa kiến trúc", "Hủy bỏ"],
            )
            await self.event_bus.publish(hitl_event)
        else:
            # Type-2 Two-Way Door (Reversible internal refactoring) and plan approved: Autonomous Pass!
            session.current_phase = PhaseName.BUILD
            session.status = PipelineStatus.COMPLETED  # Planning phase completed successfully
            session.log_action(
                "DeliveryManager",
                "PLANNING_GATE_PASSED_AUTONOMOUS",
                {"door_type": door_type.value, "next_phase": PhaseName.BUILD.value},
            )
            await self.event_bus.publish(
                BaseEvent(
                    session_id=session_id,
                    event_type=EventType.PHASE_COMPLETED,
                    payload={"phase": PhaseName.PLANNING.value, "status": "passed", "door_type": door_type.value},
                )
            )

        # 11. Persist final state snapshot
        self.storage.save(session)
        return session
