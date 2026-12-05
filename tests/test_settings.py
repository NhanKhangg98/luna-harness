"""Requirement 19: Luna_Settings declares every environment variable Luna reads."""

import ast
import os
from pathlib import Path
from typing import get_args

import pytest
from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings

import luna
from luna import settings_context
from luna.adapters.llm.gemini import GeminiProvider
from luna.adapters.llm.tiering import AgentRole, ModelTierRegistry
from luna.settings import ROLES, SANDBOX_MODES, THINKING_LEVELS, LunaSettings

# Names Luna v0.3.0 read (`git archive 9ed70d2`, AST scan of os.getenv / os.environ in luna/).
# Fixed on purpose: this table is the contract, not a copy computed from the code under test.
V030_STATIC_NAMES = {
    "GEMINI_API_KEY": "key-1",
    "GEMINI_MODEL": "gemini-x",
    "GEMINI_THINKING_LEVEL": "high",
    "OPENAI_API_KEY": "key-2",
    "OPENAI_MODEL": "gpt-x",
    "OPENAI_BASE_URL": "http://localhost:1/v1",
    "DEEPSEEK_API_KEY": "key-3",
    "DEEPSEEK_MODEL": "ds-x",
    "GITHUB_TOKEN": "ghp-x",
    "LUNA_BRIDGE_FILE": "bridge-x.json",
    "LUNA_NATIVE_PAYLOAD": '{"a": 1}',
    "LUNA_NATIVE_RESPONSE": "reply",
    "LUNA_DOCKER_IMAGE": "img:x",
    "LUNA_SANDBOX_MODE": "docker",
    "LUNA_KB_PATH": "kb-x.sqlite",
    "LUNA_REGISTRY_DIR": "reg-x",
    "LUNA_STORAGE_DIR": "sess-x",
    "LUNA_TICKETS_DIR": "tick-x",
    "LUNA_TIER_PROFILE": "free",
    "LUNA_WATCHDOG_TIMEOUT": "12.5",
    "LUNA_STRICT_TTY_APPROVAL": "yes",
}
# v0.3.0 built these as f"LUNA_{role.upper()}_{suffix}" for any `AgentRole`.
V030_ROLE_SUFFIXES = ("PROVIDER", "MODEL", "THINKING_LEVEL", "BASE_URL", "API_KEY")
V030_ROLES = ("intake", "reviewer", "planning", "planning_reviewer", "build", "breaker")
# Added in Wave A (Requirements 2, 4, 7).
WAVE_A_NAMES = {
    "LUNA_APPROVER_KEY_FILE": "approver.key.json",
    "LUNA_APPROVERS_FILE": "approvers.json",
    "LUNA_APPROVER_KEY_FINGERPRINT": "aa:bb",
    "LUNA_APPROVAL_TOKEN": "token-x",
    "LUNA_APPROVER_PASSPHRASE": "pass-x",
}


def _role_names() -> dict[str, str]:
    sample = {
        "PROVIDER": "deepseek",
        "MODEL": "m-x",
        "THINKING_LEVEL": "low",
        "BASE_URL": "http://localhost:2/v1",
        "API_KEY": "role-key",
    }
    return {
        f"LUNA_{role.upper()}_{suffix}": sample[suffix] for role in V030_ROLES for suffix in V030_ROLE_SUFFIXES
    }


ALL_NAMES = {**V030_STATIC_NAMES, **_role_names(), **WAVE_A_NAMES}


def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ALL_NAMES:
        monkeypatch.delenv(name, raising=False)


def _value(settings: LunaSettings, env_name: str) -> object:
    value = getattr(settings, env_name.lower())
    return value.get_secret_value() if isinstance(value, SecretStr) else value


@pytest.mark.parametrize("env_name", sorted(ALL_NAMES))
def test_accepts_every_env_name_read_by_v030(env_name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _clean_env(monkeypatch)
    baseline = LunaSettings()
    monkeypatch.setenv(env_name, ALL_NAMES[env_name])
    loaded = LunaSettings()
    assert env_name.lower() in LunaSettings.model_fields, f"{env_name} is not declared"
    assert _value(loaded, env_name) != _value(baseline, env_name), f"{env_name} was read but changed nothing"


def test_role_names_cover_every_agent_role() -> None:
    assert set(V030_ROLES) == {role.value for role in AgentRole}
    assert tuple(ROLES) == V030_ROLES


def test_every_field_has_type_default_and_description() -> None:
    for name, field in LunaSettings.model_fields.items():
        assert field.annotation is not None, name
        assert not field.is_required(), f"{name} has no default"
        assert field.description and field.description.strip(), f"{name} has no description"


def test_declared_fields_are_exactly_the_known_names() -> None:
    assert set(LunaSettings.model_fields) == {n.lower() for n in ALL_NAMES}


def test_settings_class_uses_pydantic_settings() -> None:
    assert issubclass(LunaSettings, BaseSettings)
    assert LunaSettings.__module__ == "luna.settings"


def test_defaults_match_v030(monkeypatch: pytest.MonkeyPatch) -> None:
    _clean_env(monkeypatch)
    s = LunaSettings()
    assert s.gemini_model == "gemini-4-neon"
    assert s.luna_tier_profile == "paid"
    assert s.luna_sandbox_mode == "local"
    assert s.luna_docker_image == "python:3.12-slim"
    assert s.luna_watchdog_timeout == 300.0
    assert s.luna_storage_dir.as_posix() == ".luna/sessions"
    assert s.luna_tickets_dir.as_posix() == ".luna/tickets"
    assert s.luna_registry_dir.as_posix() == ".luna/registry"
    assert s.luna_bridge_file.as_posix() == ".luna/bridge.json"
    assert s.luna_strict_tty_approval is False
    assert s.gemini_api_key is None


def test_constructor_value_wins_over_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUNA_SANDBOX_MODE", "docker")
    assert LunaSettings(luna_sandbox_mode="local").luna_sandbox_mode == "local"


def test_empty_variable_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUNA_STORAGE_DIR", "")
    monkeypatch.setenv("GEMINI_API_KEY", "   ")
    s = LunaSettings()
    assert s.luna_storage_dir.as_posix() == ".luna/sessions"
    assert s.gemini_api_key is None or s.gemini_api_key.get_secret_value() == ""


def test_secret_text_is_stripped_and_not_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "  AIza-secret-value\n")
    s = LunaSettings()
    assert s.gemini_api_key is not None
    assert s.gemini_api_key.get_secret_value() == "AIza-secret-value"
    assert "AIza-secret-value" not in repr(s)
    assert "AIza-secret-value" not in str(s.model_dump())


@pytest.mark.parametrize(
    ("env_name", "bad"),
    [
        ("LUNA_WATCHDOG_TIMEOUT", "abc"),
        ("LUNA_WATCHDOG_TIMEOUT", "0"),
        ("LUNA_WATCHDOG_TIMEOUT", "-5"),
        ("LUNA_WATCHDOG_TIMEOUT", "nan"),
        ("LUNA_SANDBOX_MODE", "kubernetes"),
        ("GEMINI_THINKING_LEVEL", "ultra"),
        ("LUNA_REVIEWER_THINKING_LEVEL", "ultra"),
    ],
)
def test_values_v030_rejected_are_rejected(env_name: str, bad: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _clean_env(monkeypatch)
    monkeypatch.setenv(env_name, bad)
    with pytest.raises(ValidationError) as info:
        LunaSettings()
    assert env_name.lower() in str(info.value).lower()


@pytest.mark.parametrize(
    ("env_name", "good", "field", "expected"),
    [
        ("LUNA_SANDBOX_MODE", " Docker-Sandbox ", "luna_sandbox_mode", "docker-sandbox"),
        ("LUNA_TIER_PROFILE", "FREE", "luna_tier_profile", "free"),
        ("LUNA_TIER_PROFILE", "anything-else", "luna_tier_profile", "anything-else"),
        ("GEMINI_THINKING_LEVEL", "HIGH", "gemini_thinking_level", "high"),
        ("LUNA_STRICT_TTY_APPROVAL", "TRUE", "luna_strict_tty_approval", True),
        ("LUNA_STRICT_TTY_APPROVAL", "maybe", "luna_strict_tty_approval", False),
        ("LUNA_STRICT_TTY_APPROVAL", "0", "luna_strict_tty_approval", False),
    ],
)
def test_values_v030_accepted_are_still_accepted(
    env_name: str, good: str, field: str, expected: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clean_env(monkeypatch)
    monkeypatch.setenv(env_name, good)
    assert getattr(LunaSettings(), field) == expected


def test_value_sets_match_the_adapters() -> None:
    assert frozenset(THINKING_LEVELS) == GeminiProvider.VALID_THINKING_LEVELS
    assert {"local", "docker"} <= SANDBOX_MODES


# ---- 19.2 / task 24.2: the environment is read in Luna_Settings and in the sandbox child env only ----
LUNA_PACKAGE = Path(luna.__file__).parent
SANDBOX_CHILD_ENV_FUNCTION = ("execution/lifecycle/runtime.py", "build_sanitized_env")
_ENV_NAMES = {"environ", "getenv", "putenv", "unsetenv", "environb"}


def _environment_accesses(tree: ast.AST) -> list[tuple[int, str]]:
    """(line, enclosing function) of every use of os.environ / os.getenv / os.putenv / os.unsetenv."""
    found: list[tuple[int, str]] = []

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            function = node.name
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "os"
            and node.attr in _ENV_NAMES
        ):
            found.append((node.lineno, function))
        if isinstance(node, ast.ImportFrom) and node.module == "os":
            found.extend((node.lineno, function) for alias in node.names if alias.name in _ENV_NAMES)
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree, "<module>")
    return found


def test_env_is_read_only_in_settings_and_sandbox_child_env() -> None:
    offenders: list[str] = []
    seen_in_sandbox: list[str] = []
    for path in sorted(LUNA_PACKAGE.rglob("*.py")):
        rel = path.relative_to(LUNA_PACKAGE).as_posix()
        if rel == "settings.py":
            continue
        for line, function in _environment_accesses(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if (rel, function) == SANDBOX_CHILD_ENV_FUNCTION:
                seen_in_sandbox.append(f"{rel}:{line}")
            else:
                offenders.append(f"{rel}:{line} in {function}()")
    assert offenders == []
    # The one allowed exception must still exist, or this test is guarding nothing.
    assert seen_in_sandbox, "the sandbox child-env allowlist no longer reads os.environ"


def test_environment_scan_detects_each_access_form() -> None:
    sample = ast.parse(
        "import os\nfrom os import getenv\n"
        "def f():\n    a = os.getenv('X')\n    b = os.environ['Y']\n    c = os.environ.get('Z')\n"
    )
    assert [fn for _, fn in _environment_accesses(sample)] == ["<module>", "f", "f", "f"]


def test_core_storage_defaults_equal_the_settings_defaults() -> None:
    from luna.core.persistence import DEFAULT_STORAGE_DIR
    from luna.core.tickets import DEFAULT_TICKETS_DIR
    from luna.settings import DEFAULT_STORAGE_DIR as SETTINGS_STORAGE
    from luna.settings import DEFAULT_TICKETS_DIR as SETTINGS_TICKETS

    assert DEFAULT_STORAGE_DIR == SETTINGS_STORAGE
    assert DEFAULT_TICKETS_DIR == SETTINGS_TICKETS


def test_core_stores_do_not_read_the_environment(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from luna.core.persistence import SessionStorage
    from luna.core.tickets import TicketStorage

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "from-env-sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "from-env-tickets"))
    assert SessionStorage().storage_dir.as_posix() == ".luna/sessions"
    assert TicketStorage().tickets_dir.as_posix() == ".luna/tickets"
    assert not (tmp_path / "from-env-sessions").exists()


def test_settings_directories_reach_the_stores(tmp_path) -> None:
    from luna.settings_context import session_storage, ticket_storage

    settings = LunaSettings(luna_storage_dir=tmp_path / "s", luna_tickets_dir=tmp_path / "t")
    assert session_storage(settings).storage_dir == tmp_path / "s"
    assert ticket_storage(settings).tickets_dir == tmp_path / "t"


# ---- 19.3 / task 24.3: invalid configuration stops the CLI before the command runs ---------------------
def _valid_intake_payload(path: Path) -> Path:
    import json

    dims = ["scope_context", "business_flow", "data_validation", "integration_api", "security_nfr", "ui_behavior"]
    payload = {
        "topic": "cfg",
        "dimensions": [
            {"dimension_key": k, "dimension_name": k, "score": 4.2, "captured": ["c"], "gaps": []} for k in dims
        ],
        "weighted_score": 1.0,
        "verdict": "FAIL",
        "follow_up_questions": [],
        "next_steps": [],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


# name -> (argv builder, creates storage when it runs)
def _commands(tmp_path: Path) -> dict[str, tuple[list[str], bool]]:
    return {
        "run": (["run", "Demo VietQR", "--offline-demo", "--session-id", "cfg-run"], True),
        "intake": (["intake", "Xay API thanh toan", "--offline-demo", "--session-id", "cfg-intake"], True),
        "evaluate": (["evaluate", str(_valid_intake_payload(tmp_path / "p.json")), "--session-id", "cfg-eval"], True),
        "doctor": (["doctor"], True),
        "version": (["version"], False),
    }


_INVALID_VALUES = [
    ("LUNA_WATCHDOG_TIMEOUT", "abc", "valid number"),
    ("LUNA_WATCHDOG_TIMEOUT", "0", "greater than 0"),
    ("LUNA_WATCHDOG_TIMEOUT", "-5", "greater than 0"),
    ("LUNA_SANDBOX_MODE", "kubernetes", "unknown sandbox mode"),
    ("GEMINI_THINKING_LEVEL", "ultra", "unknown thinking level"),
    ("LUNA_REVIEWER_THINKING_LEVEL", "ultra", "unknown thinking level"),
]


@pytest.mark.parametrize("command", ["run", "intake", "evaluate", "doctor", "version"])
@pytest.mark.parametrize(("env_name", "bad", "reason"), _INVALID_VALUES)
def test_invalid_config_prints_variable_and_reason_and_exits_before_command(
    command: str, env_name: str, bad: str, reason: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from luna.cli import app

    sessions, tickets = tmp_path / "sessions", tmp_path / "tickets"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tickets))
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-secret-must-not-print-0123456789")
    argv, creates_storage = _commands(tmp_path)[command]

    # control: the same command with a valid configuration does run (and creates its storage)
    ok = CliRunner().invoke(app, argv)
    assert "Cấu hình không hợp lệ" not in ok.output, ok.output
    assert ok.exit_code in (0, 2), ok.output
    assert sessions.exists() is creates_storage
    for leftover in (sessions, tickets, tmp_path / ".luna"):
        if leftover.exists():
            import shutil

            shutil.rmtree(leftover)

    monkeypatch.setenv(env_name, bad)
    res = CliRunner().invoke(app, argv)
    assert res.exit_code == 1, res.output
    assert env_name in res.output
    assert reason in res.output.lower()
    assert "AIza-secret-must-not-print" not in res.output
    # nothing ran: no storage directory, no workspace folder
    assert not sessions.exists()
    assert not tickets.exists()
    assert not (tmp_path / ".luna").exists()


def test_every_invalid_variable_is_listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from luna.cli import app

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_WATCHDOG_TIMEOUT", "abc")
    monkeypatch.setenv("LUNA_SANDBOX_MODE", "kubernetes")
    res = CliRunner().invoke(app, ["version"])
    assert res.exit_code == 1
    assert "LUNA_WATCHDOG_TIMEOUT" in res.output and "LUNA_SANDBOX_MODE" in res.output


def test_settings_are_active_during_a_command_and_released_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typer.testing import CliRunner

    from luna import settings_context
    from luna.cli import app

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "first"))
    assert CliRunner().invoke(app, ["doctor"]).exit_code == 0
    assert settings_context._active is None
    # a second invocation with a different environment must not see the first one's settings
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "second"))
    assert CliRunner().invoke(app, ["doctor"]).exit_code == 0
    assert (tmp_path / "second").exists()


def test_describe_validation_error_never_includes_the_value() -> None:
    from luna.settings import describe_validation_error

    with pytest.raises(ValidationError) as info:
        LunaSettings(luna_watchdog_timeout="very-secret-looking-text")
    described = describe_validation_error(info.value)
    assert [name for name, _ in described] == ["LUNA_WATCHDOG_TIMEOUT"]
    assert "very-secret-looking-text" not in str(described)


def test_help_still_works_with_a_valid_configuration() -> None:
    from typer.testing import CliRunner

    from luna.cli import app

    res = CliRunner().invoke(app, ["--help"])
    assert res.exit_code == 0
    assert "LUNA-HARNESS" in res.output


# ---- 19.4 / task 24.4: `luna doctor` lists the settings and masks the secrets ---------------------------
# Distinct, recognisable values: the test looks for them in the output.
_SECRET_ENV = {
    "GEMINI_API_KEY": "AIza-SECRET-gemini-0123456789abcdefghij",
    "OPENAI_API_KEY": "sk-SECRET-openai-0123456789",
    "DEEPSEEK_API_KEY": "sk-SECRET-deepseek-0123456789",
    "GITHUB_TOKEN": "ghp_SECRET_github_0123456789",
    "LUNA_REVIEWER_API_KEY": "SECRET-reviewer-0123456789",
    "LUNA_APPROVER_PASSPHRASE": "SECRET passphrase 0123456789",
    "LUNA_APPROVAL_TOKEN": "luna-appr-v1.SECRET-token-0123456789",
}


def _doctor_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: dict[str, str] | None = None) -> str:
    from typer.testing import CliRunner

    from luna.cli import app

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    for name in ALL_NAMES:
        if name != "LUNA_STORAGE_DIR":
            monkeypatch.delenv(name, raising=False)
    for name, value in {**(extra or {})}.items():
        monkeypatch.setenv(name, value)
    res = CliRunner().invoke(app, ["doctor"])
    assert res.exit_code == 0, res.output
    return res.output


def test_doctor_lists_settings_with_secrets_masked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    output = _doctor_output(tmp_path, monkeypatch, _SECRET_ENV)
    for name, value in _SECRET_ENV.items():
        assert name in output, f"{name} is not listed"
        assert value not in output, f"the value of {name} was printed"
        # no fragment of a secret either, apart from the 4+4 characters the Gemini line has always shown
        assert value[8:30] not in output
    assert "(set, masked)" in output


def test_doctor_lists_every_settings_field(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    output = _doctor_output(tmp_path, monkeypatch)
    missing = [name.upper() for name in LunaSettings.model_fields if name.upper() not in output]
    assert missing == []


def test_doctor_shows_non_secret_values_and_where_they_come_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = _doctor_output(tmp_path, monkeypatch, {"LUNA_DOCKER_IMAGE": "img:from-env"})
    flat = " ".join(output.split())
    assert "LUNA_DOCKER_IMAGE = img:from-env (đặt)" in flat
    assert "LUNA_TIER_PROFILE = paid (mặc định)" in flat
    assert "GEMINI_API_KEY = (not set) (mặc định)" in flat


def test_describe_masks_exactly_the_secret_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ALL_NAMES:
        monkeypatch.delenv(name, raising=False)
    settings = LunaSettings(
        gemini_api_key="s1", luna_intake_api_key="s2", luna_approver_passphrase="s3", luna_approval_token="s4",
        luna_docker_image="plain",
    )
    lines = {line.name: line for line in settings.describe()}
    assert len(lines) == len(LunaSettings.model_fields)
    secret_fields = {n.upper() for n, f in LunaSettings.model_fields.items() if SecretStr in get_args(f.annotation)}
    assert {n for n, line in lines.items() if line.masked} == secret_fields | {"LUNA_APPROVAL_TOKEN"}
    for name in ("GEMINI_API_KEY", "LUNA_INTAKE_API_KEY", "LUNA_APPROVER_PASSPHRASE", "LUNA_APPROVAL_TOKEN"):
        assert lines[name].shown == "(set, masked)"
    assert lines["LUNA_DOCKER_IMAGE"].shown == "plain" and lines["LUNA_DOCKER_IMAGE"].explicit
    assert lines["LUNA_TIER_PROFILE"].explicit is False
    assert all(line.description for line in lines.values())
    assert "s1" not in str([line.shown for line in lines.values()])


def test_every_secret_looking_field_is_declared_as_a_secret() -> None:
    """A new `*_api_key` / `*_token` / `*_passphrase` field must be a SecretStr (or be masked on purpose)."""
    from luna.settings import MASKED_WHEN_SET

    for name, field in LunaSettings.model_fields.items():
        if name.endswith(("_api_key", "_token", "_passphrase")):
            assert SecretStr in get_args(field.annotation) or name in MASKED_WHEN_SET, name


# ---- 19.5 / task 24.5: an injected LunaSettings wins over the process environment -----------------------
def _env(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for name in ALL_NAMES:
        monkeypatch.delenv(name, raising=False)
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def _observe_session_dir(settings: LunaSettings | None) -> object:
    from luna.settings_context import session_storage

    return session_storage(settings).storage_dir


def _observe_ticket_dir(settings: LunaSettings | None) -> object:
    from luna.settings_context import ticket_storage

    return ticket_storage(settings).tickets_dir


def _observe_gemini(settings: LunaSettings | None) -> object:
    p = GeminiProvider(settings=settings)
    return (p.api_key, p.model, p.thinking_level)


def _observe_openai(settings: LunaSettings | None) -> object:
    from luna.adapters.llm.openai_compatible import OpenAICompatibleProvider

    p = OpenAICompatibleProvider(settings=settings)
    return (p.api_key, p.model, p.base_url)


def _observe_native_bridge(settings: LunaSettings | None) -> object:
    from luna.adapters.llm.antigravity import AntigravityNativeProvider

    return AntigravityNativeProvider(settings=settings).bridge_file.as_posix()


def _observe_role_provider(settings: LunaSettings | None) -> object:
    p = ModelTierRegistry.get_provider_for_role(AgentRole.REVIEWER, settings=settings)
    return (type(p).__name__, getattr(p, "model", None))


def _observe_watchdog(settings: LunaSettings | None) -> object:
    from luna.settings_context import watchdog

    return watchdog(settings).default_timeout_seconds


def _observe_pinned_fingerprints(settings: LunaSettings | None) -> object:
    from luna.adapters.approval import wiring

    return sorted(wiring.make_guard(None, settings).pinned_fingerprints)


def _observe_approval_token(settings: LunaSettings | None) -> object:
    from luna.adapters.approval import wiring

    return wiring.token_from_option_or_env(None, settings)


def _observe_approver_paths(settings: LunaSettings | None) -> object:
    from luna.adapters.approval.signing_key import SigningKeyApprover

    class _NoReader:
        def read_secret(self, prompt: str) -> str:  # pragma: no cover - never called
            raise AssertionError

    a = SigningKeyApprover(secret_reader=_NoReader(), settings=settings)  # type: ignore[arg-type]
    return (a.key_file.name, a.approvers_file.name, a._passphrase_env_present())


def _observe_sandbox(settings: LunaSettings | None) -> object:
    from luna.execution.lifecycle.runtime import resolve_sandbox_runtime

    runtime = resolve_sandbox_runtime(settings=settings)
    return (runtime.mode_name, getattr(runtime, "image", None))


def _observe_registry(settings: LunaSettings | None) -> object:
    from luna.capability.registry.store import CapabilityRegistry

    return CapabilityRegistry(settings=settings).root_dir.name


def _observe_github_token(settings: LunaSettings | None) -> object:
    from luna.capability.harvester.github_harvester import GitHubHarvester

    return GitHubHarvester(settings=settings).github_token


def _observe_mcp_dirs(settings: LunaSettings | None) -> object:
    from luna.adapters.mcp.server import LunaMCPService

    s = LunaMCPService(workspace_root=Path.cwd(), settings=settings)
    return (s.session_storage.storage_dir.name, s.ticket_storage.tickets_dir.name)


# (id, observe, environment, injected settings kwargs, expected from the environment, expected from the injection)
_INJECTION_CASES = [
    ("session_storage", _observe_session_dir, {"LUNA_STORAGE_DIR": "env-sess"}, {"luna_storage_dir": "inj-sess"},
     Path("env-sess"), Path("inj-sess")),
    ("ticket_storage", _observe_ticket_dir, {"LUNA_TICKETS_DIR": "env-tick"}, {"luna_tickets_dir": "inj-tick"},
     Path("env-tick"), Path("inj-tick")),
    ("gemini_provider", _observe_gemini,
     {"GEMINI_API_KEY": "env-key", "GEMINI_MODEL": "env-model", "GEMINI_THINKING_LEVEL": "low"},
     {"gemini_api_key": "inj-key", "gemini_model": "inj-model", "gemini_thinking_level": "high"},
     ("env-key", "env-model", "low"), ("inj-key", "inj-model", "high")),
    ("openai_provider", _observe_openai,
     {"OPENAI_API_KEY": "env-key", "OPENAI_MODEL": "env-model", "OPENAI_BASE_URL": "http://env/v1"},
     {"openai_api_key": "inj-key", "openai_model": "inj-model", "openai_base_url": "http://inj/v1"},
     ("env-key", "env-model", "http://env/v1"), ("inj-key", "inj-model", "http://inj/v1")),
    ("antigravity_bridge", _observe_native_bridge, {"LUNA_BRIDGE_FILE": "env.json"}, {"luna_bridge_file": "inj.json"},
     "env.json", "inj.json"),
    ("role_provider", _observe_role_provider,
     {"LUNA_REVIEWER_PROVIDER": "ollama", "LUNA_REVIEWER_MODEL": "env-llm"},
     {"luna_reviewer_provider": "vllm", "luna_reviewer_model": "inj-llm"},
     ("OpenAICompatibleProvider", "env-llm"), ("OpenAICompatibleProvider", "inj-llm")),
    ("watchdog_timer", _observe_watchdog, {"LUNA_WATCHDOG_TIMEOUT": "5"}, {"luna_watchdog_timeout": 42}, 5.0, 42.0),
    ("approval_guard_pins", _observe_pinned_fingerprints,
     {"LUNA_APPROVER_KEY_FINGERPRINT": "SHA256:env"}, {"luna_approver_key_fingerprint": "SHA256:inj"},
     ["SHA256:env"], ["SHA256:inj"]),
    ("approval_token", _observe_approval_token, {"LUNA_APPROVAL_TOKEN": "env-token"}, {"luna_approval_token": "inj-token"},
     "env-token", "inj-token"),
    ("signing_key_approver", _observe_approver_paths,
     {"LUNA_APPROVER_KEY_FILE": "env.key", "LUNA_APPROVERS_FILE": "env.json"},
     {"luna_approver_key_file": "inj.key", "luna_approvers_file": "inj.json"},
     ("env.key", "env.json", False), ("inj.key", "inj.json", False)),
    ("sandbox_runtime", _observe_sandbox,
     {"LUNA_SANDBOX_MODE": "docker", "LUNA_DOCKER_IMAGE": "env:img"}, {"luna_sandbox_mode": "local"},
     ("docker-sandbox", "env:img"), ("local-hardened", None)),
    ("capability_registry", _observe_registry, {"LUNA_REGISTRY_DIR": "env-reg"}, {"luna_registry_dir": "inj-reg"},
     "env-reg", "inj-reg"),
    ("github_harvester", _observe_github_token, {"GITHUB_TOKEN": "env-gh"}, {"github_token": "inj-gh"}, "env-gh", "inj-gh"),
    ("mcp_service", _observe_mcp_dirs, {"LUNA_STORAGE_DIR": "env-s", "LUNA_TICKETS_DIR": "env-t"},
     {"luna_storage_dir": "inj-s", "luna_tickets_dir": "inj-t"}, ("env-s", "env-t"), ("inj-s", "inj-t")),
]


@pytest.mark.parametrize(
    ("observe", "environment", "injected", "from_env", "from_injection"),
    [pytest.param(*case[1:], id=case[0]) for case in _INJECTION_CASES],
)
def test_injected_settings_override_process_environment(
    observe, environment, injected, from_env, from_injection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _env(monkeypatch, **environment)
    # the environment alone gives the environment's value ...
    assert observe(None) == from_env
    # ... and an injected object wins over it, while the environment is still set
    for name, value in environment.items():
        assert os.environ[name] == value
    assert observe(LunaSettings(**injected)) == from_injection
    # injecting through the context manager reaches components that were not handed the object
    with settings_context.inject(LunaSettings(**injected)):
        assert observe(None) == from_injection
    assert observe(None) == from_env


def test_every_injection_case_covers_a_distinct_component() -> None:
    ids = [case[0] for case in _INJECTION_CASES]
    assert len(ids) == len(set(ids))
    # the five component kinds named by requirement 19.5
    assert {"session_storage", "ticket_storage", "gemini_provider", "watchdog_timer", "approval_guard_pins"} <= set(ids)


def test_injected_passphrase_makes_the_approver_refuse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch)
    assert _observe_approver_paths(LunaSettings(luna_approver_passphrase="typed-in-env"))[2] is True  # type: ignore[index]
    assert _observe_approver_paths(None)[2] is False  # type: ignore[index]


def test_cli_uses_injected_settings_not_the_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from luna.cli import app

    monkeypatch.chdir(tmp_path)
    _env(monkeypatch, LUNA_STORAGE_DIR=str(tmp_path / "from-env"))
    with settings_context.inject(LunaSettings(luna_storage_dir=tmp_path / "injected")):
        assert CliRunner().invoke(app, ["doctor"]).exit_code == 0
    assert (tmp_path / "injected").exists()
    assert not (tmp_path / "from-env").exists()
    # outside the context manager the environment applies again
    assert CliRunner().invoke(app, ["doctor"]).exit_code == 0
    assert (tmp_path / "from-env").exists()


def test_injection_context_restores_the_previous_settings() -> None:
    outer, inner = LunaSettings(luna_docker_image="outer:1"), LunaSettings(luna_docker_image="inner:1")
    assert settings_context.injected() is None
    with settings_context.inject(outer):
        with settings_context.inject(inner):
            assert settings_context.current().luna_docker_image == "inner:1"
        assert settings_context.current().luna_docker_image == "outer:1"
    assert settings_context.injected() is None
