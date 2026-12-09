"""Unit tests for Multi-Agent Delivery Manager & Isolated Reviewer."""

from luna.agents.base import BaseAgent
from luna.agents.delivery_manager import DeliveryManager
from luna.agents.intake_agent import IntakeAgent
from luna.agents.planning_reviewer_agent import PlanningReviewVerdict
from luna.agents.reviewer_agent import ReviewerAgent, ReviewVerdict
from luna.core.events import EventBus, EventType, HITLRequestedEvent
from luna.core.persistence import SessionStorage
from luna.core.ports.llm import BaseLLMProvider
from luna.core.state import PhaseName, PipelineStatus
from luna.phases.b0_intake.models import (
    DimensionScore,
    IntakeAnalysisResult,
    IntakeVerdict,
)
from luna.phases.b0_planning.models import PlanningSpec, PlanTask


class MockMultiAgentLLM(BaseLLMProvider):
    """Deterministic mock provider simulating distinct responses for intake & review."""

    def __init__(self, should_pass: bool = True) -> None:
        self.should_pass = should_pass

    async def generate(self, prompt: str, system_prompt=None, temperature=0.2, max_tokens=4096) -> str:
        return "mock text"

    async def generate_structured(self, prompt: str, schema, system_prompt=None, temperature=0.1):
        if schema == IntakeAnalysisResult:
            score = 4.2 if self.should_pass else 2.0
            return IntakeAnalysisResult(
                topic="E-Commerce Feature",
                dimensions=[
                    DimensionScore(
                        dimension_key="scope_context",
                        dimension_name="Scope & Context",
                        score=score,
                        captured=["Target users"],
                        gaps=[],
                    ),
                    DimensionScore(
                        dimension_key="business_flow",
                        dimension_name="Business Flow",
                        score=score,
                        captured=["State machine"],
                        gaps=[],
                    ),
                    DimensionScore(
                        dimension_key="data_validation",
                        dimension_name="Data & Validation",
                        score=score,
                        captured=["Schema validation"],
                        gaps=[],
                    ),
                    DimensionScore(
                        dimension_key="integration_api",
                        dimension_name="Integration & API",
                        score=score,
                        captured=["REST API"],
                        gaps=[],
                    ),
                    DimensionScore(
                        dimension_key="security_nfr",
                        dimension_name="Security & NFR",
                        score=score,
                        captured=["Auth"],
                        gaps=[],
                    ),
                    DimensionScore(
                        dimension_key="ui_behavior",
                        dimension_name="UI Behavior",
                        score=score,
                        captured=["Screens"],
                        gaps=[],
                    ),
                ],
                weighted_score=1.0,
                verdict=IntakeVerdict.FAIL,
                follow_up_questions=[],
                next_steps=["Proceed"],
            )

        if schema == ReviewVerdict:
            if self.should_pass:
                return ReviewVerdict(
                    reviewer="IndependentQA",
                    target_artifact="Intake Spec",
                    approved=True,
                    score=4.5,
                    critical_findings=[],
                    recommendations=["LGTM"],
                )
            else:
                return ReviewVerdict(
                    reviewer="IndependentQA",
                    target_artifact="Intake Spec",
                    approved=False,
                    score=2.2,
                    critical_findings=["Critical API timeout loophole", "No fallback mechanism"],
                    recommendations=["Add refund exception handling"],
                )

        if schema == PlanningSpec:
            # cũ → mới (2C): cũ plan không có task và tổng quan 28 ký tự, nên ra Type-2 và phiên tự chạy xong;
            # mới plan mỏng như vậy là Type-1 (không đủ thông tin để phân loại). Mock nay là một plan nội bộ
            # đầy đủ, để test vẫn kiểm đúng điều nó định kiểm: Type-2 thì phiên tự hoàn tất.
            return PlanningSpec(
                feature_name="Checkout Feature",
                architecture_overview="Clean hexagonal architecture for the checkout feature",
                api_contracts=[],
                data_model_changes=[],
                tasks_breakdown=[
                    PlanTask(task_id="T1", title="Add checkout helper", layer="core", acceptance_criteria=["All tests pass"])
                ],
                edge_cases=[],
                definition_of_done=["All tests pass"],
            )

        if schema == PlanningReviewVerdict:
            return PlanningReviewVerdict(
                approved=True,
                score=4.5,
                architectural_risks=[],
                missing_edge_cases=[],
                recommendations=["LGTM: Architecture approved"],
            )

        raise ValueError(f"Unknown schema: {schema}")


def test_agent_inheritance():
    """Verify that IntakeAgent and ReviewerAgent properly inherit from BaseAgent."""
    # cũ → mới (task 23.3): cũ dựa vào GeminiProvider() mặc định; mới truyền provider tường minh
    intake = IntakeAgent(llm=MockMultiAgentLLM(should_pass=True))
    reviewer = ReviewerAgent(llm=MockMultiAgentLLM(should_pass=True))
    assert isinstance(intake, BaseAgent)
    assert isinstance(reviewer, BaseAgent)
    assert intake.name == "IntakeAgent"
    assert reviewer.name == "ReviewerAgent"
    assert intake.agent_id != reviewer.agent_id


async def test_delivery_manager_orchestration_pass(tmp_path):
    """Verify DeliveryManager orchestrates Intake and Independent Reviewer in isolation (PASS scenario)."""
    from luna.core.watchdog import WatchdogTimer
    storage = SessionStorage(storage_dir=tmp_path)
    event_bus = EventBus()
    events = []

    def _listener(ev):
        events.append(ev)

    event_bus.subscribe(_listener)

    mock_llm = MockMultiAgentLLM(should_pass=True)
    watchdog = WatchdogTimer(default_timeout_seconds=0, allow_disable=True)
    manager = DeliveryManager(
        llm=mock_llm,
        event_bus=event_bus,
        watchdog=watchdog,
        storage=storage,
        threshold=3.5,
    )

    session = await manager.run_isolated(
        {"requirement": "Build robust checkout system", "title": "Checkout Feature"},
        session_id="test-session-pass",
    )
    assert session.status == PipelineStatus.COMPLETED
    assert session.current_phase in (PhaseName.PLANNING, PhaseName.BUILD)
    assert session.artifacts.intake_analysis is not None
    assert session.artifacts.independent_review is not None

    # Verify independent task events emitted
    task_start_events = [e for e in events if e.event_type == EventType.TASK_STARTED]
    assert len(task_start_events) >= 3


async def test_delivery_manager_orchestration_blocks_on_review_fail(tmp_path):
    """Verify DeliveryManager BLOCKS and triggers HITL when Independent Reviewer rejects deliverable."""
    from luna.core.watchdog import WatchdogTimer
    storage = SessionStorage(storage_dir=tmp_path)
    event_bus = EventBus()
    events = []

    def _listener(ev):
        events.append(ev)

    event_bus.subscribe(_listener)

    mock_llm = MockMultiAgentLLM(should_pass=False)
    watchdog = WatchdogTimer(default_timeout_seconds=0, allow_disable=True)
    manager = DeliveryManager(
        llm=mock_llm,
        event_bus=event_bus,
        watchdog=watchdog,
        storage=storage,
        threshold=3.5,
    )

    session = await manager.run_isolated(
        {"requirement": "Vague checkout idea", "title": "Vague Task"},
        session_id="test-session-fail",
    )
    # Blocked at HITL_PENDING, not allowed into PLANNING!
    assert session.status == PipelineStatus.HITL_PENDING
    assert session.current_phase == PhaseName.INTAKE

    # Verify HITLRequestedEvent was fired
    hitl_events = [e for e in events if isinstance(e, HITLRequestedEvent)]
    assert len(hitl_events) == 1
    assert "Critical API timeout loophole" in hitl_events[0].description
