"""Specialized Planning Agent for Architecture and Work Breakdown."""


from luna.adapters.llm.base import BaseLLMProvider
from luna.core.events import EventBus
from luna.core.watchdog import WatchdogTimer
from luna.phases.b0_intake.models import IntakeAnalysisResult
from luna.phases.b0_planning.models import PlanningSpec
from luna.phases.b0_planning.planner import PlanningEngine

from .base import BaseAgent


class PlanningAgent(BaseAgent):
    """Specialized Agent focusing on Technical Architecture, API Contracts, and WBS."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
    ) -> None:
        super().__init__(
            name="PlanningAgent",
            role="Lead Solution Architect & Technical Planner",
            llm=llm,
            event_bus=event_bus,
            watchdog=watchdog,
        )
        self.engine = PlanningEngine(
            llm=self.llm,
            event_bus=self.event_bus,
        )

    async def execute(self, payload: IntakeAnalysisResult | dict, session_id: str) -> PlanningSpec:
        """Generates technical blueprint from validated intake (and optional rework context)."""
        reflexion_context = ""
        raw_requirement = ""
        if isinstance(payload, dict) and "intake_result" in payload:
            raw_intake = payload["intake_result"]
            intake_result = (
                raw_intake
                if isinstance(raw_intake, IntakeAnalysisResult)
                else IntakeAnalysisResult.model_validate(raw_intake)
            )
            reflexion_context = str(payload.get("reflexion_context", "")).strip()
            raw_requirement = str(payload.get("raw_requirement", "")).strip()
        elif isinstance(payload, dict):
            intake_result = IntakeAnalysisResult.model_validate(payload)
        else:
            intake_result = payload

        return await self.engine.plan(
            intake_result,
            session_id=session_id,
            reflexion_context=reflexion_context,
            raw_requirement=raw_requirement,
        )
