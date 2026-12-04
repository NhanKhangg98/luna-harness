"""Independent Reviewer & Quality Gate Audit Agent.

Addresses Pain Points:
- Q-07: Gian lận test / Vừa đá bóng vừa thổi còi (Builder tự chấm điểm).
- Q-09: Tự báo cáo sai (Self-reported false positive).
"""

from typing import Any

from pydantic import BaseModel, Field

from luna.adapters.llm.base import BaseLLMProvider
from luna.core.errors import InternalStateError
from luna.core.events import EventBus, GateEvaluatedEvent
from luna.core.watchdog import WatchdogTimer

from .base import BaseAgent


class ReviewVerdict(BaseModel):
    """Result of an independent adversarial review."""
    reviewer: str
    target_artifact: str
    approved: bool
    score: float = Field(ge=1.0, le=5.0)
    critical_findings: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)


REVIEWER_SYSTEM_PROMPT = """You are the Senior Independent QA Lead & Quality Gate Auditor.
Your job is to rigorously and adversarial review deliverables produced by other agents.
You MUST be critical, impartial, and assume nothing.
Find logical contradictions, unhandled failure modes, security loopholes, and ambiguities.
Never agree simply because the previous agent claimed it was done.
Output in Vietnamese.
"""


class ReviewerAgent(BaseAgent):
    """Independent Auditor agent running in complete execution and context isolation."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
        pass_threshold: float = 3.5,
    ) -> None:
        super().__init__(
            name="ReviewerAgent",
            role="Independent Adversarial QA Lead & Gate Auditor",
            llm=llm,
            event_bus=event_bus,
            watchdog=watchdog,
        )
        self.pass_threshold = pass_threshold

    async def execute(self, payload: dict[str, Any], session_id: str) -> ReviewVerdict:
        """Audits an incoming artifact against original requirements in complete isolation (Blind Review)."""
        artifact_title = payload.get("title", "Unknown Artifact")
        artifact_content = payload.get("content", "")
        raw_requirement = str(payload.get("raw_requirement", "")).strip()
        prior_debate = str(payload.get("prior_debate", "")).strip()

        grounding_section = (
            f"\n--- ORIGINAL REQUIREMENT (GROUND TRUTH — VERIFY AGAINST HALLUCINATED CLAIMS) ---\n"
            f"{raw_requirement}\n"
            f"--- ORIGINAL REQUIREMENT END ---\n"
            if raw_requirement
            else ""
        )
        prior_section = (
            f"\n--- PRIOR CRITIQUE HISTORY (VERIFY WHETHER PREVIOUS BLOCKERS WERE ACTUALLY FIXED) ---\n"
            f"{prior_debate}\n"
            f"--- PRIOR CRITIQUE END ---\n"
            if prior_debate
            else ""
        )

        prompt = (
            f"Please conduct an independent, adversarial quality audit of this deliverable:\n\n"
            f"Artifact: {artifact_title}\n"
            f"{grounding_section}"
            f"\n--- DELIVERABLE TO AUDIT ---\n"
            f"{artifact_content}\n"
            f"--- DELIVERABLE END ---\n"
            f"{prior_section}\n"
            f"Verify every captured claim against the original requirement. Flag hallucinated assumptions, "
            f"missing error handling, security gaps, and ambiguities brutally and honestly."
        )

        if self.llm is None:
            raise InternalStateError(
                "ReviewerAgent has no LLM provider",
                details={"agent": self.name},
            )
        verdict = await self.llm.generate_structured(
            prompt=prompt,
            schema=ReviewVerdict,
            system_prompt=REVIEWER_SYSTEM_PROMPT,
        )

        is_approved = verdict.score >= self.pass_threshold and len(verdict.critical_findings) == 0
        verdict.approved = is_approved

        gate_event = GateEvaluatedEvent(
            session_id=session_id,
            gate_name=f"Independent_Review_{artifact_title}",
            passed=is_approved,
            score=verdict.score,
            threshold=self.pass_threshold,
            summary=f"Audit by {self.name}: {'APPROVED' if is_approved else 'REJECTED'}",
            evidence={
                "critical_findings": verdict.critical_findings,
                "recommendations": verdict.recommendations,
                "grounded_with_raw_requirement": bool(raw_requirement),
            },
        )
        await self.event_bus.publish(gate_event)

        return verdict
