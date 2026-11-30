"""Unit and functional tests for Luna Harness core and intake phase."""

import asyncio
import pytest
from luna.adapters.llm.base import BaseLLMProvider
from luna.core.events import EventBus, GateEvaluatedEvent
from luna.core.watchdog import WatchdogTimer, WatchdogTimeoutError
from luna.phases.b0_intake.models import (
    DimensionScore,
    FollowUpQuestion,
    IntakeAnalysisResult,
    IntakeVerdict,
)
from luna.phases.b0_intake.analyzer import IntakeAnalyzer


class MockLLMProvider(BaseLLMProvider):
    """Deterministic mock provider for unit tests."""

    async def generate(self, prompt: str, system_prompt=None, temperature=0.2, max_tokens=4096) -> str:
        return "mock response"

    async def generate_structured(self, prompt: str, schema, system_prompt=None, temperature=0.1):
        # Return synthetic 6-dimension evaluation
        return IntakeAnalysisResult(
            topic="Test Feature",
            dimensions=[
                DimensionScore(
                    dimension_key="scope_context",
                    dimension_name="Scope & Context",
                    score=4.5,
                    captured=["Mục tiêu rõ ràng", "Đối tượng bệnh nhân"],
                    gaps=[],
                ),
                DimensionScore(
                    dimension_key="business_flow",
                    dimension_name="Business Flow",
                    score=4.0,
                    captured=["Luồng thanh toán QR"],
                    gaps=["Chưa có luồng hoàn tiền khi timeout"],
                ),
                DimensionScore(
                    dimension_key="data_validation",
                    dimension_name="Data & Validation",
                    score=3.5,
                    captured=["Mã hóa đơn", "Số tiền"],
                    gaps=["Thiếu format số điện thoại"],
                ),
                DimensionScore(
                    dimension_key="integration_api",
                    dimension_name="Integration & API",
                    score=4.0,
                    captured=["Cổng VietQR"],
                    gaps=[],
                ),
                DimensionScore(
                    dimension_key="security_nfr",
                    dimension_name="Security & NFR",
                    score=3.0,
                    captured=["Xác thực JWT"],
                    gaps=["Chưa có rate limit"],
                ),
                DimensionScore(
                    dimension_key="ui_behavior",
                    dimension_name="UI Behavior",
                    score=3.5,
                    captured=["Màn hình quét mã"],
                    gaps=["Thiếu trạng thái lỗi khi mất mạng"],
                ),
            ],
            weighted_score=1.0,  # Will be recomputed deterministically!
            verdict=IntakeVerdict.FAIL,
            follow_up_questions=[
                FollowUpQuestion(
                    topic="Refund",
                    question="Nếu khách quét mã trừ tiền nhưng cổng thanh toán báo timeout thì xử lý thế nào?",
                    reason="Tránh khiếu nại của bệnh nhân",
                )
            ],
            next_steps=["Xác nhận quy trình hoàn tiền", "Chuyển sang Planning"],
        )


@pytest.mark.asyncio
async def test_watchdog_terminates_hanging_task():
    """Verify Watchdog Timer raises WatchdogTimeoutError when a coroutine hangs."""
    watchdog = WatchdogTimer(default_timeout_seconds=0.1)

    async def _hanging_task():
        await asyncio.sleep(1.0)
        return "finished"

    with pytest.raises(WatchdogTimeoutError) as exc_info:
        await watchdog.run_with_timeout(_hanging_task(), task_name="Test Hang")

    assert "Test Hang" in str(exc_info.value)
    assert exc_info.value.timeout_seconds == 0.1


@pytest.mark.asyncio
async def test_intake_deterministic_score_calculation():
    """Verify IntakeAnalyzer calculates weighted score strictly via Python code."""
    event_bus = EventBus()
    events_received = []

    async def _listener(event):
        events_received.append(event)

    event_bus.subscribe(_listener)

    mock_llm = MockLLMProvider()
    analyzer = IntakeAnalyzer(llm=mock_llm, event_bus=event_bus, threshold=3.5)

    result = await analyzer.analyze("Sample requirement")

    # Expected calculation:
    # 4.5*0.2 + 4.0*0.2 + 3.5*0.15 + 4.0*0.15 + 3.0*0.15 + 3.5*0.15
    # = 0.90 + 0.80 + 0.525 + 0.60 + 0.45 + 0.525 = 3.80
    assert result.weighted_score == 3.80
    assert result.verdict == IntakeVerdict.PASS

    # Verify GateEvaluatedEvent was published
    assert len(events_received) == 1
    gate_event = events_received[0]
    assert isinstance(gate_event, GateEvaluatedEvent)
    assert gate_event.passed is True
    assert gate_event.score == 3.80


def test_markdown_artifact_export():
    """Verify the generated markdown contains required sections."""
    result = IntakeAnalysisResult(
        topic="Demo Feature",
        dimensions=[
            DimensionScore(
                dimension_key="scope_context",
                dimension_name="Scope & Context",
                score=4.0,
                captured=["Test cap"],
                gaps=["Test gap"],
            )
        ],
        weighted_score=4.0,
        verdict=IntakeVerdict.PASS,
        follow_up_questions=[],
        next_steps=["Step 1"],
    )

    md = result.to_markdown()
    assert "# 📋 Báo Cáo Phân Tích Intake — Demo Feature" in md
    assert "Scope & Context" in md
    assert "✅ Test cap" in md
    assert "⚠️ Test gap" in md
