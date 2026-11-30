"""Intake Analyzer Agent Implementation."""

from luna.adapters.llm.base import BaseLLMProvider
from luna.adapters.llm.gemini import GeminiProvider
from luna.core.events import EventBus, GateEvaluatedEvent

from .models import (
    DIMENSION_WEIGHTS,
    IntakeAnalysisResult,
    IntakeVerdict,
)

SYSTEM_INTAKE_PROMPT = """You are the Lead Intake Analyst for the LUNA AI-Native Delivery Harness.
Your mission is to serve as the front door of the delivery pipeline.
You receive raw requirements, meeting transcripts, or solution descriptions, and evaluate them against 6 rigorous dimensions:

1. scope_context: Scope & Context (objective, target users, in/out of scope boundaries) [Weight 20%]
2. business_flow: Business Flow (step-by-step logic, state transitions, branch conditions, exceptions) [Weight 20%]
3. data_validation: Data & Validation (schema, field types, constraints, nullability, formats) [Weight 15%]
4. integration_api: Integration & API (protocols, third-party services, endpoints, payload formats) [Weight 15%]
5. security_nfr: Security & NFR (roles, permissions, rate-limits, data privacy, performance, DLP) [Weight 15%]
6. ui_behavior: UI Behavior & DX (screens, states: loading/empty/error, interactions, responsiveness) [Weight 15%]

SCORING CRITERIA (1.0 to 5.0 for each dimension):
- 5.0: Complete and crystal clear. Ready for production implementation without assumptions.
- 4.0: High quality. Only 1-2 trivial details missing.
- 3.0: High-level overview present, but lacks edge cases or concrete field details.
- 2.0: Mentioned briefly in passing; highly ambiguous.
- 1.0: Not mentioned at all.

RULES:
- Be brutally honest. If information does not exist in the prompt, mark score as 1.0-2.0. DO NOT HALLUCINATE OR GUESS.
- List concrete gaps and specific, answerable follow-up questions.
- Write output in Vietnamese.
"""


class IntakeAnalyzer:
    """Orchestrates requirements intake analysis with deterministic gate calculation."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        threshold: float = 3.5,
    ) -> None:
        self.llm = llm or GeminiProvider()
        self.event_bus = event_bus or EventBus()
        self.threshold = threshold

    def evaluate_verdict_sync(
        self,
        result: IntakeAnalysisResult,
        session_id: str = "luna-intake-session",
    ) -> IntakeAnalysisResult:
        """DETERMINISTIC COMPUTATIONAL SCAFFOLD (SYNCHRONOUS):

        Guarantees that weighted score and gate verdict are calculated
        strictly by Python code, not LLM imagination.
        """
        total_score = 0.0
        total_weight = 0.0

        for dim in result.dimensions:
            weight = DIMENSION_WEIGHTS.get(dim.dimension_key, 0.15)
            total_score += dim.score * weight
            total_weight += weight

        computed_weighted_score = round(total_score / total_weight, 2) if total_weight > 0 else 1.0
        result.weighted_score = computed_weighted_score

        if computed_weighted_score >= self.threshold:
            result.verdict = IntakeVerdict.PASS
        elif computed_weighted_score >= 2.5:
            result.verdict = IntakeVerdict.WARN
        else:
            result.verdict = IntakeVerdict.FAIL

        # Publish Gate Evaluated Event synchronously
        gate_event = GateEvaluatedEvent(
            session_id=session_id,
            gate_name="Readiness_Gate_6Dim",
            passed=(result.verdict == IntakeVerdict.PASS),
            score=computed_weighted_score,
            threshold=self.threshold,
            summary=f"Intake Verdict: {result.verdict.value} (Score: {computed_weighted_score}/{self.threshold})",
            evidence={
                "topic": result.topic,
                "dimension_scores": {d.dimension_key: d.score for d in result.dimensions},
            },
        )
        self.event_bus.publish_sync(gate_event)

        return result

    async def evaluate_verdict(
        self,
        result: IntakeAnalysisResult,
        session_id: str = "luna-intake-session",
    ) -> IntakeAnalysisResult:
        """DETERMINISTIC COMPUTATIONAL SCAFFOLD (ASYNC):"""
        return self.evaluate_verdict_sync(result, session_id=session_id)

    async def analyze(
        self,
        raw_requirement: str,
        session_id: str = "luna-intake-session",
        topic_hint: str | None = None,
    ) -> IntakeAnalysisResult:
        prompt = (
            f"Please perform a complete 6-dimension Intake Analysis on the following input:\n\n"
            f"--- INPUT START ---\n"
            f"{raw_requirement}\n"
            f"--- INPUT END ---\n"
        )
        if topic_hint:
            prompt += f"\nTopic Hint: {topic_hint}"

        # Call LLM for structured analysis
        result = await self.llm.generate_structured(
            prompt=prompt,
            schema=IntakeAnalysisResult,
            system_prompt=SYSTEM_INTAKE_PROMPT,
        )

        return await self.evaluate_verdict(result, session_id=session_id)
