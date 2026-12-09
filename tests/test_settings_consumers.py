"""Task 24.2: every consumer of an environment variable now gets it through Luna_Settings, with the v0.3.0 result."""

import asyncio
import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from luna.adapters.llm.antigravity import AntigravityNativeProvider
from luna.adapters.llm.gemini import GeminiProvider
from luna.adapters.llm.openai_compatible import OpenAICompatibleProvider
from luna.adapters.llm.tiering import AgentRole, ModelTierRegistry
from luna.adapters.mcp.server import LunaMCPService
from luna.capability.harvester.github_harvester import GitHubHarvester
from luna.capability.registry.store import CapabilityRegistry
from luna.execution.lifecycle.runtime import (
    DockerSandboxRuntime,
    HardenedLocalRuntime,
    resolve_sandbox_runtime,
)

ALL_VARS = (
    "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_THINKING_LEVEL", "OPENAI_API_KEY", "OPENAI_MODEL",
    "OPENAI_BASE_URL", "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "GITHUB_TOKEN", "LUNA_BRIDGE_FILE",
    "LUNA_NATIVE_PAYLOAD", "LUNA_NATIVE_RESPONSE", "LUNA_DOCKER_IMAGE", "LUNA_SANDBOX_MODE", "LUNA_KB_PATH",
    "LUNA_REGISTRY_DIR", "LUNA_STORAGE_DIR", "LUNA_TICKETS_DIR", "LUNA_TIER_PROFILE", "LUNA_WATCHDOG_TIMEOUT",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ALL_VARS:
        monkeypatch.delenv(name, raising=False)


# ---- model providers ---------------------------------------------------------------------------
def test_gemini_provider_defaults_and_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    plain = GeminiProvider()
    assert (plain.api_key, plain.model, plain.thinking_level) == ("", "gemini-4-neon", None)
    monkeypatch.setenv("GEMINI_API_KEY", "key-env")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-argon")
    monkeypatch.setenv("GEMINI_THINKING_LEVEL", "HIGH")
    env = GeminiProvider()
    assert (env.api_key, env.model, env.thinking_level) == ("key-env", "gemini-4-argon", "high")
    explicit = GeminiProvider(api_key="k", model="m", thinking_level="low")
    assert (explicit.api_key, explicit.model, explicit.thinking_level) == ("k", "m", "low")


def test_gemini_provider_rejects_invalid_explicit_thinking_level() -> None:
    with pytest.raises(ValueError, match="Invalid thinking_level"):
        GeminiProvider(api_key="k", model="m", thinking_level="ultra")


def test_openai_provider_defaults_and_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    plain = OpenAICompatibleProvider()
    assert (plain.api_key, plain.model, plain.base_url) == ("dummy-local-key", "gpt-4o-mini", "https://api.openai.com/v1")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "ds-key")
    monkeypatch.setenv("DEEPSEEK_MODEL", "ds-model")
    deepseek = OpenAICompatibleProvider()
    assert (deepseek.api_key, deepseek.model) == ("ds-key", "ds-model")
    monkeypatch.setenv("OPENAI_API_KEY", "oa-key")
    monkeypatch.setenv("OPENAI_MODEL", "oa-model")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:9/v1/")
    openai = OpenAICompatibleProvider()
    assert (openai.api_key, openai.model, openai.base_url) == ("oa-key", "oa-model", "http://localhost:9/v1")


def test_antigravity_provider_reads_bridge_and_payload_at_call_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Reply(BaseModel):
        text: str

    monkeypatch.setenv("LUNA_BRIDGE_FILE", str(tmp_path / "nope.json"))
    provider = AntigravityNativeProvider()
    assert provider.bridge_file == tmp_path / "nope.json"
    # set after construction, as the CLI tests and IDE agents do
    monkeypatch.setenv("LUNA_NATIVE_PAYLOAD", json.dumps({"text": "hi"}))
    assert asyncio.run(provider.generate_structured("p", Reply)).text == "hi"
    monkeypatch.setenv("LUNA_NATIVE_RESPONSE", "plain reply")
    assert asyncio.run(provider.generate("p")) == "plain reply"


def test_tier_registry_reads_profile_role_overrides_and_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ModelTierRegistry.get_active_tiers() is ModelTierRegistry.DEFAULT_TIERS
    monkeypatch.setenv("LUNA_TIER_PROFILE", "FREE")
    assert ModelTierRegistry.get_active_tiers() is ModelTierRegistry.FREE_TIERS
    assert ModelTierRegistry.get_active_tiers(profile="paid") is ModelTierRegistry.DEFAULT_TIERS

    monkeypatch.setenv("LUNA_REVIEWER_PROVIDER", "Ollama")
    monkeypatch.setenv("LUNA_REVIEWER_MODEL", "llama")
    monkeypatch.setenv("LUNA_REVIEWER_API_KEY", "role-key")
    reviewer = ModelTierRegistry.get_provider_for_role(AgentRole.REVIEWER)
    assert isinstance(reviewer, OpenAICompatibleProvider)
    assert (reviewer.model, reviewer.api_key, reviewer.base_url) == ("llama", "role-key", "http://localhost:11434/v1")

    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    intake = ModelTierRegistry.get_provider_for_role(AgentRole.INTAKE)
    assert isinstance(intake, GeminiProvider) and intake.api_key == "gem-key"


def test_tier_registry_openai_route_prefers_deepseek_then_openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUNA_PLANNING_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "oa")
    assert ModelTierRegistry.get_provider_for_role(AgentRole.PLANNING).api_key == "oa"  # type: ignore[attr-defined]
    monkeypatch.setenv("DEEPSEEK_API_KEY", "ds")
    assert ModelTierRegistry.get_provider_for_role(AgentRole.PLANNING).api_key == "ds"  # type: ignore[attr-defined]


# ---- execution, capability, MCP ---------------------------------------------------------------------
def test_sandbox_mode_and_docker_image_follow_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(resolve_sandbox_runtime(), HardenedLocalRuntime)
    monkeypatch.setenv("LUNA_SANDBOX_MODE", "docker")
    monkeypatch.setenv("LUNA_DOCKER_IMAGE", "img:custom")
    runtime = resolve_sandbox_runtime()
    assert isinstance(runtime, DockerSandboxRuntime) and runtime.image == "img:custom"
    # an explicit argument still wins over the environment
    assert isinstance(resolve_sandbox_runtime("local"), HardenedLocalRuntime)
    with pytest.raises(ValueError, match="Unknown LUNA_SANDBOX_MODE"):
        resolve_sandbox_runtime("kubernetes")
    assert DockerSandboxRuntime().image == "python:3.12-slim"
    assert DockerSandboxRuntime(image="x:y").image == "x:y"


def test_registry_and_harvester_follow_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert CapabilityRegistry().root_dir == (tmp_path / ".luna" / "registry").resolve()
    monkeypatch.setenv("LUNA_REGISTRY_DIR", str(tmp_path / "reg"))
    assert CapabilityRegistry().root_dir == (tmp_path / "reg").resolve()
    assert GitHubHarvester().github_token == ""
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-env")
    assert GitHubHarvester().github_token == "ghp-env"
    assert GitHubHarvester(github_token="explicit").github_token == "explicit"


def test_kb_path_follows_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from luna.adapters.cli.kb_commands import _resolve_kb_path

    assert _resolve_kb_path(tmp_path) == tmp_path.resolve() / ".luna" / "kb" / "kb.sqlite"
    monkeypatch.setenv("LUNA_KB_PATH", str(tmp_path / "custom.sqlite"))
    assert _resolve_kb_path(tmp_path) == tmp_path / "custom.sqlite"


def test_mcp_directories_follow_the_environment_only_when_it_is_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    default = LunaMCPService(workspace_root=tmp_path)
    assert default.session_storage.storage_dir == tmp_path.resolve() / ".luna" / "sessions"
    assert default.ticket_storage.tickets_dir == tmp_path.resolve() / ".luna" / "tickets"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "s-env"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "t-env"))
    configured = LunaMCPService(workspace_root=tmp_path)
    assert configured.session_storage.storage_dir == tmp_path / "s-env"
    assert configured.ticket_storage.tickets_dir == tmp_path / "t-env"
    explicit = LunaMCPService(workspace_root=tmp_path, sessions_dir=tmp_path / "x")
    assert explicit.session_storage.storage_dir == tmp_path / "x"
