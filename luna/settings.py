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

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, get_args

from pydantic import Field, SecretStr, ValidationError, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SANDBOX_MODES = frozenset({"local", "local-hardened", "docker", "docker-sandbox"})
THINKING_LEVELS = frozenset({"low", "medium", "high", "xhigh"})
DEFAULT_STORAGE_DIR = Path(".luna/sessions")
DEFAULT_TICKETS_DIR = Path(".luna/tickets")
DEFAULT_REGISTRY_DIR = Path(".luna/registry")
DEFAULT_BRIDGE_FILE = Path(".luna/bridge.json")
DEFAULT_APPROVER_KEY_FILE = Path("~/.luna/keys/approver.key.json")
DEFAULT_APPROVERS_FILE_NAME = "luna-approvers.json"
DEFAULT_DOCKER_IMAGE = "python:3.12-slim"

# Names of the Wave A variables. Other modules import these constants instead of spelling the names,
# so the names are declared in this one module (tests/test_approval_env.py).
KEY_FILE_VAR = "LUNA_APPROVER_KEY_FILE"
APPROVERS_FILE_VAR = "LUNA_APPROVERS_FILE"
FINGERPRINT_PIN_VAR = "LUNA_APPROVER_KEY_FINGERPRINT"
APPROVAL_TOKEN_VAR = "LUNA_APPROVAL_TOKEN"
PASSPHRASE_VAR = "LUNA_APPROVER_PASSPHRASE"
STRICT_TTY_VAR = "LUNA_STRICT_TTY_APPROVAL"
APPROVALS_VARS = (KEY_FILE_VAR, APPROVERS_FILE_VAR, FINGERPRINT_PIN_VAR, APPROVAL_TOKEN_VAR)

# Roles of `luna.adapters.llm.tiering.AgentRole`. Design D25 says "four roles"; the enum (and v0.3.0,
# which read `LUNA_BREAKER_*` for the breaker) has six, and criterion 19.6 needs every name v0.3.0 read.
# Not `SecretStr` (a plain str is what the approval flow needs) but never printed: it is a signed credential.
MASKED_WHEN_SET = frozenset({"luna_approval_token"})

ROLES = ("intake", "reviewer", "planning", "planning_reviewer", "build", "breaker")


def approval_state_dir_for_storage(storage: Path) -> Path:
    """Derives the approval-state directory from a sessions storage path (BL-26 M3/M4).

    Uses `storage.parent` only when `storage` is a dedicated `<root>/sessions` folder not sitting
    directly under `.` or the OS shared temp directory; otherwise scopes under `storage / '.approval-state'`.
    """
    parent = storage.parent
    tmp_root = Path(tempfile.gettempdir()).resolve()
    if parent == Path(".") or parent.resolve() == tmp_root or storage.name != "sessions":
        return storage / ".approval-state"
    return parent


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
    gemini_api_key: SecretStr | None = Field(default=None, description="Gemini API key (header x-goog-api-key).")
    gemini_model: str = Field(default="gemini-4-neon", description="Default Gemini model when none is passed.")
    gemini_thinking_level: str | None = Field(
        default=None, description="Gemini thinkingConfig level: low, medium, high or xhigh."
    )
    openai_api_key: SecretStr | None = Field(default=None, description="API key for OpenAI-compatible providers.")
    openai_model: str | None = Field(default=None, description="Model for OpenAI-compatible providers.")
    openai_base_url: str | None = Field(default=None, description="Base URL for OpenAI-compatible providers.")
    deepseek_api_key: SecretStr | None = Field(default=None, description="DeepSeek API key (fallback of OPENAI_API_KEY).")
    deepseek_model: str | None = Field(default=None, description="DeepSeek model (fallback of OPENAI_MODEL).")
    github_token: SecretStr | None = Field(default=None, description="GitHub token for the capability harvester.")
    luna_tier_profile: str = Field(default="paid", description="Model tier profile: paid, or free for Free Tier keys.")

    # --- Antigravity native bridge ---------------------------------------------------------------
    luna_bridge_file: Path = Field(default=DEFAULT_BRIDGE_FILE, description="Antigravity bridge file with the model reply.")
    luna_native_payload: str | None = Field(default=None, description="Structured reply passed inline to the native provider.")
    luna_native_response: str | None = Field(default=None, description="Plain-text reply passed inline to the native provider.")

    # --- Runtime ---------------------------------------------------------------------------------
    luna_watchdog_timeout: float = Field(
        default=300.0, gt=0, allow_inf_nan=False, description="Hard timeout in seconds of the WatchdogTimer; must be > 0."
    )
    luna_sandbox_mode: str = Field(default="local", description="Sandbox runtime: local or docker.")
    luna_docker_image: str = Field(default=DEFAULT_DOCKER_IMAGE, description="Container image of the docker sandbox.")

    # --- Storage ---------------------------------------------------------------------------------
    luna_storage_dir: Path = Field(default=DEFAULT_STORAGE_DIR, description="Directory of session files.")
    luna_tickets_dir: Path = Field(default=DEFAULT_TICKETS_DIR, description="Directory of CR and Bug ticket files.")
    luna_registry_dir: Path = Field(default=DEFAULT_REGISTRY_DIR, description="Directory of the private capability registry.")
    luna_kb_path: Path | None = Field(default=None, description="SQLite file of the knowledge base; default is under the workspace.")

    # --- Type-1 approval (Wave A, Requirements 2, 4, 7) -------------------------------------------
    luna_approver_key_file: Path = Field(
        default=DEFAULT_APPROVER_KEY_FILE, description="Encrypted signing key of the approver (outside the workspace)."
    )
    luna_approvers_file: Path | None = Field(
        default=None, description="Registered approver public keys; default `luna-approvers.json` at the workspace root."
    )
    luna_approver_key_fingerprint: str | None = Field(
        default=None, description="Comma-separated Key_Fingerprint values pinned for CI; empty disables the check."
    )
    luna_approval_token: str | None = Field(
        default=None, description="Presigned_Approval_Token (not a secret); `--approval-token` takes precedence."
    )
    luna_approver_passphrase: SecretStr | None = Field(
        default=None, description="Never accepted: presence is refused because the passphrase must be typed (2.15)."
    )
    luna_strict_tty_approval: bool = Field(
        default=False, description="Legacy switch, accepted but without effect since Requirement 2 (D6)."
    )

    # --- Per-role model overrides (LUNA_<ROLE>_PROVIDER, _MODEL, _THINKING_LEVEL, _BASE_URL, _API_KEY) --
    luna_intake_provider: str | None = Field(default=None, description="Provider for the intake role.")
    luna_intake_model: str | None = Field(default=None, description="Model for the intake role.")
    luna_intake_thinking_level: str | None = Field(default=None, description="Thinking level for the intake role.")
    luna_intake_base_url: str | None = Field(default=None, description="Base URL for the intake role.")
    luna_intake_api_key: SecretStr | None = Field(default=None, description="API key for the intake role.")

    luna_reviewer_provider: str | None = Field(default=None, description="Provider for the reviewer role.")
    luna_reviewer_model: str | None = Field(default=None, description="Model for the reviewer role.")
    luna_reviewer_thinking_level: str | None = Field(default=None, description="Thinking level for the reviewer role.")
    luna_reviewer_base_url: str | None = Field(default=None, description="Base URL for the reviewer role.")
    luna_reviewer_api_key: SecretStr | None = Field(default=None, description="API key for the reviewer role.")

    luna_planning_provider: str | None = Field(default=None, description="Provider for the planning role.")
    luna_planning_model: str | None = Field(default=None, description="Model for the planning role.")
    luna_planning_thinking_level: str | None = Field(default=None, description="Thinking level for the planning role.")
    luna_planning_base_url: str | None = Field(default=None, description="Base URL for the planning role.")
    luna_planning_api_key: SecretStr | None = Field(default=None, description="API key for the planning role.")

    luna_planning_reviewer_provider: str | None = Field(default=None, description="Provider for the planning-reviewer role.")
    luna_planning_reviewer_model: str | None = Field(default=None, description="Model for the planning-reviewer role.")
    luna_planning_reviewer_thinking_level: str | None = Field(
        default=None, description="Thinking level for the planning-reviewer role."
    )
    luna_planning_reviewer_base_url: str | None = Field(default=None, description="Base URL for the planning-reviewer role.")
    luna_planning_reviewer_api_key: SecretStr | None = Field(
        default=None, description="API key for the planning-reviewer role."
    )

    luna_build_provider: str | None = Field(default=None, description="Provider for the build role.")
    luna_build_model: str | None = Field(default=None, description="Model for the build role.")
    luna_build_thinking_level: str | None = Field(default=None, description="Thinking level for the build role.")
    luna_build_base_url: str | None = Field(default=None, description="Base URL for the build role.")
    luna_build_api_key: SecretStr | None = Field(default=None, description="API key for the build role.")

    luna_breaker_provider: str | None = Field(default=None, description="Provider for the breaker role.")
    luna_breaker_model: str | None = Field(default=None, description="Model for the breaker role.")
    luna_breaker_thinking_level: str | None = Field(default=None, description="Thinking level for the breaker role.")
    luna_breaker_base_url: str | None = Field(default=None, description="Base URL for the breaker role.")
    luna_breaker_api_key: SecretStr | None = Field(default=None, description="API key for the breaker role.")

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
    def _strip_secret_text(cls, value: Any, info: ValidationInfo) -> Any:
        # `str_strip_whitespace` does not reach SecretStr, and API keys are pasted with a trailing newline.
        # The passphrase is left as typed: a whitespace-only value must still count as present (2.15).
        if info.field_name == "luna_approver_passphrase":
            return value
        return value.strip() if isinstance(value, str) else value

    # --- Accessors used by adapters (they receive plain values; luna.core never sees this class) ----
    def role_override(self, role: str) -> RoleOverride:
        """The `LUNA_<ROLE>_*` overrides of one role; empty for a role that is not declared."""
        key = role.strip().lower()
        if key not in ROLES:
            return RoleOverride()
        return RoleOverride(
            provider=(getattr(self, f"luna_{key}_provider") or "").lower(),
            model=getattr(self, f"luna_{key}_model") or "",
            thinking_level=getattr(self, f"luna_{key}_thinking_level") or "",
            base_url=getattr(self, f"luna_{key}_base_url") or "",
            api_key=reveal(getattr(self, f"luna_{key}_api_key")),
        )

    def describe(self) -> list[SettingLine]:
        """Every setting as (environment variable, display value, where it came from). Secrets are masked."""
        lines: list[SettingLine] = []
        for name, field in type(self).model_fields.items():
            value = getattr(self, name)
            masked = SecretStr in get_args(field.annotation) or name in MASKED_WHEN_SET
            if value is None:
                shown = "(not set)"
            elif masked:
                shown = "(set, masked)"
            else:
                shown = str(value)
            lines.append(SettingLine(name.upper(), shown, name in self.model_fields_set, masked, field.description or ""))
        return lines

    def approver_key_file(self) -> Path:
        """Encrypted signing key location (D2). Outside the workspace by default."""
        return self.luna_approver_key_file.expanduser()

    def approvers_file(self, workspace: Path | None = None) -> Path:
        """Registered public keys (`luna-approvers.json`), committed at the workspace root (D2)."""
        if self.luna_approvers_file is not None:
            return self.luna_approvers_file.expanduser()
        return (workspace or Path.cwd()) / DEFAULT_APPROVERS_FILE_NAME

    def approval_state_dir(self, workspace: Path | None = None) -> Path:
        """Directory holding local approval state (`used-nonces.json`, `approvers-registry.sha256`).

        Anchors under `workspace / '.luna'` when a workspace is given without an explicit
        `LUNA_STORAGE_DIR` override; otherwise derives from `luna_storage_dir` via
        `approval_state_dir_for_storage` (BL-26 M3/M4).
        """
        if workspace is not None and (
            "luna_storage_dir" not in self.model_fields_set or self.luna_storage_dir == DEFAULT_STORAGE_DIR
        ):
            return Path(workspace) / ".luna"
        return approval_state_dir_for_storage(self.luna_storage_dir)

    def pinned_fingerprints(self) -> frozenset[str]:
        """Key_Fingerprint values pinned in the CI environment (D7). Comma separated."""
        return parse_pinned_fingerprints(self.luna_approver_key_fingerprint)

    def approval_token(self) -> str | None:
        """Presigned_Approval_Token passed through the environment (not a secret, D4)."""
        return (self.luna_approval_token or "").strip() or None

    def strict_tty_env_set(self) -> bool:
        """Legacy switch, still accepted but without effect since Requirement 2 (D6)."""
        return self.luna_strict_tty_approval

    def passphrase_env_present(self) -> bool:
        """True when someone tried to hand the passphrase over through the environment (2.15)."""
        return self.luna_approver_passphrase is not None


@dataclass(frozen=True)
class SettingLine:
    """One row of `LunaSettings.describe()`. `shown` never contains a secret."""

    name: str
    shown: str
    explicit: bool
    masked: bool
    description: str


@dataclass(frozen=True)
class RoleOverride:
    """Per-role model override read from `LUNA_<ROLE>_*`; every field is empty when unset."""

    provider: str = ""
    model: str = ""
    thinking_level: str = ""
    base_url: str = ""
    api_key: str = ""


def describe_validation_error(err: ValidationError) -> list[tuple[str, str]]:
    """(environment variable, reason) for each invalid value. Never includes the value itself (it may be a secret)."""
    described: list[tuple[str, str]] = []
    for item in err.errors():
        location = item.get("loc") or ()
        name = str(location[0]).upper() if location else "LUNA_SETTINGS"
        reason = str(item.get("msg", "invalid value")).removeprefix("Value error, ")
        described.append((name, reason))
    return described


def reveal(secret: SecretStr | None) -> str:
    """The text of an optional secret; empty when it is unset."""
    return secret.get_secret_value() if secret is not None else ""


def parse_pinned_fingerprints(raw: str | None) -> frozenset[str]:
    return frozenset(part.strip() for part in (raw or "").split(",") if part.strip())

#: Variables a live run cannot work without; an offline demo needs none. `luna init` lists the missing ones (27.2).
REQUIRED_FOR_LIVE = ("GEMINI_API_KEY",)

#: Not written to the `.env` template: refused by design (passphrase) or legacy without effect (strict TTY).
_TEMPLATE_SKIPPED = frozenset({PASSPHRASE_VAR, STRICT_TTY_VAR})


def missing_required(settings: LunaSettings) -> list[str]:
    """Names from `REQUIRED_FOR_LIVE` that the settings do not have a value for."""
    shown = {line.name: line.shown for line in settings.describe()}
    return [name for name in REQUIRED_FOR_LIVE if shown.get(name, "(not set)") == "(not set)"]


def render_env_template() -> str:
    """The `.env` that `luna init` writes: every setting with its description, built from the declared fields.

    Only declared defaults are written, never the current environment, so the text holds no secret. Required
    variables are active lines with an empty value; the rest are commented out. The per-role variables
    (`LUNA_<ROLE>_*`) are summarised in one comment.
    """
    role_prefixes = tuple(f"LUNA_{role.upper()}_" for role in ROLES)
    lines = [
        "# LUNA-HARNESS environment, written by `luna init`. Every variable is declared in luna/settings.py.",
        "# An empty value counts as unset. Never commit this file.",
        "",
    ]
    for name, field in LunaSettings.model_fields.items():
        env_name = name.upper()
        if env_name in _TEMPLATE_SKIPPED or env_name.startswith(role_prefixes):
            continue
        default = field.default
        if default is None:
            text = ""
        elif isinstance(default, Path):
            text = default.as_posix()
        else:
            text = str(default).lower() if isinstance(default, bool) else str(default)
        lines.append(f"# {field.description or env_name}")
        lines.append(f"{env_name}={text}" if env_name in REQUIRED_FOR_LIVE else f"# {env_name}={text}")
    roles = ", ".join(ROLES)
    lines += [
        "",
        f"# Per-role model overrides, ROLE one of: {roles}",
        "# LUNA_<ROLE>_PROVIDER, LUNA_<ROLE>_MODEL, LUNA_<ROLE>_THINKING_LEVEL, LUNA_<ROLE>_BASE_URL, LUNA_<ROLE>_API_KEY",
        "",
    ]
    return "\n".join(lines)
