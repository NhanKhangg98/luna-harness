"""Requirement 9 (D15): `extra_env` passes the sandbox's sensitive-name filter in both runtimes."""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import pytest

from luna.execution.lifecycle import runtime as rt
from luna.execution.lifecycle.runtime import (
    SENSITIVE_ENV_MARKERS,
    DockerSandboxRuntime,
    HardenedLocalRuntime,
    build_sanitized_env,
    filter_extra_env,
)
from luna.execution.models import ServiceConfig

SECRET_VALUE = "s3cr3t-value-never-printed"


@pytest.mark.parametrize("marker", SENSITIVE_ENV_MARKERS)
def test_sensitive_names_in_extra_env_are_dropped(marker: str) -> None:
    name = f"MY_{marker}_VAR"
    kept, dropped = filter_extra_env({name: SECRET_VALUE, "PLAIN_SETTING": "1"})
    assert name not in kept and dropped == [name]
    assert kept == {"PLAIN_SETTING": "1"}
    env = build_sanitized_env(port=1, host="127.0.0.1", extra_env={name: SECRET_VALUE, "PLAIN_SETTING": "1"})
    assert name not in env and env["PLAIN_SETTING"] == "1"


def test_allowlisted_name_is_kept_even_if_sensitive() -> None:
    kept, dropped = filter_extra_env({"SERVICE_API_KEY": "test-key", "DB_PASSWORD": "x"}, ["SERVICE_API_KEY"])
    assert kept == {"SERVICE_API_KEY": "test-key"}
    assert dropped == ["DB_PASSWORD"]
    env = build_sanitized_env(port=1, host="h", extra_env={"SERVICE_API_KEY": "test-key"}, allowlist=["SERVICE_API_KEY"])
    assert env["SERVICE_API_KEY"] == "test-key"


def test_dropped_report_contains_names_not_values(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger=rt.__name__):
        _, dropped = filter_extra_env({"GITHUB_TOKEN": SECRET_VALUE})
    assert dropped == ["GITHUB_TOKEN"]
    assert "GITHUB_TOKEN" in caplog.text
    assert SECRET_VALUE not in caplog.text


def _local_child_env(config: ServiceConfig, monkeypatch) -> tuple[dict[str, str], HardenedLocalRuntime]:
    captured: dict[str, dict[str, str]] = {}

    def _fake_popen(cmd, **kwargs):
        captured["env"] = dict(kwargs["env"])
        raise RuntimeError("stop before launching")

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    runtime = HardenedLocalRuntime()
    with pytest.raises(RuntimeError, match="stop before launching"):
        runtime.start(config)
    return captured["env"], runtime


def _docker_env_names(config: ServiceConfig) -> tuple[list[str], DockerSandboxRuntime]:
    runtime = DockerSandboxRuntime(image="python:3.12-slim")
    cmd = runtime.build_docker_command(config, port=8000, container_name="luna-test")
    names = [cmd[i + 1].split("=", 1)[0] for i, part in enumerate(cmd) if part == "-e"]
    return names, runtime


PROPERTY12_NAMES = [f"APP_{m}" for m in SENSITIVE_ENV_MARKERS] + ["openai_api_key", "X-Auth-Header"]


@pytest.mark.parametrize("runtime_kind", ["local", "docker"])
@pytest.mark.parametrize("name", PROPERTY12_NAMES)
def test_property12_sensitive_extra_env_never_reaches_child_in_both_runtimes(
    name: str, runtime_kind: str, tmp_path: Path, monkeypatch
) -> None:
    config = ServiceConfig(entrypoint="app.py", port=8000, working_dir=str(tmp_path), env_vars={name: SECRET_VALUE, "SAFE": "1"})
    if runtime_kind == "local":
        env, runtime = _local_child_env(config, monkeypatch)
        assert name not in env
        assert SECRET_VALUE not in env.values()
        assert env["SAFE"] == "1"
    else:
        names, runtime = _docker_env_names(config)
        assert name not in names
        assert "SAFE" in names
    assert runtime.dropped_env_names == [name]


def test_both_runtimes_report_same_dropped_names(tmp_path: Path, monkeypatch) -> None:
    env_vars = {"DB_PASSWORD": "a", "API_TOKEN": "b", "LOG_LEVEL": "info", "ALLOWED_KEY": "c"}
    config = ServiceConfig(
        entrypoint="app.py", port=8000, working_dir=str(tmp_path), env_vars=env_vars, env_allowlist=["ALLOWED_KEY"]
    )
    _, local = _local_child_env(config, monkeypatch)
    _, docker = _docker_env_names(config)
    assert local.dropped_env_names == docker.dropped_env_names == ["API_TOKEN", "DB_PASSWORD"]


def test_test_live_prints_dropped_names_without_values(tmp_path: Path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from luna.cli import app
    from tests.cli_fakes import FakeServiceRunner, patch_test_live

    patch_test_live(monkeypatch)
    monkeypatch.setattr(FakeServiceRunner, "dropped_env_names", ["GITHUB_TOKEN", "DB_PASSWORD"], raising=False)
    target = tmp_path / "svc.py"
    target.write_text("def app():\n    return 1\n", encoding="utf-8")
    result = CliRunner().invoke(app, ["test-live", str(target)])
    assert result.exit_code == 0, result.stdout
    flat = " ".join(result.stdout.split())
    assert "GITHUB_TOKEN, DB_PASSWORD" in flat
    assert SECRET_VALUE not in result.stdout
