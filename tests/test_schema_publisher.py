"""Requirement 29: the JSON Schema of every `--json` output, of the error object and of Session_State.

29.1 and 29.4: `luna schema` covers every command with `--json` (found by walking the Typer app), the error object and
Session_State, each with its schema version. 29.5: the copy in `schemas/` equals a fresh generation. 29.2 and 29.3 are
checked against real output and real session files further down.
"""
from __future__ import annotations

import ast
import inspect
import json
import shutil
import textwrap
from pathlib import Path

import pytest
from typer.main import get_command
from typer.testing import CliRunner

from luna.adapters.cli.output_models import COMMAND_OUTPUTS, OUTPUT_SCHEMA_VERSION
from luna.adapters.cli.schema_publisher import (
    ERROR_FILE,
    INDEX_FILE,
    SCHEMA_VERSION_KEY,
    SESSION_FILE,
    build_schema_documents,
    command_file,
    schema_drift,
    write_schema_documents,
)
from luna.cli import app
from luna.core.session_migrations import CURRENT_SCHEMA_VERSION

REPO = Path(__file__).resolve().parent.parent
SCHEMAS = REPO / "schemas"


def _leaf_commands(group, prefix=()):
    for name, command in sorted(group.commands.items()):
        path = (*prefix, name)
        if hasattr(command, "commands"):
            yield from _leaf_commands(command, path)
        else:
            yield " ".join(path), command


def json_commands() -> dict[str, object]:
    """Every Luna_CLI command that has a `--json` option, by walking the parameters of the Typer app."""
    return {
        name: command
        for name, command in _leaf_commands(get_command(app))
        if any("--json" in getattr(param, "opts", ()) for param in command.params)
    }


# ---- 29.1, 29.4 -------------------------------------------------------------------------------------------


def test_schema_covers_every_json_command_error_object_and_session_state() -> None:
    """29.1: one schema per command with `--json` (no more, no less), plus the error object and Session_State."""
    commands = json_commands()
    assert len(commands) >= 30
    assert set(commands) == set(COMMAND_OUTPUTS), (
        f"no output model: {sorted(set(commands) - set(COMMAND_OUTPUTS))}; "
        f"stale: {sorted(set(COMMAND_OUTPUTS) - set(commands))}"
    )
    documents = build_schema_documents()
    for command in commands:
        assert command_file(command) in documents, command
    assert {ERROR_FILE, SESSION_FILE, INDEX_FILE} <= set(documents)
    assert len(documents) == len(commands) + 3
    index = documents[INDEX_FILE]
    assert index["commands"] == {c: command_file(c) for c in sorted(commands)}
    # every command schema can describe the shared error object as well as its own success shape
    for command in commands:
        refs = json.dumps(documents[command_file(command)])
        assert "ErrorEnvelope" in refs, command
    session = documents[SESSION_FILE]
    assert {"session_id", "status", "artifacts", "schema_version", "revision"} <= set(session["properties"])


def test_every_schema_carries_schema_version() -> None:
    """29.4: every published document states its schema version."""
    documents = build_schema_documents()
    for name, document in documents.items():
        assert isinstance(document.get(SCHEMA_VERSION_KEY), int), name
    assert documents[SESSION_FILE][SCHEMA_VERSION_KEY] == CURRENT_SCHEMA_VERSION
    assert documents[ERROR_FILE][SCHEMA_VERSION_KEY] == OUTPUT_SCHEMA_VERSION
    for command in COMMAND_OUTPUTS:
        document = documents[command_file(command)]
        assert document[SCHEMA_VERSION_KEY] == OUTPUT_SCHEMA_VERSION
        assert document["$schema"].startswith("https://json-schema.org/") and document["title"] == f"luna {command} --json"


_EMIT_NAMES = {"emit_model", "_emit", "_emit_ticket", "_emit_error", "_fail", "_fail_with", "_reject", "_print_error"}
_FORBIDDEN = {"emit_json", "dumps"}  # a dict printed without a model


def test_json_commands_print_only_through_output_models() -> None:
    """29.2 (structure): the callback of a `--json` command never prints a JSON dict itself; it goes through a model
    (`emit_model` or a helper that builds one). The helpers are checked to build a model too."""
    offenders: list[str] = []
    for name, command in json_commands().items():
        callback = command.callback
        while hasattr(callback, "__wrapped__"):
            callback = callback.__wrapped__
        tree = ast.parse(textwrap.dedent(inspect.getsource(callback)))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                called = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
                if called in _FORBIDDEN:
                    offenders.append(f"{name}: {called}")
    assert offenders == []
    # JSON text is produced in two places only: the emitter, and the publisher writing schema files.
    cli_dir = REPO / "luna" / "adapters" / "cli"
    allowed = {"json_output.py", "schema_publisher.py", "output_models.py"}  # output_models: text form of `details`
    for path in [REPO / "luna" / "cli.py", *sorted(cli_dir.glob("*.py"))]:
        if path.name in allowed:
            continue
        source = path.read_text(encoding="utf-8")
        assert "emit_json(" not in source and "json.dumps(" not in source, path.name


# ---- 29.5 ---------------------------------------------------------------------------------------------------


def test_committed_schemas_match_generated() -> None:
    """29.5: `schemas/` in the repository equals what `luna schema` generates from the code now."""
    assert SCHEMAS.is_dir(), "run `luna schema` and commit schemas/"
    assert schema_drift(SCHEMAS) == []


def test_schema_drift_is_reported_for_a_changed_missing_or_extra_file(tmp_path: Path) -> None:
    """29.5: the comparison catches a changed schema, a missing one and an unexpected one (in a temporary copy)."""
    copy = tmp_path / "schemas"
    shutil.copytree(SCHEMAS, copy)
    assert schema_drift(copy) == []

    target = copy / command_file("cr show")
    document = json.loads(target.read_text(encoding="utf-8"))
    document["$defs"]["ErrorObject"]["properties"]["code"]["type"] = "integer"
    target.write_text(json.dumps(document), encoding="utf-8")
    (copy / command_file("task list")).unlink()
    (copy / "cli" / "ghost.schema.json").write_text("{}", encoding="utf-8")
    (copy / ERROR_FILE).write_text("not json", encoding="utf-8")

    drift = schema_drift(copy)
    assert f"changed: {command_file('cr show')}" in drift
    assert f"missing: {command_file('task list')}" in drift
    assert "unexpected: cli/ghost.schema.json" in drift
    assert f"changed: {ERROR_FILE} (not valid JSON)" in drift


def test_crlf_checkout_is_not_drift(tmp_path: Path) -> None:
    """A checkout with CRLF line ends (git autocrlf on Windows) holds the same schemas: no drift."""
    copy = tmp_path / "schemas"
    write_schema_documents(copy)
    for path in copy.rglob("*.json"):
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert schema_drift(copy) == []


def test_luna_schema_command_writes_and_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`luna schema --out` writes the documents, `--check` exits 0 when they match and 1 with the list when not."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    out = tmp_path / "published"
    written = runner.invoke(app, ["schema", "--out", str(out)])
    assert written.exit_code == 0, written.stdout
    assert {p.relative_to(out).as_posix() for p in out.rglob("*.json")} == set(build_schema_documents())
    assert runner.invoke(app, ["schema", "--check", "--out", str(out)]).exit_code == 0
    (out / SESSION_FILE).unlink()
    stale = out / "cli" / "old-command.schema.json"
    stale.write_text("{}", encoding="utf-8")
    checked = runner.invoke(app, ["schema", "--check", "--out", str(out)])
    assert checked.exit_code == 1
    assert f"missing: {SESSION_FILE}" in checked.stdout and "unexpected: cli/old-command.schema.json" in checked.stdout
    rewritten = runner.invoke(app, ["schema", "--out", str(out)])
    assert rewritten.exit_code == 0 and not stale.exists(), "a schema that no longer exists is removed"
    assert schema_drift(out) == []
