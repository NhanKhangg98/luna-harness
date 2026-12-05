"""Planning Engine Implementation."""

from luna.core.errors import LLMProviderRequiredError
from luna.core.events import EventBus
from luna.core.ports.llm import BaseLLMProvider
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
        if llm is None:
            # No silent GeminiProvider() default (Requirement 18.6, D24).
            raise LLMProviderRequiredError(
                "PlanningEngine needs an LLM provider; build one at the entry point and pass llm=...",
                details={"component": "PlanningEngine"},
            )
        self.llm: BaseLLMProvider = llm
        self.event_bus = event_bus or EventBus()

    async def plan(
        self,
        intake_result: IntakeAnalysisResult,
        session_id: str = "luna-planning-session",
        reflexion_context: str = "",
        raw_requirement: str = "",
    ) -> PlanningSpec:
        """Generates a complete PlanningSpec from an approved IntakeAnalysisResult (and optional rework feedback)."""
        parts = [
            "Please generate a complete Technical Specification (Planning Spec) based on this approved Intake Analysis:\n",
        ]
        if raw_requirement:
            parts.append(f"--- ORIGINAL REQUIREMENT ---\n{raw_requirement}\n--- END ORIGINAL REQUIREMENT ---\n")
        parts.append(f"--- INTAKE SPEC START ---\n{intake_result.to_markdown()}\n--- INTAKE SPEC END ---\n")
        if reflexion_context:
            parts.append(f"\n{reflexion_context}\n")

        prompt = "\n".join(parts)

        return await self.llm.generate_structured(
            prompt=prompt,
            schema=PlanningSpec,
            system_prompt=SYSTEM_PLANNING_PROMPT,
        )
