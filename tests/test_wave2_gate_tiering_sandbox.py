"""Wave 2 Negative & Adversarial Verification Suite (Strict Gate, Gemini 4 Tiering, Sandbox).

Covers:
- C3 (W2-01): 1-dimension score 5.0 gaming, empty captured capping, duplicate/unknown keys, async EventBus delivery & bounded history
- C4 (W2-02): Base GeminiProvider does NOT flatten Gemini 4 role tiers, paid vs free tier profiles, thinkingConfig payload, transparent model_diversity
- C5/H9 (W2-03): HardenedLocalRuntime strips host secrets from env, DockerSandboxRuntime fails closed when Docker unavailable
"""

import os
from unittest.mock import patch

import pytest

from luna.adapters.llm.gemini import GeminiProvider
from luna.adapters.llm.openai_compatible import OpenAICompatibleProvider
from luna.adapters.llm.tiering import AgentRole, ModelTierRegistry
from luna.core.events import BaseEvent, EventBus, EventType, GateEvaluatedEvent
from luna.execution.lifecycle.runtime import (
    DockerSandboxRuntime,
    build_sanitized_env,
    resolve_sandbox_runtime,
)
from luna.execution.models import ServiceConfig
from luna.phases.b0_intake.analyzer import IntakeAnalyzer
from luna.phases.b0_intake.models import DimensionScore, IntakeAnalysisResult, IntakeVerdict

# ==========================================
# W2-01: Strict 6-Dimension Intake Gate & EventBus
# ==========================================

def test_c3_intake_gate_blocks_single_dim_and_empty_captured():
    """Reproduces Tech Lead Probe #3: 1 dimension score 5.0 with empty captured must FAIL."""
    analyzer = IntakeAnalyzer(event_bus=EventBus(), threshold=3.5)
    gaming = IntakeAnalysisResult(
        topic="Gaming Payload",
        dimensions=[
            DimensionScore(
                dimension_key="scope_context",
                dimension_name="Scope & Context",
                score=5.0,
                captured=[],
                gaps=["Missing everything"],
            )
        ],
        weighted_score=5.0,
        verdict=IntakeVerdict.PASS,
    )

    evaluated = analyzer.evaluate_verdict_sync(gaming, session_id="probe-c3")
    # 1 valid dim capped to 2.0 (0.40) + 5 missing dims penalized at 1.0 (0.80) = 1.20
    assert evaluated.weighted_score == 1.2
    assert evaluated.verdict == IntakeVerdict.FAIL


def test_c3_intake_gate_ignores_duplicate_and_unknown_dimension_keys():
    """Duplicate or fabricated dimension keys must not inflate weighted score."""
    analyzer = IntakeAnalyzer(event_bus=EventBus(), threshold=3.5)
    payload = IntakeAnalysisResult(
        topic="Duplicate Keys",
        dimensions=[
            DimensionScore(dimension_key="scope_context", dimension_name="S1", score=4.0, captured=["Goal"], gaps=[]),
            DimensionScore(dimension_key="scope_context", dimension_name="S1 dup", score=5.0, captured=["Dup"], gaps=[]),
            DimensionScore(dimension_key="fake_dim", dimension_name="Fake", score=5.0, captured=["Fake"], gaps=[]),
        ],
        weighted_score=5.0,
        verdict=IntakeVerdict.PASS,
    )

    evaluated = analyzer.evaluate_verdict_sync(payload, session_id="probe-dup")
    assert evaluated.weighted_score == 1.6
    assert evaluated.verdict == IntakeVerdict.FAIL


@pytest.mark.asyncio
async def test_w2_async_evaluate_verdict_delivers_to_async_subscriber_and_isolates_faults():
    """Async evaluate_verdict must deliver GateEvaluatedEvent to async subscribers without crashing on faulty listeners."""
    bus = EventBus(max_history=3)
    received = []

    def _broken_listener(_event):
        raise KeyError("Broken subscriber must be isolated")

    async def _async_listener(event):
        received.append(event)

    bus.subscribe(_broken_listener)
    bus.subscribe(_async_listener)

    analyzer = IntakeAnalyzer(event_bus=bus, threshold=3.5)
    sample = IntakeAnalysisResult(
        topic="Async Event Test",
        dimensions=[
            DimensionScore(dimension_key="scope_context", dimension_name="S", score=4.0, captured=["A"], gaps=[]),
            DimensionScore(dimension_key="business_flow", dimension_name="B", score=4.0, captured=["A"], gaps=[]),
            DimensionScore(dimension_key="data_validation", dimension_name="D", score=4.0, captured=["A"], gaps=[]),
            DimensionScore(dimension_key="integration_api", dimension_name="I", score=4.0, captured=["A"], gaps=[]),
            DimensionScore(dimension_key="security_nfr", dimension_name="N", score=4.0, captured=["A"], gaps=[]),
            DimensionScore(dimension_key="ui_behavior", dimension_name="U", score=4.0, captured=["A"], gaps=[]),
        ],
    )

    res = await analyzer.evaluate_verdict(sample, session_id="async-01")
    assert res.verdict == IntakeVerdict.PASS
    assert len(received) == 1
    assert isinstance(received[0], GateEvaluatedEvent)

    # Verify bounded history cap (max_history=3)
    for i in range(5):
        await bus.publish(BaseEvent(session_id="async-01", event_type=EventType.TASK_STARTED, payload={"i": i}))
    assert len(bus.history) == 3


# ==========================================
# W2-02: Gemini 4 Tiering (paid/free) & thinkingConfig
# ==========================================

def test_c4_default_gemini_provider_does_not_flatten_gemini4_tiers():
    """Passing a base GeminiProvider to DeliveryManager must still preserve distinct Gemini 4 tiers per role."""
    with patch.dict(os.environ, {"LUNA_TIER_PROFILE": "paid"}, clear=False):
        base_gemini = GeminiProvider(api_key="test-key-123", model="gemini-4-neon")
        # cũ → mới (task 23.3): cũ DeliveryManager(llm=base_gemini) tự chia tier; mới việc chia tier nằm ở
        # điểm khởi tạo của CLI (_make_delivery_manager), nên test đi qua đúng điểm đó.
        from luna.cli import _make_delivery_manager

        dm = _make_delivery_manager(base_gemini)

        assert dm.intake_llm.model == "gemini-4-hydrogen"
        assert dm.reviewer_llm.model == "gemini-4-neon"
        assert dm.planning_llm.model == "gemini-4-neon"
        assert dm.planning_reviewer_llm.model == "gemini-4-carbon"
        assert ModelTierRegistry.get_provider_for_role(AgentRole.BREAKER, default_llm=base_gemini).model == "gemini-4-argon"

        div = ModelTierRegistry.classify_model_diversity(dm.intake_llm, dm.reviewer_llm)
        assert div["diversity_level"] == "same_family_cross_tier"
        assert div["is_same_model"] is False


def test_w2_free_tier_profile_and_diversity_disclosure():
    """Free tier profile routes to gemini-4-hydrogen and transparently discloses same_model_self_review."""
    with patch.dict(os.environ, {"LUNA_TIER_PROFILE": "free"}, clear=False):
        intake_llm = ModelTierRegistry.get_provider_for_role(AgentRole.INTAKE)
        reviewer_llm = ModelTierRegistry.get_provider_for_role(AgentRole.REVIEWER)
        assert intake_llm.model == "gemini-4-hydrogen"
        assert reviewer_llm.model == "gemini-4-hydrogen"
        assert intake_llm.thinking_level == "low"
        assert reviewer_llm.thinking_level == "medium"

        div = ModelTierRegistry.classify_model_diversity(intake_llm, reviewer_llm)
        assert div["diversity_level"] == "same_model_self_review"
        assert div["is_same_model"] is True
        assert "Q-05" in str(div["warning"])

        other = OpenAICompatibleProvider(api_key="k", model="deepseek-r1", base_url="https://api.deepseek.com/v1")
        cross = ModelTierRegistry.classify_model_diversity(intake_llm, other)
        assert cross["diversity_level"] == "cross_vendor"


def test_w2_gemini_thinking_config_validation():
    """GeminiProvider builds uppercase thinkingConfig and rejects invalid thinking levels."""
    p = GeminiProvider(api_key="k", model="gemini-4-hydrogen", thinking_level="low")
    cfg = p._build_generation_config(temperature=0.1, max_tokens=256)
    assert cfg["thinkingConfig"] == {"thinkingLevel": "LOW"}

    with pytest.raises(ValueError, match="Invalid thinking_level"):
        GeminiProvider(api_key="k", thinking_level="ultra-invalid")


# ==========================================
# W2-03: BaseSandboxRuntime Local & Docker Adapters
# ==========================================

def test_c5_hardened_local_env_strips_host_secrets():
    """Target services must never inherit host API keys, tokens, or secrets."""
    with patch.dict(
        os.environ,
        {
            "GEMINI_API_KEY": "AIzaSySecretHostKey123456789012345678901",
            "GITHUB_TOKEN": "ghp_123456789012345678901234567890123456",
            "OPENAI_API_KEY": "sk-secret1234567890123456789012345",
            "CUSTOM_APP_SECRET": "top-secret",
        },
    ):
        env = build_sanitized_env(port=9001, host="127.0.0.1")
        assert "GEMINI_API_KEY" not in env
        assert "GITHUB_TOKEN" not in env
        assert "OPENAI_API_KEY" not in env
        assert "CUSTOM_APP_SECRET" not in env
        assert env["PORT"] == "9001"
        assert env["HOST"] == "127.0.0.1"


def test_c5_docker_sandbox_fails_closed_when_unavailable():
    """DockerSandboxRuntime must refuse to downgrade to host when Docker daemon is unavailable."""
    runtime = DockerSandboxRuntime()
    with (
        patch.object(DockerSandboxRuntime, "is_docker_available", return_value=False),
        pytest.raises(RuntimeError, match="fail-closed"),
    ):
        runtime.start(ServiceConfig(entrypoint="app.py"))

    with pytest.raises(ValueError, match="Unknown LUNA_SANDBOX_MODE"):
        resolve_sandbox_runtime("invalid-mode")
