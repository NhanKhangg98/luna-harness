"""Model Tiering & Heterogeneous Agent Allocation Registry.

Addresses:
- Q-05: Sycophancy & Confirmation Bias (Reviewers MUST use independent or distinct models)
- A-07: Cost & Latency mismatch (Fast/Mini for Intake, Pro for Planning, Reasoning for Reviewer)
- S-03: Multi-LLM Diversity / Model Sovereignty
"""

from enum import Enum
from typing import ClassVar

from luna.core.model_diversity import classify_model_diversity
from luna.core.ports.llm import BaseLLMProvider
from luna.settings import LunaSettings, reveal
from luna.settings_context import current as current_settings

from .antigravity import AntigravityNativeProvider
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
    """Manages role-based model allocation and provider instantiation (W2-02 / C4).

    Supports two Gemini 4 profiles via `LUNA_TIER_PROFILE`:
    - `paid` (default): Cross-tier Gemini 4 elemental matrix (Hydrogen / Neon / Argon / Carbon)
      so Producer and Adversarial Reviewer use distinct tiers.
    - `free`: Uses `gemini-4-hydrogen` (Free Tier compatible) with transparent
      `same_model_self_review` disclosure via `classify_model_diversity()`.
    """

    # Paid / Production Gemini 4 Elemental Tier Matrix
    DEFAULT_TIERS: ClassVar[dict[str, dict[str, str]]] = {
        AgentRole.INTAKE.value: {
            "provider": "gemini",
            "model": "gemini-4-hydrogen",
            "thinking_level": "low",
        },
        AgentRole.REVIEWER.value: {
            "provider": "gemini",
            "model": "gemini-4-neon",
            "thinking_level": "medium",
        },
        AgentRole.PLANNING.value: {
            "provider": "gemini",
            "model": "gemini-4-neon",
            "thinking_level": "medium",
        },
        AgentRole.PLANNING_REVIEWER.value: {
            "provider": "gemini",
            "model": "gemini-4-carbon",
            "thinking_level": "high",
        },
        AgentRole.BREAKER.value: {
            "provider": "gemini",
            "model": "gemini-4-argon",
            "thinking_level": "medium",
        },
        AgentRole.BUILD.value: {
            "provider": "gemini",
            "model": "gemini-4-neon",
            "thinking_level": "medium",
        },
    }

    # Free-Tier Compatible Gemini 4 Profile (LUNA_TIER_PROFILE=free)
    FREE_TIERS: ClassVar[dict[str, dict[str, str]]] = {
        AgentRole.INTAKE.value: {
            "provider": "gemini",
            "model": "gemini-4-hydrogen",
            "thinking_level": "low",
        },
        AgentRole.REVIEWER.value: {
            "provider": "gemini",
            "model": "gemini-4-hydrogen",
            "thinking_level": "medium",
        },
        AgentRole.PLANNING.value: {
            "provider": "gemini",
            "model": "gemini-4-hydrogen",
            "thinking_level": "medium",
        },
        AgentRole.PLANNING_REVIEWER.value: {
            "provider": "gemini",
            "model": "gemini-4-hydrogen",
            "thinking_level": "high",
        },
        AgentRole.BREAKER.value: {
            "provider": "gemini",
            "model": "gemini-4-hydrogen",
            "thinking_level": "medium",
        },
        AgentRole.BUILD.value: {
            "provider": "gemini",
            "model": "gemini-4-hydrogen",
            "thinking_level": "medium",
        },
    }

    @classmethod
    def get_active_tiers(
        cls, profile: str | None = None, settings: LunaSettings | None = None
    ) -> dict[str, dict[str, str]]:
        raw_profile = profile or (settings or current_settings()).luna_tier_profile
        selected = raw_profile.strip().lower()
        return cls.FREE_TIERS if selected == "free" else cls.DEFAULT_TIERS

    @classmethod
    def get_provider_for_role(
        cls,
        role: AgentRole | str,
        default_llm: BaseLLMProvider | None = None,
        profile: str | None = None,
        settings: LunaSettings | None = None,
    ) -> BaseLLMProvider:
        """Instantiates or routes the appropriate LLM provider for a specific agent role.

        Overrides (`LUNA_<ROLE>_*`) and keys come from `settings`; without it the process environment is read once here.
        """
        settings = settings or current_settings()
        role_key = role.value if isinstance(role, AgentRole) else str(role).lower()

        override = settings.role_override(role_key)
        env_provider = override.provider
        env_model = override.model
        env_thinking = override.thinking_level
        env_base_url = override.base_url
        env_api_key = override.api_key

        active_tiers = cls.get_active_tiers(profile=profile, settings=settings)
        tier_default = active_tiers.get(
            role_key,
            {"provider": "gemini", "model": "gemini-4-hydrogen", "thinking_level": "low"},
        )
        provider_type = env_provider or tier_default.get("provider", "gemini")
        model_name = env_model or tier_default.get("model", "gemini-4-hydrogen")
        thinking_level = env_thinking or tier_default.get("thinking_level")

        # 0. Preserve non-Gemini custom/mock/native default_llm when no explicit env provider override
        if default_llm is not None and not env_provider and not isinstance(default_llm, GeminiProvider):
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

            api_key = env_api_key or reveal(settings.deepseek_api_key) or reveal(settings.openai_api_key) or "dummy-key"
            return OpenAICompatibleProvider(
                api_key=api_key,
                model=model_name,
                base_url=base_url,
            )

        # 2. Antigravity Native Route
        if provider_type == "antigravity":
            if isinstance(default_llm, AntigravityNativeProvider):
                return default_llm
            return AntigravityNativeProvider(settings=settings)

        # 3. Gemini Route with Role-Specific Gemini 4 Tier (never flattened by default_llm!)
        inherited_key = default_llm.api_key if isinstance(default_llm, GeminiProvider) else ""
        inherited_base = default_llm.base_url if isinstance(default_llm, GeminiProvider) else "https://generativelanguage.googleapis.com/v1beta"
        inherited_dlp = default_llm.dlp if isinstance(default_llm, GeminiProvider) else None
        gemini_api_key = env_api_key or inherited_key or reveal(settings.gemini_api_key)

        return GeminiProvider(
            api_key=gemini_api_key,
            model=model_name,
            base_url=inherited_base,
            dlp=inherited_dlp,
            thinking_level=thinking_level,
        )

    @classmethod
    def pipeline_providers(
        cls,
        default_llm: BaseLLMProvider | None = None,
        profile: str | None = None,
        settings: LunaSettings | None = None,
    ) -> dict[str, BaseLLMProvider]:
        """Role providers for `DeliveryManager`, resolved at the composition root (Requirement 18.3).

        Same resolution `DeliveryManager.__init__` did before Wave C: one
        `get_provider_for_role(role, default_llm=default_llm)` call per pipeline role. The keys
        are the `DeliveryManager` keyword arguments.
        """
        settings = settings or current_settings()
        return {
            role_arg: cls.get_provider_for_role(role, default_llm=default_llm, profile=profile, settings=settings)
            for role_arg, role in (
                ("intake_llm", AgentRole.INTAKE),
                ("reviewer_llm", AgentRole.REVIEWER),
                ("planning_llm", AgentRole.PLANNING),
                ("planning_reviewer_llm", AgentRole.PLANNING_REVIEWER),
            )
        }

    @staticmethod
    def classify_model_diversity(
        producer_llm: BaseLLMProvider,
        reviewer_llm: BaseLLMProvider,
    ) -> dict[str, object]:
        """Delegates to `luna.core.model_diversity.classify_model_diversity` (kept for callers)."""
        return classify_model_diversity(producer_llm, reviewer_llm)
