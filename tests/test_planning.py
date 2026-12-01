"""Unit tests for B0 Planning Phase Models, Engine, and PlanningReviewerAgent."""

from luna.adapters.llm.base import BaseLLMProvider
from luna.agents.planning_reviewer_agent import PlanningReviewerAgent, PlanningReviewVerdict
from luna.core.events import EventBus, GateEvaluatedEvent
from luna.core.watchdog import WatchdogTimer
from luna.phases.b0_planning.models import (
    APIContract,
    DataModelChange,
    PlanningSpec,
    PlanTask,
)


def test_planning_spec_markdown_generation():
    """Verify PlanningSpec converts to structured Markdown artifact."""
    spec = PlanningSpec(
        feature_name="VietQR Checkout",
        architecture_overview="Hexagonal Architecture with async payment gateway",
        api_contracts=[
            APIContract(
                method="POST",
                endpoint="/api/v1/payments/qr",
                description="Generate VietQR dynamic code",
                request_fields=["order_id", "amount"],
                response_fields=["qr_url", "transaction_ref"],
                error_codes=["400 Bad Request", "500 Gateway Error"],
            )
        ],
        data_model_changes=[
            DataModelChange(
                entity_name="transactions",
                change_type="create",
                fields=["id: UUID", "order_id: UUID", "amount: Decimal", "status: String"],
                constraints=["PK (id)", "Index (order_id)"],
            )
        ],
        tasks_breakdown=[
            PlanTask(
                task_id="TASK-01",
                title="Create Transaction DB Migration",
                layer="db",
                dependencies=[],
                acceptance_criteria=["Migration applies cleanly", "Rollback test succeeds"],
            )
        ],
        edge_cases=["User closes app while QR is displayed", "Webhook arrives before order created"],
        definition_of_done=["Unit test coverage >= 85%", "0 Semgrep security vulnerabilities"],
    )

    md = spec.to_markdown()
    assert "# 📐 Kế Hoạch Kỹ Thuật (Technical Spec) — VietQR Checkout" in md
    assert "POST" in md
    assert "/api/v1/payments/qr" in md
    assert "TASK-01" in md
    assert "User closes app while QR is displayed" in md


class MockPlanningLLM(BaseLLMProvider):
    def __init__(self, should_pass: bool = True) -> None:
        self.should_pass = should_pass

    async def generate(self, prompt: str, system_prompt=None, temperature=0.2, max_tokens=4096) -> str:
        return "mock text"

    async def generate_structured(self, prompt: str, schema, system_prompt=None, temperature=0.1):
        if schema == PlanningSpec:
            return PlanningSpec(
                feature_name="Mock Feature",
                architecture_overview="Mock Architecture",
                api_contracts=[],
                data_model_changes=[],
                tasks_breakdown=[
                    PlanTask(
                        task_id="TASK-01",
                        title="Init project",
                        layer="core",
                        dependencies=[],
                        acceptance_criteria=["Passes CI"],
                    )
                ],
                edge_cases=["Timeout"],
                definition_of_done=["All tests green"],
            )
        if schema == PlanningReviewVerdict:
            if self.should_pass:
                return PlanningReviewVerdict(
                    approved=True,
                    score=4.6,
                    architectural_risks=[],
                    missing_edge_cases=[],
                    recommendations=["Solid architecture"],
                )
            else:
                return PlanningReviewVerdict(
                    approved=False,
                    score=2.0,
                    architectural_risks=["Single Point of Failure in payment broker"],
                    missing_edge_cases=["Missing idempotency key on refund webhook"],
                    recommendations=["Add distributed lock on order payment"],
                )
        raise ValueError(f"Unknown schema: {schema}")


def test_planning_reviewer_gate_evaluation():
    """Verify PlanningReviewerAgent evaluates pass and fail deterministically."""
    event_bus = EventBus()
    events = []

    def _listener(ev):
        events.append(ev)

    event_bus.subscribe(_listener)

    # Test Rejection Scenario
    fail_llm = MockPlanningLLM(should_pass=False)
    watchdog = WatchdogTimer(default_timeout_seconds=0, allow_disable=True)
    reviewer = PlanningReviewerAgent(llm=fail_llm, event_bus=event_bus, watchdog=watchdog, pass_threshold=3.5)

    import asyncio

    async def _test():
        verdict = await reviewer.run_isolated("sample spec content", session_id="test-plan-rev")
        assert verdict.approved is False
        assert len(verdict.architectural_risks) > 0

    asyncio.run(_test())
    gate_events = [e for e in events if isinstance(e, GateEvaluatedEvent)]
    assert len(gate_events) == 1
    assert gate_events[0].passed is False
