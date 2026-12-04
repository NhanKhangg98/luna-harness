"""Independent Architecture & Plan Auditor Agent."""


from pydantic import BaseModel, Field

from luna.adapters.llm.base import BaseLLMProvider
from luna.core.errors import InternalStateError
from luna.core.events import EventBus, GateEvaluatedEvent
from luna.core.watchdog import WatchdogTimer
from luna.phases.b0_planning.models import PlanningSpec

from .base import BaseAgent


class PlanningReviewVerdict(BaseModel):
    """Result of an independent architectural audit on PlanningSpec."""
    approved: bool
    score: float = Field(ge=1.0, le=5.0, description="Readiness score from 1.0 to 5.0")
    architectural_risks: list[str] = Field(default_factory=list)
    missing_edge_cases: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


PLANNING_REVIEWER_SYSTEM_PROMPT = """You are the Senior Principal Enterprise Architect & Security Lead.
Your mission is to perform an adversarial, independent quality audit on the Technical Planning Specification (PlanningSpec).

Review the technical spec against these critical questions:
1. Architecture Feasibility: Are there circular dependencies, single points of failure, or unscalable patterns?
2. API & Data Integrity: Are status codes, auth headers, PK/FK constraints, and idempotency keys specified?
3. Security & Compliance: Are passwords, tokens, or PII exposed in URLs or request payloads?
4. Edge Cases: Does the spec handle race conditions, network dropouts, transaction rollbacks, and timeouts?
5. Definition of Done: Are the acceptance criteria testable via automated tests?

CRITICAL RULES:
- Be strict and adversarial. If a critical edge case is missing, DO NOT APPROVE.
- Score >= 3.5 AND 0 architectural risks required to PASS.
- Output in Vietnamese.
"""


class PlanningReviewerAgent(BaseAgent):
    """Audits technical blueprints in an isolated execution thread/task."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
        pass_threshold: float = 3.5,
    ) -> None:
        super().__init__(
            name="PlanningReviewerAgent",
            role="Chief Enterprise Architect & Security Gatekeeper",
            llm=llm,
            event_bus=event_bus,
            watchdog=watchdog,
        )
        self.pass_threshold = pass_threshold

    async def execute(self, payload: PlanningSpec | dict | str, session_id: str) -> PlanningReviewVerdict:
        """Audits the planning specification independently with original requirement grounding."""
        raw_requirement = ""
        prior_debate = ""

        if isinstance(payload, PlanningSpec):
            spec_md = payload.to_markdown()
        elif isinstance(payload, dict) and "planning_spec" in payload:
            raw_spec = payload["planning_spec"]
            spec_obj = raw_spec if isinstance(raw_spec, PlanningSpec) else PlanningSpec.model_validate(raw_spec)
            spec_md = spec_obj.to_markdown()
            raw_requirement = str(payload.get("raw_requirement", "")).strip()
            prior_debate = str(payload.get("prior_debate", "")).strip()
        elif isinstance(payload, dict):
            spec_md = PlanningSpec.model_validate(payload).to_markdown()
        else:
            spec_md = str(payload)

        parts = ["Please conduct an independent adversarial review of this Technical Planning Specification:\n"]
        if raw_requirement:
            parts.append(f"--- ORIGINAL REQUIREMENT (GROUND TRUTH) ---\n{raw_requirement}\n--- END REQUIREMENT ---\n")
        parts.append(f"--- SPEC START ---\n{spec_md}\n--- SPEC END ---\n")
        if prior_debate:
            parts.append(f"--- PRIOR ARCHITECTURE CRITIQUE HISTORY ---\n{prior_debate}\n--- END HISTORY ---\n")
        prompt = "\n".join(parts)

        if self.llm is None:
            raise InternalStateError(
                "PlanningReviewerAgent has no LLM provider",
                details={"agent": self.name},
            )
        verdict = await self.llm.generate_structured(
            prompt=prompt,
            schema=PlanningReviewVerdict,
            system_prompt=PLANNING_REVIEWER_SYSTEM_PROMPT,
        )

        is_approved = verdict.score >= self.pass_threshold and len(verdict.architectural_risks) == 0
        verdict.approved = is_approved

        gate_event = GateEvaluatedEvent(
            session_id=session_id,
            gate_name="Planning_Architecture_Gate",
            passed=is_approved,
            score=verdict.score,
            threshold=self.pass_threshold,
            summary=f"Plan Review by {self.name}: {'PASSED' if is_approved else 'BLOCKED'}",
            evidence={
                "architectural_risks": verdict.architectural_risks,
                "missing_edge_cases": verdict.missing_edge_cases,
                "recommendations": verdict.recommendations,
                "grounded_with_raw_requirement": bool(raw_requirement),
            },
        )
        await self.event_bus.publish(gate_event)

        return verdict
