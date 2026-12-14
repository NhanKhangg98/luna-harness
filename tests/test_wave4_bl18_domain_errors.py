"""Wave 4 tests (BL-18, Owner 5A): Domain errors, DLP preservation, subprocess IPC & zero BLE001 in luna/cli.py."""

from __future__ import annotations

import ast
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

import luna.adapters.cli.docs_commands as docs_commands_mod
import luna.cli
from luna.adapters.cli.messages import display_message
from luna.adapters.llm.antigravity import AntigravityNativeProvider
from luna.adapters.llm.gemini import GeminiProvider
from luna.adapters.llm.openai_compatible import OpenAICompatibleProvider
from luna.capability.registry.store import CapabilityRegistry, validate_capability_id
from luna.cli import app
from luna.core.errors import (
    ConfigurationError,
    InternalError,
    InvalidInputError,
    LLMCallError,
    LunaError,
    PathEscapeBlockedError,
    SandboxStartupTimeoutError,
    SandboxUnavailableError,
    WatchdogSubprocessError,
    WatchdogTimeoutError,
)
from luna.core.persistence import SessionStorage
from luna.core.state import PipelineStatus, SessionState
from luna.core.watchdog import WatchdogTimeoutError as WatchdogModuleTimeoutError
from luna.core.watchdog import WatchdogTimer
from luna.execution.lifecycle.runtime import (
    DockerSandboxRuntime,
    HardenedLocalRuntime,
    resolve_sandbox_runtime,
)
from luna.execution.models import ServiceConfig

RUNNER = CliRunner()
SECRET = "AIza" + "Z" * 35
AWS_KEY = "AKIAIOSFODNN7EXAMPLE"
EMAIL = "leak.test@example.com"


class _DummySchema(BaseModel):
    answer: str


def _crash_subprocess_worker(*_args: object, **_kwargs: object) -> None:
    import os

    os._exit(42)


def _raise_path_escape_with_secrets() -> None:
    raise PathEscapeBlockedError(
        f"PATH_ESCAPE_BLOCKED: C:\\Users\\{EMAIL}\\{SECRET}\\secret.txt",
        details={"path": f"/home/{EMAIL}/{SECRET}", "reason": "OUTSIDE_WORKSPACE"},
    )


def _raise_watchdog_timeout_with_secret() -> None:
    raise WatchdogTimeoutError(
        f"Inner task leaked {SECRET}",
        timeout_seconds=7.5,
        details={"task_name": f"inner-{EMAIL}"},
    )


# ---- 1. New catalog classes, inheritance & Vietnamese display ----------------------------------


def test_bl18_new_domain_error_classes_and_legacy_inheritance() -> None:
    llm_err = LLMCallError("LLM_CALL_FAILED: upstream failed")
    assert isinstance(llm_err, LunaError) and isinstance(llm_err, RuntimeError)
    assert llm_err.code == "LLM_CALL_FAILED"
    assert "Gọi nhà cung cấp model" in display_message(llm_err)

    sb_err = SandboxUnavailableError("SANDBOX_UNAVAILABLE: docker down")
    assert isinstance(sb_err, LunaError) and isinstance(sb_err, RuntimeError)
    assert sb_err.code == "SANDBOX_UNAVAILABLE"
    assert "sandbox" in display_message(sb_err).lower()

    sb_to = SandboxStartupTimeoutError("SANDBOX_UNAVAILABLE: port timeout")
    assert isinstance(sb_to, (SandboxUnavailableError, RuntimeError, TimeoutError, LunaError))
    assert sb_to.code == "SANDBOX_UNAVAILABLE"

    wd_sub = WatchdogSubprocessError("INTERNAL_ERROR: crashed")
    assert isinstance(wd_sub, (InternalError, RuntimeError, LunaError))
    assert wd_sub.code == "INTERNAL_ERROR"

    wd_err = WatchdogTimeoutError("Task hung", timeout_seconds=1.5)
    assert WatchdogModuleTimeoutError is WatchdogTimeoutError
    assert isinstance(wd_err, LunaError) and isinstance(wd_err, TimeoutError)
    assert wd_err.code == "WATCHDOG_TIMEOUT"
    assert wd_err.timeout_seconds == 1.5
    assert wd_err.details["timeout_seconds"] == 1.5
    assert "[Watchdog Timeout (1.5s)] Task hung" in str(wd_err)
    assert "Watchdog" in display_message(wd_err)


# ---- 2. LLM adapters raise typed domain errors with DLP protection -----------------------------


@pytest.mark.asyncio
async def test_bl18_antigravity_provider_raises_llm_call_error_and_redacts_secrets_and_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # B-1: bridge_file path itself containing email & API key must be DLP-redacted on every error site.
    sensitive_bridge = tmp_path / EMAIL / SECRET / "missing_bridge.json"
    monkeypatch.delenv("LUNA_NATIVE_RESPONSE", raising=False)
    monkeypatch.delenv("LUNA_NATIVE_PAYLOAD", raising=False)
    provider = AntigravityNativeProvider(bridge_file=sensitive_bridge)

    with pytest.raises(LLMCallError) as sync_err:
        provider.generate_sync("hello")
    assert sync_err.value.code == "LLM_CALL_FAILED"
    assert isinstance(sync_err.value, RuntimeError)
    assert SECRET not in str(sync_err.value) and EMAIL not in str(sync_err.value)

    with pytest.raises(LLMCallError) as struct_err:
        await provider.generate_structured("hello", _DummySchema)
    assert struct_err.value.code == "LLM_CALL_FAILED"
    assert SECRET not in str(struct_err.value) and EMAIL not in str(struct_err.value)

    bad_bridge_dir = tmp_path / f"dir-{EMAIL}" / SECRET
    bad_bridge_dir.mkdir(parents=True)
    bad_bridge = bad_bridge_dir / "bridge.json"
    bad_bridge.write_text(f'{{"wrong": "{SECRET}", "email": "{EMAIL}"}}', encoding="utf-8")
    p_bad = AntigravityNativeProvider(bridge_file=bad_bridge)
    with pytest.raises(LLMCallError) as val_err:
        await p_bad.generate_structured("hello", _DummySchema)
    assert val_err.value.code == "LLM_CALL_FAILED"
    assert val_err.value.details["reason"] == "SCHEMA_MISMATCH"
    assert SECRET not in str(val_err.value) and EMAIL not in str(val_err.value)

    # m-1: OSError while reading bridge file in generate_structured must report BRIDGE_READ_FAILED (not SCHEMA_MISMATCH).
    with (
        patch.object(Path, "read_text", side_effect=PermissionError(f"denied {SECRET}")),
        pytest.raises(LLMCallError) as os_err,
    ):
        await p_bad.generate_structured("hello", _DummySchema)
    assert os_err.value.code == "LLM_CALL_FAILED"
    assert os_err.value.details["reason"] == "BRIDGE_READ_FAILED"
    assert SECRET not in str(os_err.value) and EMAIL not in str(os_err.value)

    bad_bridge.write_text("{not-json", encoding="utf-8")
    with pytest.raises(LLMCallError) as json_err:
        p_bad.generate_sync("hello")
    assert json_err.value.code == "LLM_CALL_FAILED"
    assert SECRET not in str(json_err.value) and EMAIL not in str(json_err.value)

    monkeypatch.setenv("LUNA_NATIVE_PAYLOAD", f'{{"wrong": "{SECRET}"}}')
    with pytest.raises(LLMCallError) as env_err:
        await provider.generate_structured("hello", _DummySchema)
    assert env_err.value.code == "LLM_CALL_FAILED"
    assert SECRET not in str(env_err.value)

    demo = AntigravityNativeProvider(allow_demo_fallback=True)
    with pytest.raises(LLMCallError) as demo_err:
        await demo.generate_structured("hello", _DummySchema)
    assert demo_err.value.code == "LLM_CALL_FAILED"


@pytest.mark.asyncio
async def test_bl18_gemini_provider_typed_errors_and_case_sensitive_dlp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    # B-2: case-sensitive secrets (AWS key, Gemini key) must be redacted BEFORE lowercasing.
    for bad_secret in (AWS_KEY, SECRET, EMAIL):
        with pytest.raises(InvalidInputError) as think_err:
            GeminiProvider(api_key="k", thinking_level=bad_secret)
        assert think_err.value.code == "VALIDATION_ERROR"
        assert "allowed" in think_err.value.details
        assert "không hợp lệ" in display_message(think_err.value)
        combined = f"{think_err.value} {think_err.value.details}"
        assert bad_secret not in combined and bad_secret.lower() not in combined

    no_key = GeminiProvider(api_key="")
    with pytest.raises(ConfigurationError) as cfg_gen:
        await no_key.generate("hi")
    assert cfg_gen.value.code == "CONFIGURATION_ERROR"
    assert cfg_gen.value.details["missing"] == "GEMINI_API_KEY"

    with pytest.raises(ConfigurationError) as cfg_struct:
        await no_key.generate_structured("hi", _DummySchema)
    assert cfg_struct.value.code == "CONFIGURATION_ERROR"

    async def _empty_candidates(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_empty_candidates)) as client:
        gp = GeminiProvider(api_key="k", client=client, max_retries=0)
        with pytest.raises(LLMCallError) as empty_err:
            await gp.generate_structured("hi", _DummySchema)
        assert empty_err.value.code == "LLM_CALL_FAILED"

    # m-2: non-JSON HTTP 200 gateway body must raise LLMCallError (not VALIDATION_ERROR).
    async def _html_200(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>502 Gateway</html>", headers={"Content-Type": "text/html"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_html_200)) as client:
        gp_html = GeminiProvider(api_key="k", client=client, max_retries=0)
        with pytest.raises(LLMCallError) as html_err:
            await gp_html.generate("hi")
        assert html_err.value.code == "LLM_CALL_FAILED"

    # m-2: custom non-regex api_key + oversized raw_text must be redacted and bounded.
    custom_key = "custom-proxy-key-998877"

    async def _bad_json(_request: httpx.Request) -> httpx.Response:
        body = f"not json {SECRET} {EMAIL} {custom_key} " + ("x" * 2000)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": body}]}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_bad_json)) as client:
        gp2 = GeminiProvider(api_key=custom_key, client=client, max_retries=0)
        with pytest.raises(LLMCallError) as bad_err:
            await gp2.generate_structured("hi", _DummySchema)
        assert bad_err.value.code == "LLM_CALL_FAILED"
        msg = str(bad_err.value)
        assert SECRET not in msg and EMAIL not in msg and custom_key not in msg
        assert "...[truncated]" in msg

    async def _http_500(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server error")

    async with httpx.AsyncClient(transport=httpx.MockTransport(_http_500)) as client:
        gp3 = GeminiProvider(api_key="k", client=client, max_retries=0)
        with pytest.raises(LLMCallError) as http_err:
            await gp3.generate("hi")
        assert http_err.value.code == "LLM_CALL_FAILED"


@pytest.mark.asyncio
async def test_bl18_openai_compatible_provider_typed_errors_and_dlp() -> None:
    async def _empty_choices(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_empty_choices)) as client:
        oa = OpenAICompatibleProvider(
            api_key="k", model="m", base_url="http://localhost:9/v1", client=client, max_retries=0
        )
        with pytest.raises(LLMCallError) as empty_err:
            await oa.generate_structured("hi", _DummySchema)
        assert empty_err.value.code == "LLM_CALL_FAILED"

    async def _html_200(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>upstream proxy error</html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(_html_200)) as client:
        oa_html = OpenAICompatibleProvider(
            api_key="k", model="m", base_url="http://localhost:9/v1", client=client, max_retries=0
        )
        with pytest.raises(LLMCallError) as html_err:
            await oa_html.generate("hi")
        assert html_err.value.code == "LLM_CALL_FAILED"

    custom_key = "vllm-internal-secret-42"

    async def _bad_json(_request: httpx.Request) -> httpx.Response:
        body = f"oops {SECRET} {EMAIL} {custom_key} " + ("y" * 2000)
        return httpx.Response(200, json={"choices": [{"message": {"content": body}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_bad_json)) as client:
        oa2 = OpenAICompatibleProvider(
            api_key=custom_key, model="m", base_url="http://localhost:9/v1", client=client, max_retries=0
        )
        with pytest.raises(LLMCallError) as bad_err:
            await oa2.generate_structured("hi", _DummySchema)
        assert bad_err.value.code == "LLM_CALL_FAILED"
        msg = str(bad_err.value)
        assert SECRET not in msg and EMAIL not in msg and custom_key not in msg
        assert "...[truncated]" in msg

    async def _http_401(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="unauthorized")

    async with httpx.AsyncClient(transport=httpx.MockTransport(_http_401)) as client:
        oa3 = OpenAICompatibleProvider(
            api_key="k", model="m", base_url="http://localhost:9/v1", client=client, max_retries=0
        )
        with pytest.raises(LLMCallError) as http_err:
            await oa3.generate("hi")
        assert http_err.value.code == "LLM_CALL_FAILED"


# ---- 3. Sandbox runtime, CapabilityRegistry & WatchdogTimer typed errors ----------------------


def test_bl18_sandbox_runtime_typed_errors_timeout_compat_and_dlp(tmp_path: Path) -> None:
    # B-2: case-sensitive DLP on resolve_sandbox_runtime before lowercasing.
    for bad_secret in (AWS_KEY, SECRET, EMAIL):
        with pytest.raises(InvalidInputError) as mode_err:
            resolve_sandbox_runtime(bad_secret)
        assert mode_err.value.code == "VALIDATION_ERROR"
        assert mode_err.value.details["allowed"] == ["local", "docker"]
        combined = f"{mode_err.value} {mode_err.value.details}"
        assert bad_secret not in combined and bad_secret.lower() not in combined

    # Docker unavailable -> SandboxUnavailableError (also RuntimeError).
    docker = DockerSandboxRuntime()
    with (
        patch.object(DockerSandboxRuntime, "is_docker_available", return_value=False),
        pytest.raises(SandboxUnavailableError) as dock_err,
    ):
        docker.start(ServiceConfig(entrypoint="app.py"))
    assert dock_err.value.code == "SANDBOX_UNAVAILABLE"

    # Docker premature exit -> SandboxUnavailableError with DLP on logs and image.
    fake_exited_proc = SimpleNamespace(
        pid=999,
        stdout=iter([f"boom {SECRET} {EMAIL}\n"]),
        poll=lambda: 1,
        terminate=lambda: None,
        wait=lambda timeout=None: 1,
    )
    docker_exit = DockerSandboxRuntime(image=f"registry/{EMAIL}/img:1")
    with (
        patch.object(DockerSandboxRuntime, "is_docker_available", return_value=True),
        patch("luna.execution.lifecycle.runtime.subprocess.Popen", return_value=fake_exited_proc),
        pytest.raises(SandboxUnavailableError) as dexit_err,
    ):
        docker_exit.start(ServiceConfig(entrypoint="app.py", working_dir=str(tmp_path), startup_timeout_seconds=1.0))
    assert dexit_err.value.code == "SANDBOX_UNAVAILABLE"
    assert EMAIL not in str(dexit_err.value.details)

    # Docker startup timeout -> SandboxStartupTimeoutError (both SandboxUnavailableError and TimeoutError!).
    fake_hanging_proc = SimpleNamespace(
        pid=998,
        stdout=iter([]),
        poll=lambda: None,
        terminate=lambda: None,
        wait=lambda timeout=None: 0,
    )
    docker_to = DockerSandboxRuntime()
    with (
        patch.object(DockerSandboxRuntime, "is_docker_available", return_value=True),
        patch("luna.execution.lifecycle.runtime.subprocess.Popen", return_value=fake_hanging_proc),
        patch("luna.execution.lifecycle.runtime.probe_tcp_port", return_value=False),
        patch.object(DockerSandboxRuntime, "stop", return_value=None),
        pytest.raises(SandboxStartupTimeoutError) as dto_err,
    ):
        docker_to.start(ServiceConfig(entrypoint="app.py", working_dir=str(tmp_path), startup_timeout_seconds=0.1))
    assert dto_err.value.code == "SANDBOX_UNAVAILABLE"
    assert isinstance(dto_err.value, (SandboxUnavailableError, TimeoutError, RuntimeError))

    # HardenedLocalRuntime crash with secret in stderr -> SandboxUnavailableError, redacted.
    crash_script = tmp_path / "crash.py"
    crash_script.write_text(
        f'import sys\nprint("secret={SECRET} email={EMAIL}", file=sys.stderr)\nsys.exit(3)\n', encoding="utf-8"
    )
    local = HardenedLocalRuntime()
    with pytest.raises(SandboxUnavailableError) as crash_err:
        local.start(
            ServiceConfig(
                entrypoint=str(crash_script),
                command=[sys.executable, str(crash_script)],
                working_dir=str(tmp_path),
                startup_timeout_seconds=3.0,
            )
        )
    assert crash_err.value.code == "SANDBOX_UNAVAILABLE"
    assert crash_err.value.details["exit_code"] == 3
    assert SECRET not in str(crash_err.value) and EMAIL not in str(crash_err.value)

    # HardenedLocalRuntime startup timeout -> SandboxStartupTimeoutError (also TimeoutError!) + log DLP.
    sleep_script = tmp_path / "no_port.py"
    sleep_script.write_text(
        f'import sys, time\nprint("boot={SECRET} {EMAIL}", flush=True)\ntime.sleep(5)\n', encoding="utf-8"
    )
    local2 = HardenedLocalRuntime()
    with pytest.raises(SandboxStartupTimeoutError) as timeout_err:
        local2.start(
            ServiceConfig(
                entrypoint=str(sleep_script),
                command=[sys.executable, str(sleep_script)],
                working_dir=str(tmp_path),
                startup_timeout_seconds=0.4,
            )
        )
    assert timeout_err.value.code == "SANDBOX_UNAVAILABLE"
    assert isinstance(timeout_err.value, TimeoutError)
    assert timeout_err.value.details["reason"] == "STARTUP_TIMEOUT"
    assert SECRET not in str(timeout_err.value) and EMAIL not in str(timeout_err.value)


def test_bl18_capability_registry_raises_invalid_input_error(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError) as bad_id:
        validate_capability_id(f"../{SECRET}")
    assert bad_id.value.code == "VALIDATION_ERROR"
    assert isinstance(bad_id.value, ValueError)
    assert SECRET not in str(bad_id.value)

    reg = CapabilityRegistry(registry_dir=tmp_path / "reg")
    with pytest.raises(InvalidInputError) as bad_get:
        reg.get("../escape")
    assert bad_get.value.code == "VALIDATION_ERROR"

    # Also directly exercise the line-54 containment check in `_safe_cap_dir` past `validate_capability_id`.
    with (
        patch("luna.capability.registry.store.validate_capability_id", return_value=".."),
        pytest.raises(InvalidInputError) as escape_err,
    ):
        reg._safe_cap_dir(f"../{SECRET}")
    assert escape_err.value.code == "VALIDATION_ERROR"
    assert escape_err.value.details["reason"] == "PATH_TRAVERSAL"
    assert SECRET not in str(escape_err.value)


def test_bl18_watchdog_typed_errors_and_subprocess_luna_error_ipc_dlp() -> None:
    with pytest.raises(InvalidInputError) as init_err:
        WatchdogTimer(0)
    assert init_err.value.code == "VALIDATION_ERROR"
    assert isinstance(init_err.value, ValueError)

    wd = WatchdogTimer(5.0)
    with pytest.raises(InvalidInputError) as resolve_err:
        wd._resolve_timeout(-1.0)
    assert resolve_err.value.code == "VALIDATION_ERROR"

    async def _slow() -> None:
        await asyncio.sleep(5.0)

    with pytest.raises(WatchdogTimeoutError) as async_to:
        asyncio.run(wd.run_with_timeout(_slow(), task_name=f"Slow-{SECRET}-{EMAIL}", timeout_seconds=0.05))
    assert async_to.value.code == "WATCHDOG_TIMEOUT"
    assert isinstance(async_to.value, (LunaError, TimeoutError))
    assert SECRET not in str(async_to.value) and EMAIL not in str(async_to.value)

    # M-1: Subprocess crash raises WatchdogSubprocessError (both InternalError and RuntimeError) + DLP task_name.
    with pytest.raises(WatchdogSubprocessError) as crash_err:
        wd.run_sync_in_subprocess(_crash_subprocess_worker, task_name=f"Crash-{SECRET}", timeout_seconds=5.0)
    assert crash_err.value.code == "INTERNAL_ERROR"
    assert isinstance(crash_err.value, (InternalError, RuntimeError))
    assert crash_err.value.details["exitcode"] == 42
    assert SECRET not in str(crash_err.value) and SECRET not in str(crash_err.value.details)

    # B-3 & M-2: Subprocess LunaError preserves exact class & details AND runs DLP on message and details.
    with pytest.raises(PathEscapeBlockedError) as ipc_err:
        wd.run_sync_in_subprocess(_raise_path_escape_with_secrets, task_name="IPCProbe", timeout_seconds=5.0)
    assert ipc_err.value.code == "PATH_ESCAPE_BLOCKED"
    assert ipc_err.value.details["reason"] == "OUTSIDE_WORKSPACE"
    assert SECRET not in str(ipc_err.value) and EMAIL not in str(ipc_err.value)
    assert SECRET not in str(ipc_err.value.details) and EMAIL not in str(ipc_err.value.details)

    # M-2: Subprocess WatchdogTimeoutError preserves timeout_seconds and redacts secrets.
    with pytest.raises(WatchdogTimeoutError) as ipc_to:
        wd.run_sync_in_subprocess(_raise_watchdog_timeout_with_secret, task_name="IPCTimeout", timeout_seconds=5.0)
    assert ipc_to.value.code == "WATCHDOG_TIMEOUT"
    assert ipc_to.value.timeout_seconds == 7.5
    assert SECRET not in str(ipc_to.value) and EMAIL not in str(ipc_to.value.details)


# ---- 4. AST canaries & CLI boundary flow (zero BLE001 in luna/cli.py) -------------------------


def test_bl18_no_ble001_or_bare_except_exception_in_cli_py() -> None:
    """AST + text canary: luna/cli.py has zero `# noqa: BLE001` and zero `except Exception` (or tuple) handlers."""
    cli_path = Path(luna.cli.__file__)
    text = cli_path.read_text(encoding="utf-8")
    ble_lines = [idx for idx, line in enumerate(text.splitlines(), 1) if "BLE001" in line]
    assert ble_lines == [], f"BLE001 remains in luna/cli.py lines {ble_lines}"

    tree = ast.parse(text)
    bare_catches: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                bare_catches.append(node.lineno)
            elif isinstance(node.type, ast.Name) and node.type.id in {"Exception", "BaseException"}:
                bare_catches.append(node.lineno)
            elif isinstance(node.type, ast.Tuple) and any(
                isinstance(elt, ast.Name) and elt.id in {"Exception", "BaseException"} for elt in node.type.elts
            ):
                bare_catches.append(node.lineno)
    assert bare_catches == [], f"Bare except Exception handler in luna/cli.py lines {bare_catches}"


def test_bl18_zero_raw_builtin_raises_in_six_target_modules() -> None:
    """AST canary: none of the 6 migrated modules raises raw RuntimeError, ValueError, or TimeoutError."""
    repo_root = Path(__file__).resolve().parents[1]
    targets = [
        repo_root / "luna/adapters/llm/antigravity.py",
        repo_root / "luna/adapters/llm/gemini.py",
        repo_root / "luna/adapters/llm/openai_compatible.py",
        repo_root / "luna/execution/lifecycle/runtime.py",
        repo_root / "luna/capability/registry/store.py",
        repo_root / "luna/core/watchdog.py",
    ]
    forbidden = {"RuntimeError", "ValueError", "TimeoutError"}
    offenders: list[str] = []
    for path in targets:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                if isinstance(node.exc.func, ast.Name) and node.exc.func.id in forbidden:
                    offenders.append(f"{path.relative_to(repo_root).as_posix()}:{node.lineno}:{node.exc.func.id}")
    assert offenders == []


def test_bl18_cli_commands_and_docs_crash_flow_through_proper_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # avoid stray `.env` from repo root
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))
    storage = SessionStorage(sessions_dir)

    # 1. `luna reject` on missing session reports structured NOT_FOUND via wrap_luna_errors.
    res_rej = RUNNER.invoke(app, ["reject", "missing-sid-404", "--reason", "nope"])
    assert res_rej.exit_code == 1
    assert "NOT_FOUND" in res_rej.stdout

    # 2. `luna approve` on non-HITL_PENDING session reports VALIDATION_ERROR and does NOT emit token warning.
    storage.save(SessionState(session_id="running-1", title="Running", status=PipelineStatus.RUNNING))
    res_app = RUNNER.invoke(app, ["approve", "running-1", "--reason", "ok", "--approval-token", "tok"])
    assert res_app.exit_code == 1
    assert "VALIDATION_ERROR" in res_app.stdout
    assert "--approval-token" not in res_app.stdout

    # 3. `luna feedback` on non-HITL_PENDING session reports VALIDATION_ERROR without needing GEMINI_API_KEY.
    res_fb = RUNNER.invoke(app, ["feedback", "running-1", "extra note"])
    assert res_fb.exit_code == 1
    assert "VALIDATION_ERROR" in res_fb.stdout

    # 4. `luna run` when LLM fails reports LLM_CALL_FAILED with Vietnamese lead.
    monkeypatch.delenv("LUNA_NATIVE_RESPONSE", raising=False)
    monkeypatch.delenv("LUNA_NATIVE_PAYLOAD", raising=False)
    monkeypatch.setenv("LUNA_BRIDGE_FILE", str(tmp_path / "no-bridge.json"))
    res_run = RUNNER.invoke(app, ["run", "Build API", "--provider", "native", "--session-id", "run-llm-fail"])
    assert res_run.exit_code == 1
    assert "LLM_CALL_FAILED" in res_run.stdout

    # 5. `luna resume` when LLM fails reports LLM_CALL_FAILED via wrap_luna_errors.
    storage.save(
        SessionState(
            session_id="resume-llm-fail",
            title="Resume fail",
            status=PipelineStatus.RUNNING,
            artifacts={"requirement": "Build API"},
        )
    )
    res_res = RUNNER.invoke(app, ["resume", "resume-llm-fail", "--provider", "native"])
    assert res_res.exit_code == 1
    assert "LLM_CALL_FAILED" in res_res.stdout

    # 6. `luna test-live` when Docker sandbox unavailable reports SANDBOX_UNAVAILABLE and still runs cleanup.
    target_py = tmp_path / "app.py"
    target_py.write_text("print('hi')\n", encoding="utf-8")
    monkeypatch.setenv("LUNA_SANDBOX_MODE", "docker")
    with patch.object(DockerSandboxRuntime, "is_docker_available", return_value=False):
        res_live = RUNNER.invoke(app, ["test-live", str(target_py)])
    assert res_live.exit_code == 1
    assert "SANDBOX_UNAVAILABLE" in res_live.stdout
    assert "Đã tắt sạch tiến trình live service" in res_live.stdout

    # 7. M-1 regression: `luna docs check --json` when worker crashes exits 2 with watchdog_or_runtime (not exit 1 drift).
    with patch.object(docs_commands_mod, "_worker_check", _crash_subprocess_worker):
        res_docs = RUNNER.invoke(app, ["docs", "check", "--workspace", str(tmp_path), "--json"])
    assert res_docs.exit_code == 2, res_docs.stdout
    payload = json.loads(res_docs.stdout)
    assert payload["status"] == "error"
    assert payload["error_kind"] == "watchdog_or_runtime"
