"""Independent Reviewer & Quality Gate Audit Agent.

Addresses Pain Points:
- Q-07: Gian lận test / Vừa đá bóng vừa thổi còi (Builder tự chấm điểm).
- Q-09: Tự báo cáo sai (Self-reported false positive).
"""

from typing import Any

from pydantic import BaseModel, Field

from luna.adapters.llm.base import BaseLLMProvider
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
        """Audits an incoming artifact against strict criteria in complete isolation."""
        artifact_title = payload.get("title", "Unknown Artifact")
        artifact_content = payload.get("content", "")

        prompt = (
            f"Please conduct an independent, adversarial quality audit of this deliverable:\n\n"
            f"Artifact: {artifact_title}\n"
            f"Content:\n{artifact_content}\n\n"
            f"Identify any gaps, missing error handling, and provide a brutally honest evaluation."
        )

        # Call isolated LLM for audit
        verdict = await self.llm.generate_structured(
            prompt=prompt,
            schema=ReviewVerdict,
            system_prompt=REVIEWER_SYSTEM_PROMPT,
        )

        # Deterministic Pass/Fail override
        is_approved = verdict.score >= self.pass_threshold and len(verdict.critical_findings) == 0
        verdict.approved = is_approved

        # Publish Gate Evaluated Event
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
            },
        )
        await self.event_bus.publish(gate_event)

        return verdict
