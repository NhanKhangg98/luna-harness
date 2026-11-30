"""Specialized Intake Agent for Requirements Analysis."""


from luna.adapters.llm.base import BaseLLMProvider
from luna.core.events import EventBus
from luna.core.watchdog import WatchdogTimer
from luna.phases.b0_intake.analyzer import IntakeAnalyzer
from luna.phases.b0_intake.models import IntakeAnalysisResult

from .base import BaseAgent


class IntakeAgent(BaseAgent):
    """Specialized Agent focusing strictly on 6-dimension discovery and gap analysis."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
        threshold: float = 3.5,
    ) -> None:
        super().__init__(
            name="IntakeAgent",
            role="Lead Requirements Discovery & Intake Analyst",
            llm=llm,
            event_bus=event_bus,
            watchdog=watchdog,
        )
        self.analyzer = IntakeAnalyzer(
            llm=self.llm,
            event_bus=self.event_bus,
            threshold=threshold,
        )

    async def execute(self, payload: str, session_id: str) -> IntakeAnalysisResult:
        """Analyzes raw requirements and returns structured 6-dimension results."""
        return await self.analyzer.analyze(payload, session_id=session_id)
