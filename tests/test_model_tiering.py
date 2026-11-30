"""Unit tests for Model Tiering and OpenAI-Compatible Provider Adapter."""

import os
from unittest.mock import patch

from luna.adapters.llm.antigravity import AntigravityNativeProvider
from luna.adapters.llm.gemini import GeminiProvider
from luna.adapters.llm.openai_compatible import OpenAICompatibleProvider
from luna.adapters.llm.tiering import AgentRole, ModelTierRegistry
from luna.agents.delivery_manager import DeliveryManager


def test_openai_compatible_provider_init():
    """Verifies default parameters and custom base_url formatting."""
    provider = OpenAICompatibleProvider(
        api_key="test-key",
        model="deepseek-reasoner",
        base_url="https://api.deepseek.com/v1/",
    )
    assert provider.api_key == "test-key"
    assert provider.model == "deepseek-reasoner"
    assert provider.base_url == "https://api.deepseek.com/v1"


def test_model_tier_registry_defaults():
    """Verifies that default roles receive their designated tiered models."""
    intake_llm = ModelTierRegistry.get_provider_for_role(AgentRole.INTAKE)
    assert isinstance(intake_llm, GeminiProvider)
    assert intake_llm.model == "gemini-2.5-flash"

    reviewer_llm = ModelTierRegistry.get_provider_for_role(AgentRole.REVIEWER)
    assert isinstance(reviewer_llm, GeminiProvider)
    assert reviewer_llm.model == "gemini-1.5-pro"

    planning_llm = ModelTierRegistry.get_provider_for_role(AgentRole.PLANNING)
    assert isinstance(planning_llm, GeminiProvider)
    assert planning_llm.model == "gemini-2.5-pro"


def test_model_tier_registry_env_override():
    """Verifies that role-specific env vars route to OpenAI/DeepSeek providers."""
    env = {
        "LUNA_REVIEWER_PROVIDER": "deepseek",
        "LUNA_REVIEWER_MODEL": "deepseek-reasoner",
        "LUNA_REVIEWER_API_KEY": "sk-deepseek-test",
    }
    with patch.dict(os.environ, env):
        reviewer_llm = ModelTierRegistry.get_provider_for_role(AgentRole.REVIEWER)
        assert isinstance(reviewer_llm, OpenAICompatibleProvider)
        assert reviewer_llm.model == "deepseek-reasoner"
        assert reviewer_llm.base_url == "https://api.deepseek.com/v1"
        assert reviewer_llm.api_key == "sk-deepseek-test"


def test_model_tier_registry_antigravity_inheritance():
    """Verifies that Antigravity native provider is properly inherited when passed."""
    ag_provider = AntigravityNativeProvider()
    resolved_llm = ModelTierRegistry.get_provider_for_role(AgentRole.INTAKE, default_llm=ag_provider)
    assert isinstance(resolved_llm, AntigravityNativeProvider)


def test_delivery_manager_heterogeneous_agents():
    """Verifies DeliveryManager initializes distinct heterogeneous subagent LLMs."""
    custom_reviewer = OpenAICompatibleProvider(
        api_key="mock-key",
        model="deepseek-r1",
        base_url="https://api.deepseek.com/v1",
    )
    dm = DeliveryManager(reviewer_llm=custom_reviewer)

    # Subagents must have their distinct, independent LLMs
    assert dm.reviewer_agent.llm == custom_reviewer
    assert dm.reviewer_agent.llm.model == "deepseek-r1"
    assert dm.intake_agent.llm.model == "gemini-2.5-flash"
    assert dm.planning_agent.llm.model == "gemini-2.5-pro"
