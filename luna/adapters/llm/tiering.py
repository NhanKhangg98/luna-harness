"""Model Tiering & Heterogeneous Agent Allocation Registry.

Addresses:
- Q-05: Sycophancy & Confirmation Bias (Reviewers MUST use independent or distinct models)
- A-07: Cost & Latency mismatch (Fast/Mini for Intake, Pro for Planning, Reasoning for Reviewer)
- S-03: Multi-LLM Diversity / Model Sovereignty
"""

import os
from enum import Enum
from typing import ClassVar

from .antigravity import AntigravityNativeProvider
from .base import BaseLLMProvider
from .gemini import GeminiProvider
from .openai_compatible import OpenAICompatibleProvider


class AgentRole(str, Enum):
    INTAKE = "intake"
    REVIEWER = "reviewer"
    PLANNING = "planning"
    PLANNING_REVIEWER = "planning_reviewer"
    BUILD = "build"
    BREAKER = "breaker"


class ModelTierRegistry:
    """Manages role-based model allocation and provider instantiation."""

    # Default Recommended Model Tier Matrix
    DEFAULT_TIERS: ClassVar[dict[str, dict[str, str]]] = {
        AgentRole.INTAKE.value: {
            "provider": "gemini",
            "model": "gemini-2.5-flash",
        },
        AgentRole.REVIEWER.value: {
            "provider": "gemini",
            "model": "gemini-1.5-pro",  # Higher-tier adversarial reasoning
        },
        AgentRole.PLANNING.value: {
            "provider": "gemini",
            "model": "gemini-2.5-pro",
        },
        AgentRole.PLANNING_REVIEWER.value: {
            "provider": "gemini",
            "model": "gemini-1.5-pro",  # Cross-tier architectural audit
        },
        AgentRole.BREAKER.value: {
            "provider": "gemini",
            "model": "gemini-1.5-pro",  # Deep adversarial QA reasoning
        },
    }

    @classmethod
    def get_provider_for_role(
        cls,
        role: AgentRole | str,
        default_llm: BaseLLMProvider | None = None,
    ) -> BaseLLMProvider:
        """Instantiates or routes the appropriate LLM provider for a specific agent role."""
        role_key = role.value if isinstance(role, AgentRole) else str(role).lower()
        role_upper = role_key.upper()

        # Check for role-specific environment overrides (e.g. LUNA_REVIEWER_MODEL, LUNA_REVIEWER_PROVIDER)
        env_provider = os.getenv(f"LUNA_{role_upper}_PROVIDER", "").lower()
        env_model = os.getenv(f"LUNA_{role_upper}_MODEL", "")
        env_base_url = os.getenv(f"LUNA_{role_upper}_BASE_URL", "")
        env_api_key = os.getenv(f"LUNA_{role_upper}_API_KEY", "")

        tier_default = cls.DEFAULT_TIERS.get(role_key, {"provider": "gemini", "model": "gemini-2.5-flash"})
        provider_type = env_provider or tier_default.get("provider", "gemini")
        model_name = env_model or tier_default.get("model", "gemini-2.5-flash")

        # 0. Fallback to default_llm if provided and no explicit environment provider override
        if default_llm is not None and not env_provider:
            return default_llm

        # 1. OpenAI-Compatible Route (DeepSeek R1, vLLM, Ollama, OpenAI)
        if provider_type in ("openai", "deepseek", "vllm", "ollama"):
            base_url = env_base_url
            if not base_url:
                if provider_type == "deepseek":
                    base_url = "https://api.deepseek.com/v1"
                elif provider_type == "ollama":
                    base_url = "http://localhost:11434/v1"
                elif provider_type == "vllm":
                    base_url = "http://localhost:8000/v1"
                else:
                    base_url = "https://api.openai.com/v1"

            api_key = env_api_key or os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY") or "dummy-key"
            return OpenAICompatibleProvider(
                api_key=api_key,
                model=model_name,
                base_url=base_url,
            )

        # 2. Antigravity Native Route
        if provider_type == "antigravity" or isinstance(default_llm, AntigravityNativeProvider):
            if isinstance(default_llm, AntigravityNativeProvider):
                return default_llm
            return AntigravityNativeProvider()

        # 3. Gemini Route with Role-Specific Model Tier
        gemini_api_key = env_api_key or os.getenv("GEMINI_API_KEY", "")
        return GeminiProvider(
            api_key=gemini_api_key,
            model=model_name,
        )
