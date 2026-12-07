"""Requirement 25 (CLI output conventions): banner placement, `--quiet`, language of messages."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.core.docsync.facts import extract_cli_commands

REPO = Path(__file__).resolve().parent.parent
BANNER_MARKER = "Deterministic Computational"
BANNER_COMMANDS = {"doctor", "run", "version"}


@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)  # no stray `.env` from the repo root
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return tmp_path


def _invoke(args: list[str]) -> tuple[int, str]:
    result = CliRunner().invoke(app, args)
    return result.exit_code, result.stdout + (result.stderr if result.stderr_bytes is not None else "")


def test_banner_only_on_doctor_run_version_without_json(cli_env: Path) -> None:
    """25.1: `version`, `doctor` and `run` (no --json on any of them) print the banner."""
    for args in (["version"], ["doctor"], ["run", "Demo", "--offline-demo", "--session-id", "banner-01"]):
        _code, out = _invoke(args)
        assert BANNER_MARKER in out, args


# Commands that run to completion (success or a plain error) with no setup, so their output is the real thing.
_OTHER_COMMANDS = [
    ["sessions"],
    ["registry-list"],
    ["cr", "list"],
    ["bug", "list"],
    ["task", "list", "--session-id", "nope"],
    ["show", "nope"],
    ["cr", "show", "CR-404"],
    ["bug", "show", "BUG-404"],
    ["docs", "check"],
    ["approver", "show"],
    ["evaluate", "nope.json"],
    ["break", "nope.py"],
    ["verify-tests", "verify", "--help"],
    ["feedback", "nope", "--reason", "x"],
    ["reject", "nope", "--reason", "x"],
    ["resume", "nope"],
    ["cr", "create", "--title", "t", "--description", "d", "--requester", "r"],
]


def test_every_listed_command_is_a_known_cli_command() -> None:
    """Guards `_OTHER_COMMANDS` against going stale: each entry starts with a command from the Doc-Sync list."""
    known = set(extract_cli_commands(REPO))
    for args in _OTHER_COMMANDS:
        words = [w for w in args if not w.startswith("-")]
        prefix = " ".join(words[:2]) if len(words) > 1 and f"{words[0]} {words[1]}" in known else words[0]
        assert prefix in known, args


@pytest.mark.parametrize("args", _OTHER_COMMANDS, ids=lambda a: " ".join(a))
def test_no_banner_on_other_commands_or_errors(cli_env: Path, args: list[str]) -> None:
    """25.2: any other command prints no banner, whether it succeeds or ends in an error."""
    _code, out = _invoke(args)
    assert BANNER_MARKER not in out


def test_run_ending_in_a_refused_provider_prints_no_banner(cli_env: Path) -> None:
    """25.2: `run` that ends in an error before doing any work (no API key, bad provider) prints no banner."""
    code, out = _invoke(["run", "Demo"])
    assert code == 1 and "GEMINI_API_KEY" in out
    assert BANNER_MARKER not in out
    code, out = _invoke(["run", "Demo", "--provider", "bogus"])
    assert code == 1
    assert BANNER_MARKER not in out


def test_banner_calls_live_only_in_the_three_banner_commands() -> None:
    """25.1, 25.2 (structural): across `luna/cli.py` and `luna/adapters/cli/`, `print_banner()` is called only from
    `version`, `doctor` and the provider resolution that `run` uses; no other command function can print it."""
    allowed_functions = {"version", "doctor", "_resolve_cli_provider"}
    offenders: list[str] = []
    paths = [REPO / "luna" / "cli.py", *sorted((REPO / "luna" / "adapters" / "cli").glob("*.py"))]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for func in ast.walk(tree):
            if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(func):
                is_call = isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                if is_call and node.func.id == "print_banner" and func.name not in allowed_functions:  # type: ignore[union-attr]
                    offenders.append(f"{path.name}:{node.lineno} in {func.name}")
    assert offenders == []


def test_quiet_suppresses_banner_everywhere(cli_env: Path) -> None:
    """25.3: `--quiet` removes the banner from the three commands that print it, and does not leak to the next call."""
    for args in (
        ["--quiet", "version"],
        ["-q", "version"],
        ["--quiet", "doctor"],
        ["--quiet", "run", "Demo", "--offline-demo", "--session-id", "quiet-01"],
    ):
        _code, out = _invoke(args)
        assert BANNER_MARKER not in out, args
    _code, out = _invoke(["--quiet", "version"])
    assert "v" in out  # the version itself is still printed
    _code, out = _invoke(["version"])
    assert BANNER_MARKER in out, "quiet must not leak into the next invocation"
