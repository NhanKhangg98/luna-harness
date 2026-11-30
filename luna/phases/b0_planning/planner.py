"""Planning Engine Implementation."""


from luna.adapters.llm.base import BaseLLMProvider
from luna.adapters.llm.gemini import GeminiProvider
from luna.core.events import EventBus
from luna.phases.b0_intake.models import IntakeAnalysisResult

from .models import PlanningSpec

SYSTEM_PLANNING_PROMPT = """You are the Principal Software Architect and Technical Lead for LUNA-HARNESS.
Your job is to translate an approved 6-dimension Intake Analysis into an actionable, concrete Technical Specification (Planning Spec).

You must specify:
1. Architecture Overview: Clean Architecture / Ports & Adapters design, state transitions, components.
2. API Contracts: HTTP Method, clean REST endpoints, request/response payload fields, error status codes.
3. Data Model Changes: Tables/Collections, data types, primary/foreign keys, constraints, indexes.
4. Granular WBS Tasks: Small, testable tasks categorized by layer (core, api, db, ui) with clear dependencies and acceptance criteria.
5. Edge Cases: Explicitly address network partition, race conditions, timeout rollbacks, idempotency, and invalid inputs.
6. Definition of Done (DoD): Concrete checklist required before release (0 security vulnerabilities, test coverage, metrics).

CRITICAL RULES:
- Be precise and implementation-ready. Avoid generic bullet points like "implement feature".
- Provide concrete endpoints, table names, and field types.
- Output in Vietnamese.
"""


class PlanningEngine:
    """Executes technical specification generation based on validated intake requirements."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        self.llm = llm or GeminiProvider()
        self.event_bus = event_bus or EventBus()

    async def plan(
        self,
        intake_result: IntakeAnalysisResult,
        session_id: str = "luna-planning-session",
    ) -> PlanningSpec:
        """Generates a complete PlanningSpec from an approved IntakeAnalysisResult."""
        prompt = (
            f"Please generate a complete Technical Specification (Planning Spec) based on this approved Intake Analysis:\n\n"
            f"--- INTAKE SPEC START ---\n"
            f"{intake_result.to_markdown()}\n"
            f"--- INTAKE SPEC END ---\n"
        )

        return await self.llm.generate_structured(
            prompt=prompt,
            schema=PlanningSpec,
            system_prompt=SYSTEM_PLANNING_PROMPT,
        )
