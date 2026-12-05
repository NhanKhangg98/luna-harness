"""Luna_Settings: every environment variable Luna reads, declared once with type, default and description.

Requirement 19 (D25). Loaded once at the entry point (CLI, MCP) and passed down through constructors;
`luna.core` receives plain values and never imports this module (Import_Contract, 18.2).

Naming: a field is the lower-case environment variable name (`gemini_api_key` <-> `GEMINI_API_KEY`;
pydantic-settings matches names case-insensitively). A value passed to the constructor wins over the
process environment, so a test builds `LunaSettings(luna_storage_dir=tmp_path)` instead of patching the
environment (19.5).

Validation: a value is invalid exactly where Luna v0.3.0 already failed on it (a non-numeric or
non-positive watchdog timeout, an unknown sandbox mode, an unknown thinking level). Everything v0.3.0
accepted is still accepted. An empty variable counts as unset, as `luna mcp serve` already treated it.

Addresses Pain Points: O-05 (honest pre-flight), A-01 (one place to audit configuration).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SANDBOX_MODES = frozenset({"local", "local-hardened", "docker", "docker-sandbox"})
THINKING_LEVELS = frozenset({"low", "medium", "high", "xhigh"})
DEFAULT_STORAGE_DIR = Path(".luna/sessions")
DEFAULT_TICKETS_DIR = Path(".luna/tickets")
DEFAULT_REGISTRY_DIR = Path(".luna/registry")
DEFAULT_BRIDGE_FILE = Path(".luna/bridge.json")
DEFAULT_APPROVER_KEY_FILE = Path("~/.luna/keys/approver.key.json")

# Roles of `luna.adapters.llm.tiering.AgentRole`. Design D25 says "four roles"; the enum (and v0.3.0,
# which read `LUNA_BREAKER_*` for the breaker) has six, and criterion 19.6 needs every name v0.3.0 read.
ROLES = ("intake", "reviewer", "planning", "planning_reviewer", "build", "breaker")


class LunaSettings(BaseSettings):
    """Typed view of the process environment."""

    model_config = SettingsConfigDict(
        case_sensitive=False,
        env_ignore_empty=True,
        extra="ignore",
        frozen=True,
        str_strip_whitespace=True,
    )

    # --- Model providers -------------------------------------------------------------------------
    gemini_api_key: SecretStr | None = Field(None, description="Gemini API key (header x-goog-api-key).")
    gemini_model: str = Field("gemini-4-neon", description="Default Gemini model when none is passed.")
    gemini_thinking_level: str | None = Field(
        None, description="Gemini thinkingConfig level: low, medium, high or xhigh."
    )
    openai_api_key: SecretStr | None = Field(None, description="API key for OpenAI-compatible providers.")
    openai_model: str | None = Field(None, description="Model for OpenAI-compatible providers.")
    openai_base_url: str | None = Field(None, description="Base URL for OpenAI-compatible providers.")
    deepseek_api_key: SecretStr | None = Field(None, description="DeepSeek API key (fallback of OPENAI_API_KEY).")
    deepseek_model: str | None = Field(None, description="DeepSeek model (fallback of OPENAI_MODEL).")
    github_token: SecretStr | None = Field(None, description="GitHub token for the capability harvester.")
    luna_tier_profile: str = Field("paid", description="Model tier profile: paid, or free for Free Tier keys.")

    # --- Antigravity native bridge ---------------------------------------------------------------
    luna_bridge_file: Path = Field(DEFAULT_BRIDGE_FILE, description="Antigravity bridge file with the model reply.")
    luna_native_payload: str | None = Field(None, description="Structured reply passed inline to the native provider.")
    luna_native_response: str | None = Field(None, description="Plain-text reply passed inline to the native provider.")

    # --- Runtime ---------------------------------------------------------------------------------
    luna_watchdog_timeout: float = Field(
        300.0, gt=0, allow_inf_nan=False, description="Hard timeout in seconds of the WatchdogTimer; must be > 0."
    )
    luna_sandbox_mode: str = Field("local", description="Sandbox runtime: local or docker.")
    luna_docker_image: str = Field("python:3.12-slim", description="Container image of the docker sandbox.")

    # --- Storage ---------------------------------------------------------------------------------
    luna_storage_dir: Path = Field(DEFAULT_STORAGE_DIR, description="Directory of session files.")
    luna_tickets_dir: Path = Field(DEFAULT_TICKETS_DIR, description="Directory of CR and Bug ticket files.")
    luna_registry_dir: Path = Field(DEFAULT_REGISTRY_DIR, description="Directory of the private capability registry.")
    luna_kb_path: Path | None = Field(None, description="SQLite file of the knowledge base; default is under the workspace.")

    # --- Type-1 approval (Wave A, Requirements 2, 4, 7) -------------------------------------------
    luna_approver_key_file: Path = Field(
        DEFAULT_APPROVER_KEY_FILE, description="Encrypted signing key of the approver (outside the workspace)."
    )
    luna_approvers_file: Path | None = Field(
        None, description="Registered approver public keys; default `luna-approvers.json` at the workspace root."
    )
    luna_approver_key_fingerprint: str | None = Field(
        None, description="Comma-separated Key_Fingerprint values pinned for CI; empty disables the check."
    )
    luna_approval_token: str | None = Field(
        None, description="Presigned_Approval_Token (not a secret); `--approval-token` takes precedence."
    )
    luna_approver_passphrase: SecretStr | None = Field(
        None, description="Never accepted: presence is refused because the passphrase must be typed (2.15)."
    )
    luna_strict_tty_approval: bool = Field(
        False, description="Legacy switch, accepted but without effect since Requirement 2 (D6)."
    )

    # --- Per-role model overrides (LUNA_<ROLE>_PROVIDER, _MODEL, _THINKING_LEVEL, _BASE_URL, _API_KEY) --
    luna_intake_provider: str | None = Field(None, description="Provider for the intake role.")
    luna_intake_model: str | None = Field(None, description="Model for the intake role.")
    luna_intake_thinking_level: str | None = Field(None, description="Thinking level for the intake role.")
    luna_intake_base_url: str | None = Field(None, description="Base URL for the intake role.")
    luna_intake_api_key: SecretStr | None = Field(None, description="API key for the intake role.")

    luna_reviewer_provider: str | None = Field(None, description="Provider for the reviewer role.")
    luna_reviewer_model: str | None = Field(None, description="Model for the reviewer role.")
    luna_reviewer_thinking_level: str | None = Field(None, description="Thinking level for the reviewer role.")
    luna_reviewer_base_url: str | None = Field(None, description="Base URL for the reviewer role.")
    luna_reviewer_api_key: SecretStr | None = Field(None, description="API key for the reviewer role.")

    luna_planning_provider: str | None = Field(None, description="Provider for the planning role.")
    luna_planning_model: str | None = Field(None, description="Model for the planning role.")
    luna_planning_thinking_level: str | None = Field(None, description="Thinking level for the planning role.")
    luna_planning_base_url: str | None = Field(None, description="Base URL for the planning role.")
    luna_planning_api_key: SecretStr | None = Field(None, description="API key for the planning role.")

    luna_planning_reviewer_provider: str | None = Field(None, description="Provider for the planning-reviewer role.")
    luna_planning_reviewer_model: str | None = Field(None, description="Model for the planning-reviewer role.")
    luna_planning_reviewer_thinking_level: str | None = Field(
        None, description="Thinking level for the planning-reviewer role."
    )
    luna_planning_reviewer_base_url: str | None = Field(None, description="Base URL for the planning-reviewer role.")
    luna_planning_reviewer_api_key: SecretStr | None = Field(
        None, description="API key for the planning-reviewer role."
    )

    luna_build_provider: str | None = Field(None, description="Provider for the build role.")
    luna_build_model: str | None = Field(None, description="Model for the build role.")
    luna_build_thinking_level: str | None = Field(None, description="Thinking level for the build role.")
    luna_build_base_url: str | None = Field(None, description="Base URL for the build role.")
    luna_build_api_key: SecretStr | None = Field(None, description="API key for the build role.")

    luna_breaker_provider: str | None = Field(None, description="Provider for the breaker role.")
    luna_breaker_model: str | None = Field(None, description="Model for the breaker role.")
    luna_breaker_thinking_level: str | None = Field(None, description="Thinking level for the breaker role.")
    luna_breaker_base_url: str | None = Field(None, description="Base URL for the breaker role.")
    luna_breaker_api_key: SecretStr | None = Field(None, description="API key for the breaker role.")

    # --- Validators ------------------------------------------------------------------------------
    @field_validator("luna_strict_tty_approval", mode="before")
    @classmethod
    def _legacy_bool(cls, value: Any) -> Any:
        # v0.3.0 accepted only 1/true/yes and treated anything else as false; keep that.
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes")
        return value

    @field_validator("luna_tier_profile", "luna_sandbox_mode", mode="before")
    @classmethod
    def _lower(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("luna_sandbox_mode")
    @classmethod
    def _known_sandbox_mode(cls, value: str) -> str:
        if value not in SANDBOX_MODES:
            raise ValueError(f"unknown sandbox mode '{value}'; use 'local' or 'docker'")
        return value

    @field_validator("gemini_thinking_level", *(f"luna_{r}_thinking_level" for r in ROLES), mode="before")
    @classmethod
    def _lower_level(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("gemini_thinking_level", *(f"luna_{r}_thinking_level" for r in ROLES))
    @classmethod
    def _known_thinking_level(cls, value: str | None) -> str | None:
        if value is not None and value not in THINKING_LEVELS:
            raise ValueError(f"unknown thinking level '{value}'; use one of {', '.join(sorted(THINKING_LEVELS))}")
        return value

    @field_validator("*", mode="before")
    @classmethod
    def _strip_secret_text(cls, value: Any) -> Any:
        # `str_strip_whitespace` does not reach SecretStr, and API keys are pasted with a trailing newline.
        return value.strip() if isinstance(value, str) else value
