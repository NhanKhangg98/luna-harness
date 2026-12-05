"""Delivery Manager Agent (Conductor / Orchestrator).

Orchestrates the software delivery governance pipeline across isolated specialized agents
with Bounded Rework Loops (Anthropic Evaluator-Optimizer / Google ADK LoopAgent / Reflexion),
Blind Adversarial Review grounded against original requirements, and LangGraph-style
Checkpoint Persistence + HITL Pause/Resume.
"""

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from luna.core.errors import (
    HumanApprovalRequiredError,
    InternalStateError,
    LLMProviderRequiredError,
    require_dependency,
)
from luna.core.events import (
    BaseEvent,
    EventBus,
    EventType,
    HITLRequestedEvent,
    HITLResolvedEvent,
)
from luna.core.kb import BaseKBStore, KBSearchRequest, build_context_pack
from luna.core.model_diversity import classify_model_diversity
from luna.core.persistence import SessionStorage
from luna.core.ports.approver import ApprovalCredential
from luna.core.ports.llm import BaseLLMProvider
from luna.core.rework import (
    CritiqueItem,
    CritiqueSeverity,
    HITLAction,
    HITLCheckpoint,
    ReworkCircuitBreaker,
    ReworkRoundRecord,
)
from luna.core.security.approval_audit import (
    ApprovalAuditRecord,
    CredentialSource,
    EntryPoint,
    build_audit_record,
    write_session_audit,
)
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import session_approval_request
from luna.core.security.content_hash import is_type1_session_checkpoint
from luna.core.security.dlp import ZeroTrustDLP
from luna.core.security.registry_audit import DependencyRegistryAudit
from luna.core.state import PhaseName, PipelineStatus, SessionState, SessionTrustLevel
from luna.core.watchdog import WatchdogTimer
from luna.phases.b0_intake.models import IntakeAnalysisResult
from luna.phases.b0_planning.models import PlanningSpec

from .base import BaseAgent
from .intake_agent import IntakeAgent
from .planning_agent import PlanningAgent
from .planning_reviewer_agent import PlanningReviewerAgent
from .reviewer_agent import ReviewerAgent


class BezosDoorType(str, Enum):
    """Classification of decision reversibility (Jeff Bezos 2015 / AI Autonomy Ladder)."""
    TYPE_1_ONE_WAY = "type_1_one_way"   # Irreversible (DB schema, Public API, Auth) -> Bắt buộc HITL duyệt
    TYPE_2_TWO_WAY = "type_2_two_way"   # Reversible (Internal code, Refactoring) -> Auto-pass if tests green


class DeliveryManager(BaseAgent):
    """Central Orchestrator managing lifecycle, bounded rework loops, and Quality Gates."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
        storage: SessionStorage | None = None,
        threshold: float = 3.5,
        max_rework_rounds: int = 2,
        intake_llm: BaseLLMProvider | None = None,
        reviewer_llm: BaseLLMProvider | None = None,
        planning_llm: BaseLLMProvider | None = None,
        planning_reviewer_llm: BaseLLMProvider | None = None,
        breaker_llm: BaseLLMProvider | None = None,
        kb_store: BaseKBStore | None = None,
        approval_guard: ApprovalGuard | None = None,
    ) -> None:
        # The conductor itself never calls a model; its four sub-agents do. Role tiering
        # (`ModelTierRegistry.pipeline_providers`) runs at the entry point, not here, so this
        # agent imports no adapter (Requirement 18.3, D24). A role without its own provider
        # uses `llm`; a role with neither raises LLM_PROVIDER_REQUIRED.
        super().__init__(
            name="DeliveryManager",
            role="Lead AI Delivery Manager & Pipeline Conductor",
            llm=llm,
            event_bus=event_bus,
            watchdog=watchdog,
            require_llm=False,
        )
        roles: dict[str, BaseLLMProvider] = {}
        missing: list[str] = []
        for role_name, role_llm in (
            ("intake_llm", intake_llm),
            ("reviewer_llm", reviewer_llm),
            ("planning_llm", planning_llm),
            ("planning_reviewer_llm", planning_reviewer_llm),
        ):
            chosen = role_llm or llm
            if chosen is None:
                missing.append(role_name)
            else:
                roles[role_name] = chosen
        if missing:
            raise LLMProviderRequiredError(
                "DeliveryManager needs llm=... or a provider for each role: " + ", ".join(missing),
                details={"component": "DeliveryManager", "missing_roles": missing},
            )
        self._storage = storage
        self.threshold = threshold
        self.max_rework_rounds = max(1, max_rework_rounds)
        self.dlp = ZeroTrustDLP()
        self.kb_store = kb_store
        # Without a guard every Type-1 checkpoint approval is denied (fail-closed).
        self.approval_guard = approval_guard

        self.intake_llm = roles["intake_llm"]
        self.reviewer_llm = roles["reviewer_llm"]
        self.planning_llm = roles["planning_llm"]
        self.planning_reviewer_llm = roles["planning_reviewer_llm"]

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

    @staticmethod
    def classify_decision_door(planning_spec: PlanningSpec) -> tuple[BezosDoorType, list[str]]:
        """Classifies technical plan into One-Way Door (Type 1) vs Two-Way Door (Type 2)."""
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

    @staticmethod
    def _render_blind_intake_markdown(result: IntakeAnalysisResult) -> str:
        """Renders Intake findings WITHOUT Producer self-scores/verdict for Blind Review (reduces Q-05 bias)."""
        lines = [f"# Intake Specification (Blind Review Copy) — {result.topic}", ""]
        for dim in result.dimensions:
            lines.append(f"## {dim.dimension_name} ({dim.dimension_key})")
            lines.append("Captured:")
            for cap in dim.captured or ["(none)"]:
                lines.append(f"- {cap}")
            lines.append("Gaps:")
            for gap in dim.gaps or ["(none)"]:
                lines.append(f"- {gap}")
            lines.append("")
        if result.follow_up_questions:
            lines.append("## Follow-up Questions")
            for q in result.follow_up_questions:
                lines.append(f"- [{q.topic}] {q.question} ({q.reason})")
        return "\n".join(lines)

    @property
    def storage(self) -> SessionStorage:
        return require_dependency(self._storage, component="DeliveryManager", name="storage")

    @storage.setter
    def storage(self, value: SessionStorage | None) -> None:
        self._storage = value

    def _is_any_provider_synthetic(self) -> bool:
        return any(
            bool(getattr(p, "is_synthetic", False))
            for p in (self.intake_llm, self.reviewer_llm, self.planning_llm, self.planning_reviewer_llm)
        )

    async def _pause_for_hitl(
        self,
        session: SessionState,
        session_id: str,
        checkpoint: HITLCheckpoint,
        action_name: str,
        details: dict[str, Any],
    ) -> SessionState:
        """Persists a durable HITLCheckpoint and publishes HITLRequestedEvent."""
        session.status = PipelineStatus.HITL_PENDING
        session.pending_checkpoint = checkpoint.model_dump()
        session.log_action("DeliveryManager", action_name, details)

        hitl_event = HITLRequestedEvent(
            session_id=session_id,
            checkpoint_id=checkpoint.checkpoint_id,
            title=checkpoint.title,
            description=checkpoint.description,
            options=checkpoint.options,
        )
        await self.event_bus.publish(hitl_event)
        self.storage.save(session)
        return session

    def _build_preflight_kb_context(self, requirement_text: str, session: SessionState) -> str:
        """Pre-flight KB Injection (CR-003): retrieves 4-Tier context pack without mutating raw_requirement."""
        if self.kb_store is None or not requirement_text.strip():
            return ""
        try:
            pack = build_context_pack(
                self.kb_store,
                KBSearchRequest(query=requirement_text[:500], top_k=6, max_tokens=1200),
                dlp=self.dlp,
            )
        except Exception as exc:  # noqa: BLE001 — Intake continues without a pack, but not silently (5.6)
            reason = self.dlp.sanitize(f"{type(exc).__name__}: {exc}").clean_text
            self.event_bus.publish_sync(
                BaseEvent(
                    session_id=session.session_id,
                    event_type=EventType.KB_QUERY_FAILED,
                    payload={"reason": reason, "phase": PhaseName.INTAKE.value},
                )
            )
            session.log_action("DeliveryManager", "KB_QUERY_FAILED", {"reason": reason})
            return ""

        if not pack.kb_initialized:
            return ""

        lines: list[str] = ["### LUNA SYSTEM JUDGMENT KB (PRE-FLIGHT REFERENCE — NOT USER REQUIREMENT)"]
        if pack.active_principles:
            lines.append("#### Tier 1 — Owner Principles:")
            for p in pack.active_principles:
                lines.append(f"- [trust={p.trust_level}] {p.title}: {p.snippet[:220]}")
        if pack.system_reality:
            lines.append("#### Tier 2 — System Reality & Past Decisions:")
            for h in pack.system_reality:
                chosen_note = f" [Chosen: {h.chosen}]" if h.chosen else ""
                rej_note = f" [Rejected: {'; '.join(h.rejected_alternatives)}]" if h.rejected_alternatives else ""
                lines.append(f"- [trust={h.trust_level}] {h.title}{chosen_note}{rej_note}: {h.snippet[:220]}")
        if pack.revisit_alerts:
            lines.append("#### Revisit Alerts:")
            for a in pack.revisit_alerts:
                lines.append(f"- {a['title']}: revisit when {a['revisit_when']}")

        if len(lines) <= 1:
            return ""

        session.artifacts["kb_preflight_context"] = {
            "active_principles_count": len(pack.active_principles),
            "system_reality_count": len(pack.system_reality),
            "revisit_alerts_count": len(pack.revisit_alerts),
            "estimated_tokens": pack.estimated_tokens,
        }
        return "\n".join(lines)

    async def _run_intake_rework_loop(
        self,
        session: SessionState,
        session_id: str,
        requirement_text: str,
    ) -> tuple[IntakeAnalysisResult, bool, list[ReworkRoundRecord]]:
        """Runs Bounded Intake <-> Blind Reviewer Critique-Rebuttal loop with Circuit Breaker."""
        phase_rounds: list[ReworkRoundRecord] = []
        intake_result: IntakeAnalysisResult | None = None
        kb_preflight_ctx = self._build_preflight_kb_context(requirement_text, session)

        for round_num in range(1, self.max_rework_rounds + 1):
            reflexion_ctx = ReworkCircuitBreaker.build_reflexion_context(
                phase_rounds,
                human_feedback=session.human_feedback_history,
            )

            session.log_action("DeliveryManager", "DISPATCH_INTAKE_AGENT", {"round": round_num})
            # Reflexion stays inside INPUT; the KB pack goes to its own REFERENCE CONTEXT block (D11).
            intake_payload: str | dict[str, Any] = (
                {
                    "requirement": requirement_text,
                    "reflexion_context": reflexion_ctx,
                    "reference_context": kb_preflight_ctx,
                }
                if (reflexion_ctx or kb_preflight_ctx)
                else requirement_text
            )
            intake_result = await self.intake_agent.run_isolated(intake_payload, session_id=session_id)
            session.artifacts["intake_analysis"] = intake_result.model_dump()
            session.gate_results["Intake_Readiness_Gate"] = {
                "score": intake_result.weighted_score,
                "verdict": intake_result.verdict.value,
                "threshold": self.threshold,
                "round": round_num,
            }

            session.log_action("DeliveryManager", "DISPATCH_INDEPENDENT_REVIEWER", {"round": round_num})
            prior_debate = ReworkCircuitBreaker.summarize_debate(phase_rounds) if phase_rounds else ""
            review_payload = {
                "title": f"Intake_{session.title}",
                "content": self._render_blind_intake_markdown(intake_result),
                "raw_requirement": requirement_text,
                "prior_debate": prior_debate,
            }
            review_verdict = await self.reviewer_agent.run_isolated(review_payload, session_id=session_id)
            session.artifacts["independent_review"] = review_verdict.model_dump()

            passed = intake_result.verdict.value == "PASS" and review_verdict.approved
            critiques = [
                CritiqueItem(
                    item_id=f"INT-R{round_num}-{idx}",
                    severity=CritiqueSeverity.BLOCKER,
                    target="intake_specification",
                    finding=finding,
                    required_fix=(review_verdict.recommendations[idx - 1] if idx - 1 < len(review_verdict.recommendations) else ""),
                )
                for idx, finding in enumerate(review_verdict.critical_findings, 1)
            ]
            if intake_result.verdict.value != "PASS" and not critiques:
                critiques.append(
                    CritiqueItem(
                        item_id=f"INT-R{round_num}-GATE",
                        severity=CritiqueSeverity.BLOCKER,
                        target="readiness_gate",
                        finding=f"Readiness Gate {intake_result.verdict.value} ({intake_result.weighted_score}/{self.threshold})",
                        required_fix="Bổ sung chi tiết còn thiếu cho các chiều điểm thấp.",
                    )
                )

            record = ReworkRoundRecord(
                phase=PhaseName.INTAKE.value,
                round_number=round_num,
                producer_score=intake_result.weighted_score,
                reviewer_score=review_verdict.score,
                approved=passed,
                critiques=critiques,
                recommendations=review_verdict.recommendations,
            )
            phase_rounds.append(record)

            should_stop, stop_reason = ReworkCircuitBreaker.should_stop(phase_rounds, max_rounds=self.max_rework_rounds)
            if should_stop:
                record.circuit_breaker_triggered = not passed
                record.stop_reason = stop_reason
                session.rework_history.extend([r.model_dump() for r in phase_rounds])
                return intake_result, passed, phase_rounds

            session.log_action(
                "DeliveryManager",
                "INTAKE_REWORK_TRIGGERED",
                {"round": round_num, "next_round": round_num + 1, "blocker_count": len(critiques)},
            )

        if intake_result is None:
            raise InternalStateError(
                "Intake rework loop finished without producing a result",
                details={"phase": "intake", "session_id": session_id, "max_rework_rounds": self.max_rework_rounds},
            )
        session.rework_history.extend([r.model_dump() for r in phase_rounds])
        return intake_result, False, phase_rounds

    async def _run_planning_rework_loop(
        self,
        session: SessionState,
        session_id: str,
        intake_result: IntakeAnalysisResult,
        requirement_text: str,
    ) -> tuple[PlanningSpec, Any, bool, list[ReworkRoundRecord]]:
        """Runs Bounded Planning <-> Principal Architect Reviewer Critique-Rebuttal loop."""
        phase_rounds: list[ReworkRoundRecord] = []
        planning_spec: PlanningSpec | None = None
        plan_verdict: Any = None
        kb_preflight_ctx = self._build_preflight_kb_context(requirement_text, session)

        for round_num in range(1, self.max_rework_rounds + 1):
            reflexion_ctx = ReworkCircuitBreaker.build_reflexion_context(
                phase_rounds,
                human_feedback=session.human_feedback_history,
            )
            combined_ctx = "\n\n".join(p for p in [kb_preflight_ctx, reflexion_ctx] if p)

            session.log_action("DeliveryManager", "DISPATCH_PLANNING_AGENT", {"round": round_num})
            plan_payload: Any = (
                {
                    "intake_result": intake_result,
                    "raw_requirement": requirement_text,
                    "reflexion_context": combined_ctx,
                }
                if (combined_ctx or requirement_text)
                else intake_result
            )
            planning_spec = await self.planning_agent.run_isolated(plan_payload, session_id=session_id)
            session.artifacts["planning_spec"] = planning_spec.model_dump()

            session.log_action("DeliveryManager", "DISPATCH_PLANNING_REVIEWER", {"round": round_num})
            prior_debate = ReworkCircuitBreaker.summarize_debate(phase_rounds) if phase_rounds else ""
            review_payload = {
                "planning_spec": planning_spec,
                "raw_requirement": requirement_text,
                "prior_debate": prior_debate,
            }
            plan_verdict = await self.planning_reviewer_agent.run_isolated(review_payload, session_id=session_id)
            session.artifacts["planning_review"] = plan_verdict.model_dump()
            session.gate_results["Planning_Architecture_Gate"] = {
                "score": plan_verdict.score,
                "approved": plan_verdict.approved,
                "threshold": self.threshold,
                "round": round_num,
            }

            critiques = [
                CritiqueItem(
                    item_id=f"PLN-R{round_num}-{idx}",
                    severity=CritiqueSeverity.BLOCKER,
                    target="architecture",
                    finding=risk,
                    required_fix=(plan_verdict.recommendations[idx - 1] if idx - 1 < len(plan_verdict.recommendations) else ""),
                )
                for idx, risk in enumerate(plan_verdict.architectural_risks, 1)
            ]
            for idx, edge in enumerate(plan_verdict.missing_edge_cases, 1):
                critiques.append(
                    CritiqueItem(
                        item_id=f"PLN-R{round_num}-EDGE-{idx}",
                        severity=CritiqueSeverity.MAJOR,
                        target="edge_cases",
                        finding=f"Thiếu edge case: {edge}",
                    )
                )

            record = ReworkRoundRecord(
                phase=PhaseName.PLANNING.value,
                round_number=round_num,
                producer_score=plan_verdict.score,
                reviewer_score=plan_verdict.score,
                approved=bool(plan_verdict.approved),
                critiques=critiques,
                recommendations=plan_verdict.recommendations,
            )
            phase_rounds.append(record)

            should_stop, stop_reason = ReworkCircuitBreaker.should_stop(phase_rounds, max_rounds=self.max_rework_rounds)
            if should_stop:
                record.circuit_breaker_triggered = not plan_verdict.approved
                record.stop_reason = stop_reason
                session.rework_history.extend([r.model_dump() for r in phase_rounds])
                return planning_spec, plan_verdict, bool(plan_verdict.approved), phase_rounds

            session.log_action(
                "DeliveryManager",
                "PLANNING_REWORK_TRIGGERED",
                {"round": round_num, "next_round": round_num + 1, "blocker_count": len(critiques)},
            )

        if planning_spec is None:
            raise InternalStateError(
                "Planning rework loop finished without producing a spec",
                details={"phase": "planning", "session_id": session_id, "max_rework_rounds": self.max_rework_rounds},
            )
        session.rework_history.extend([r.model_dump() for r in phase_rounds])
        return planning_spec, plan_verdict, False, phase_rounds

    async def execute(self, payload: dict[str, Any], session_id: str) -> SessionState:  # noqa: C901, PLR0912, PLR0915  # listed in complexity-baseline.json
        """Runs (or resumes from checkpoint) the orchestrated delivery governance pipeline."""
        raw_requirement = str(payload.get("requirement", ""))
        clean_requirement = self.dlp.sanitize(raw_requirement).clean_text
        raw_title = str(payload.get("title", clean_requirement[:50].strip()))
        clean_title = self.dlp.sanitize(raw_title).clean_text or "Untitled Luna Session"

        existing = self.storage.get(session_id)
        if existing:
            session = existing
            if not clean_requirement and session.artifacts.get("requirement"):
                clean_requirement = str(session.artifacts["requirement"])
            elif clean_requirement:
                session.artifacts["requirement"] = clean_requirement
            session.status = PipelineStatus.RUNNING
        else:
            session = SessionState(
                session_id=session_id,
                title=clean_title,
                status=PipelineStatus.RUNNING,
                current_phase=PhaseName.INTAKE,
                is_synthetic=self._is_any_provider_synthetic(),
            )
            if clean_requirement:
                session.artifacts["requirement"] = clean_requirement

        if self._is_any_provider_synthetic():
            session.is_synthetic = True
            session.artifacts["synthetic"] = True

        intake_div = classify_model_diversity(self.intake_llm, self.reviewer_llm)
        planning_div = classify_model_diversity(self.planning_llm, self.planning_reviewer_llm)
        session.artifacts["model_diversity"] = {
            "intake_vs_reviewer": intake_div,
            "planning_vs_reviewer": planning_div,
        }

        session.log_action(
            "DeliveryManager",
            "PIPELINE_STARTED",
            {
                "title": session.title,
                "resumed_completed_phases": list(session.completed_phases),
                "is_synthetic": session.is_synthetic,
                "model_diversity": session.artifacts["model_diversity"],
            },
        )
        self.storage.save(session)

        # Bind EventBus telemetry sink to all LLM providers supporting usageMetadata reporting (M-04)
        for prov in (self.intake_llm, self.reviewer_llm, self.planning_llm, self.planning_reviewer_llm):
            if hasattr(prov, "bind_telemetry"):
                prov.bind_telemetry(self.event_bus, session_id)

        try:
            # PHASE 1: B0 INTAKE (Skip if already completed in checkpoint)
            if PhaseName.INTAKE.value not in session.completed_phases:
                session.current_phase = PhaseName.INTAKE
                await self.event_bus.publish(
                    BaseEvent(
                        session_id=session_id,
                        event_type=EventType.PHASE_STARTED,
                        payload={"phase": PhaseName.INTAKE.value},
                    )
                )

                intake_result, intake_passed, intake_rounds = await self._run_intake_rework_loop(
                    session=session,
                    session_id=session_id,
                    requirement_text=clean_requirement,
                )

                if not intake_passed:
                    review_data = session.artifacts.get("independent_review", {})
                    findings = review_data.get("critical_findings", [])
                    debate_summary = ReworkCircuitBreaker.summarize_debate(intake_rounds)
                    checkpoint = HITLCheckpoint(
                        checkpoint_id=f"hitl-intake-{session_id}",
                        phase=PhaseName.INTAKE.value,
                        gate_type="intake_gate",
                        title="Yêu cầu làm rõ thông tin trước khi chuyển sang Planning",
                        description=(
                            f"Intake đạt điểm {intake_result.weighted_score}/{self.threshold} sau "
                            f"{len(intake_rounds)} vòng phản biện. Auditor phát hiện {len(findings)} điểm rủi ro: "
                            f"{'; '.join(findings[:2])}"
                        ),
                        debate_summary=debate_summary,
                    )
                    return await self._pause_for_hitl(
                        session=session,
                        session_id=session_id,
                        checkpoint=checkpoint,
                        action_name="INTAKE_BLOCKED_HITL_TRIGGERED",
                        details={
                            "intake_verdict": intake_result.verdict.value,
                            "review_score": review_data.get("score"),
                            "critical_findings": findings,
                            "rework_rounds": len(intake_rounds),
                        },
                    )

                session.trust_level = SessionTrustLevel.BLIND_REVIEWED
                session.mark_phase_completed(PhaseName.INTAKE)
                session.log_action("DeliveryManager", "INTAKE_GATE_PASSED", {"next_phase": PhaseName.PLANNING.value, "trust_level": session.trust_level.value})
                self.storage.save(session)
            else:
                intake_result = IntakeAnalysisResult.model_validate(session.artifacts["intake_analysis"])

            # PHASE 2: B0 PLANNING (Skip if already completed in checkpoint)
            if PhaseName.PLANNING.value not in session.completed_phases:
                session.current_phase = PhaseName.PLANNING
                await self.event_bus.publish(
                    BaseEvent(
                        session_id=session_id,
                        event_type=EventType.PHASE_STARTED,
                        payload={"phase": PhaseName.PLANNING.value},
                    )
                )

                planning_spec, plan_verdict, plan_passed, plan_rounds = await self._run_planning_rework_loop(
                    session=session,
                    session_id=session_id,
                    intake_result=intake_result,
                    requirement_text=clean_requirement,
                )

                door_type, door_reasons = self.classify_decision_door(planning_spec)
                session.artifacts["bezos_door_classification"] = {
                    "door_type": door_type.value,
                    "reasons": door_reasons,
                }

                registry_audit = DependencyRegistryAudit()
                detected_pkgs: set[str] = set()
                for task in planning_spec.tasks_breakdown:
                    for crit in task.acceptance_criteria:
                        detected_pkgs.update(registry_audit.extract_imports_from_code(crit))
                detected_pkgs.update(registry_audit.extract_imports_from_code(planning_spec.architecture_overview))

                unvetted_packages: list[str] = []
                if detected_pkgs:
                    audit_result = registry_audit.audit_packages(detected_pkgs)
                    session.artifacts["dependency_registry_audit"] = audit_result.model_dump()
                    if not audit_result.passed:
                        unvetted_packages = list(audit_result.unvetted_packages)
                        session.log_action(
                            "DeliveryManager",
                            "UNVETTED_PACKAGES_DETECTED",
                            {"unvetted": unvetted_packages, "findings": [f.model_dump() for f in audit_result.findings]},
                        )

                # Only snapshot test baseline when caller explicitly specifies a target test_dir
                # (never implicitly hash cwd 'tests/' — use `luna verify-tests` for standalone verification)
                # Requirement 7 (D10): an unsigned baseline would be rejected by `verify`, and the
                # pipeline has no human signer, so it no longer writes one. It only records the skip.
                explicit_test_dir = payload.get("test_dir")
                if explicit_test_dir:
                    session.log_action(
                        "DeliveryManager",
                        "TEST_INTEGRITY_SNAPSHOT_SKIPPED",
                        {
                            "test_dir": str(explicit_test_dir),
                            "reason": "No human signer in the pipeline; run `luna verify-tests snapshot` to sign a baseline.",
                        },
                    )

                if not plan_passed:
                    debate_summary = ReworkCircuitBreaker.summarize_debate(plan_rounds)
                    checkpoint = HITLCheckpoint(
                        checkpoint_id=f"hitl-planning-{session_id}",
                        phase=PhaseName.PLANNING.value,
                        gate_type="planning_gate",
                        title="Yêu cầu hiệu chỉnh kiến trúc kỹ thuật trước khi chuyển sang Build",
                        description=(
                            f"Plan đạt điểm {plan_verdict.score}/{self.threshold} sau {len(plan_rounds)} vòng phản biện. "
                            f"Architect Auditor cảnh báo: {'; '.join(plan_verdict.architectural_risks[:2])}"
                        ),
                        debate_summary=debate_summary,
                    )
                    return await self._pause_for_hitl(
                        session=session,
                        session_id=session_id,
                        checkpoint=checkpoint,
                        action_name="PLANNING_BLOCKED_HITL_TRIGGERED",
                        details={
                            "plan_score": plan_verdict.score,
                            "architectural_risks": plan_verdict.architectural_risks,
                            "rework_rounds": len(plan_rounds),
                        },
                    )

                if unvetted_packages:
                    checkpoint = HITLCheckpoint(
                        checkpoint_id=f"hitl-deps-{session_id}",
                        phase=PhaseName.PLANNING.value,
                        gate_type="dependency_audit",
                        title="Cảnh báo Slopsquatting: Phát hiện thư viện ngoài Allowlist",
                        description=(
                            f"Kế hoạch đề xuất các package chưa được kiểm toán: {', '.join(unvetted_packages)}. "
                            "Cần Security/Lead xác nhận trước khi tiến hành."
                        ),
                    )
                    return await self._pause_for_hitl(
                        session=session,
                        session_id=session_id,
                        checkpoint=checkpoint,
                        action_name="DEPENDENCY_AUDIT_BLOCKED_HITL_TRIGGERED",
                        details={"unvetted_packages": unvetted_packages},
                    )

                if door_type == BezosDoorType.TYPE_1_ONE_WAY and not session.artifacts.get("type1_door_approved"):
                    checkpoint = HITLCheckpoint(
                        checkpoint_id=f"hitl-type1-approval-{session_id}",
                        phase=PhaseName.PLANNING.value,
                        gate_type="type1_door",
                        title="Phê duyệt quyết định Type-1 (Không thể đảo ngược - One-Way Door)",
                        description=(
                            f"Kế hoạch kỹ thuật đạt {plan_verdict.score}/{self.threshold} điểm, nhưng chứa các thay đổi "
                            f"không thể hoàn tác: {'; '.join(door_reasons)}. Cần Lead Developer hoặc Solution Architect duyệt trước khi tiến hành code."
                        ),
                        debate_summary=ReworkCircuitBreaker.summarize_debate(plan_rounds),
                    )
                    return await self._pause_for_hitl(
                        session=session,
                        session_id=session_id,
                        checkpoint=checkpoint,
                        action_name="TYPE_1_ONE_WAY_DOOR_HITL_TRIGGERED",
                        details={"door_reasons": door_reasons, "score": plan_verdict.score},
                    )

                session.mark_phase_completed(PhaseName.PLANNING)

            session.pending_checkpoint = None
            session.current_phase = PhaseName.BUILD
            session.status = PipelineStatus.COMPLETED
            door_info = session.artifacts.get("bezos_door_classification", {})
            session.log_action(
                "DeliveryManager",
                "PLANNING_GATE_PASSED_AUTONOMOUS",
                {"door_type": door_info.get("door_type", "unknown"), "next_phase": PhaseName.BUILD.value},
            )
            await self.event_bus.publish(
                BaseEvent(
                    session_id=session_id,
                    event_type=EventType.PHASE_COMPLETED,
                    payload={"phase": PhaseName.PLANNING.value, "status": "passed", "door_type": door_info.get("door_type")},
                )
            )
            self.storage.save(session)
            return session

        except Exception as err:
            safe_err = self.dlp.sanitize(str(err)).clean_text
            session.status = PipelineStatus.FAILED
            session.log_action("DeliveryManager", "PIPELINE_FAILED", {"error": safe_err})
            self.storage.save(session)
            raise

    async def _record_denied_session_approval(
        self,
        session: SessionState,
        checkpoint: dict[str, Any],
        audit: ApprovalAuditRecord,
        denial_reason: str,
    ) -> None:
        """A denied Type-1 approval changes nothing but the audit trail (3.6)."""
        write_session_audit(
            session,
            audit,
            action="HITL_APPROVAL_DENIED",
            checkpoint=checkpoint,
            include_feedback_history=False,
        )
        self.storage.save(session)
        await self.event_bus.publish(
            BaseEvent(
                session_id=session.session_id,
                event_type=EventType.APPROVAL_DENIED,
                payload={
                    "checkpoint_id": checkpoint.get("checkpoint_id", ""),
                    "gate_type": checkpoint.get("gate_type", ""),
                    "entry_point": audit.entry_point,
                    "denial_reason": denial_reason,
                    "status": PipelineStatus.HITL_PENDING.value,
                },
            )
        )

    async def resolve_hitl(
        self,
        session_id: str,
        action: HITLAction | str,
        reason: str = "",
        feedback: str = "",
        *,
        credential: ApprovalCredential | None = None,
        entry_point: EntryPoint = "cli",
        claimed_name: str = "",
        claimed_signoff: str = "",
        credential_source: CredentialSource = "signed_key",
        approver_unavailable: bool = False,
        now: datetime | None = None,
        resume: bool = True,
    ) -> SessionState:
        """Resolves a pending HITL checkpoint using 4 standard actions and optionally resumes execution.

        Approving a Type-1 checkpoint (D3) calls the Approval_Guard before any change. A denial
        keeps HITL_PENDING, records a `denied` entry in `audit_log`, emits APPROVAL_DENIED and
        raises HumanApprovalRequiredError. `claimed_name` is self-declared and only audited.
        """
        session, checkpoint_data = self._load_pending_session(session_id)
        resolved_action = action if isinstance(action, HITLAction) else HITLAction(str(action).lower())
        checkpoint = HITLCheckpoint.model_validate(checkpoint_data)
        clean_reason = self.dlp.sanitize(reason).clean_text if reason else ""

        # The guard decides here, before anything on the session changes (Requirement 1.4).
        record = await self._decision_record(
            session,
            checkpoint,
            checkpoint_data,
            resolved_action,
            clean_reason,
            session_id=session_id,
            credential=credential,
            entry_point=entry_point,
            claimed_name=claimed_name,
            claimed_signoff=claimed_signoff,
            credential_source=credential_source,
            approver_unavailable=approver_unavailable,
            now=now,
        )

        decided_by = record.identity if record is not None else "unknown"
        checkpoint.pending = False
        checkpoint.resolved_action = resolved_action
        checkpoint.resolved_by = decided_by
        checkpoint.resolved_reason = clean_reason
        checkpoint.human_feedback = self.dlp.sanitize(feedback).clean_text if feedback else ""
        checkpoint.resolved_at = datetime.now(UTC).isoformat()

        self._record_resolution(
            session,
            checkpoint,
            checkpoint_data,
            resolved_action,
            record,
            decided_by=decided_by,
            clean_reason=clean_reason,
            claimed_name=claimed_name,
        )

        await self.event_bus.publish(
            HITLResolvedEvent(
                session_id=session_id,
                checkpoint_id=checkpoint.checkpoint_id,
                action=resolved_action.value,
                actor=decided_by,
                reason=clean_reason,
                feedback_text=checkpoint.human_feedback,
            )
        )

        if resolved_action == HITLAction.REJECT:
            session.status = PipelineStatus.CANCELLED
            session.pending_checkpoint = checkpoint.model_dump()
            self.storage.save(session)
            return session

        if resolved_action == HITLAction.APPROVE:
            self._apply_approval(session, checkpoint)
        elif resolved_action in (HITLAction.FEEDBACK, HITLAction.EDIT):
            self._apply_feedback(session, checkpoint, claimed_name)

        if resume:
            return await self.run_isolated(
                {"requirement": session.artifacts.get("requirement", ""), "title": session.title},
                session_id=session_id,
            )
        return session

    def _load_pending_session(self, session_id: str) -> tuple[SessionState, dict[str, Any]]:
        """The session and a copy of its pending checkpoint; refuses a session that is not HITL_PENDING."""
        session = self.storage.get(session_id)
        if not session:
            raise ValueError(f"Không tìm thấy phiên '{session_id}'.")
        if session.status != PipelineStatus.HITL_PENDING or not session.pending_checkpoint:
            raise ValueError(
                f"Phiên '{session_id}' không ở trạng thái HITL_PENDING (hiện tại: {session.status.value})."
            )
        return session, dict(session.pending_checkpoint)

    async def _decision_record(
        self,
        session: SessionState,
        checkpoint: HITLCheckpoint,
        checkpoint_data: dict[str, Any],
        resolved_action: HITLAction,
        clean_reason: str,
        *,
        session_id: str,
        credential: ApprovalCredential | None,
        entry_point: EntryPoint,
        claimed_name: str,
        claimed_signoff: str,
        credential_source: CredentialSource,
        approver_unavailable: bool,
        now: datetime | None,
    ) -> ApprovalAuditRecord | None:
        """Audit record of the decision. A Type-1 approval goes through the Approval_Guard and a
        denial is recorded, then raised. FEEDBACK and EDIT decide nothing, so they return None."""
        if resolved_action == HITLAction.REJECT:
            return build_audit_record(
                outcome="rejected", entry_point=entry_point, claimed_name=claimed_name, reason=clean_reason, now=now
            )
        if resolved_action != HITLAction.APPROVE:
            return None
        if not is_type1_session_checkpoint(session, checkpoint_data):
            return build_audit_record(
                outcome="approved",
                entry_point=entry_point,
                claimed_name=claimed_name,
                claimed_signoff=claimed_signoff,
                reason=clean_reason,
                now=now,
            )
        guard = self.approval_guard or ApprovalGuard(None)
        decision = guard.authorize(
            session_approval_request(session, checkpoint_data),
            credential,
            entry_point=entry_point,
            claimed_name=claimed_name,
            claimed_signoff=claimed_signoff,
            reason=clean_reason,
            now=now,
            credential_source=credential_source,
            approver_unavailable=approver_unavailable,
        )
        if not decision.accepted:
            await self._record_denied_session_approval(
                session, checkpoint_data, decision.audit, decision.denial_reason or ""
            )
            raise HumanApprovalRequiredError(
                f"Type-1 checkpoint '{checkpoint.checkpoint_id}' approval denied by Approval_Guard: "
                f"{decision.denial_reason}.",
                details={
                    "session_id": session_id,
                    "checkpoint_id": checkpoint.checkpoint_id,
                    "denial_reason": decision.denial_reason,
                    "status": PipelineStatus.HITL_PENDING.value,
                },
            )
        return decision.audit

    def _record_resolution(
        self,
        session: SessionState,
        checkpoint: HITLCheckpoint,
        checkpoint_data: dict[str, Any],
        resolved_action: HITLAction,
        record: ApprovalAuditRecord | None,
        *,
        decided_by: str,
        clean_reason: str,
        claimed_name: str,
    ) -> None:
        """Writes the resolution: the shared audit entry for a decision, the feedback history otherwise."""
        if record is not None:
            write_session_audit(
                session,
                record,
                action=f"HITL_{resolved_action.value.upper()}",
                checkpoint=checkpoint_data,
                feedback=checkpoint.human_feedback,
            )
            return
        clean_claimed = self.dlp.sanitize(claimed_name).clean_text.strip() if claimed_name else ""
        session.human_feedback_history.append(
            {
                "checkpoint_id": checkpoint.checkpoint_id,
                "phase": checkpoint.phase,
                "action": resolved_action.value,
                "actor": decided_by,
                "claimed_name": clean_claimed,
                "reason": clean_reason,
                "feedback": checkpoint.human_feedback,
                "timestamp": checkpoint.resolved_at,
            }
        )
        session.log_action(
            decided_by,
            f"HITL_{resolved_action.value.upper()}",
            {
                "checkpoint_id": checkpoint.checkpoint_id,
                "gate_type": checkpoint.gate_type,
                "reason": clean_reason,
                "claimed_name": clean_claimed,
            },
        )

    def _apply_approval(self, session: SessionState, checkpoint: HITLCheckpoint) -> None:
        """An approved checkpoint closes its phase and the session runs again."""
        if checkpoint.gate_type in ("intake_gate", "intake_self_evaluated"):
            if session.trust_level != SessionTrustLevel.BLIND_REVIEWED:
                session.trust_level = SessionTrustLevel.HUMAN_VERIFIED
            readiness = session.gate_results.get("Readiness_Gate_6Dim")
            if isinstance(readiness, dict):
                readiness["trust_level"] = session.trust_level.value
                readiness["verified"] = True
            session.mark_phase_completed(PhaseName.INTAKE)
        elif checkpoint.gate_type in ("type1_door", "dependency_audit", "planning_gate"):
            session.artifacts["type1_door_approved"] = True
            session.mark_phase_completed(PhaseName.PLANNING)
        session.pending_checkpoint = None
        session.status = PipelineStatus.RUNNING
        self.storage.save(session)

    def _apply_feedback(self, session: SessionState, checkpoint: HITLCheckpoint, claimed_name: str) -> None:
        """FEEDBACK / EDIT appends the human text to the requirement and the session runs again."""
        clean_label = self.dlp.sanitize(claimed_name).clean_text.strip() if claimed_name else ""
        feedback_label = clean_label.upper() if clean_label else "NGƯỜI DÙNG"
        if checkpoint.human_feedback:
            prev_req = str(session.artifacts.get("requirement", ""))
            session.artifacts["requirement"] = (
                f"{prev_req}\n\n[BỔ SUNG TỪ {feedback_label}]: {checkpoint.human_feedback}"
                if prev_req
                else checkpoint.human_feedback
            )
        session.pending_checkpoint = None
        session.status = PipelineStatus.RUNNING
        self.storage.save(session)
