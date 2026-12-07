"""Schema_Publisher: JSON Schema of every `--json` output, of the error object and of Session_State (Requirement 29).

The schemas are generated from the models that print the output (`output_models.py`) and from `SessionState`,
so they describe exactly what Luna prints and stores. `luna schema` writes them under `schemas/`; the copy in the
repository is compared with a fresh generation by the test suite (29.5).

Layout of the output directory:

- `cli/<command>.schema.json`: one per command with `--json` (spaces become `-`), every shape the command can print;
- `error.schema.json`: the error object `{"ok": false, "error": {...}}`;
- `session-state.schema.json`: a session file as Session_Store writes it;
- `index.json`: the list of the above with their schema version.

Each document carries `x-luna-schema-version`: `OUTPUT_SCHEMA_VERSION` for CLI outputs and the error object,
`CURRENT_SCHEMA_VERSION` (the `schema_version` field of a session file) for Session_State.
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Union

from pydantic import BaseModel, TypeAdapter

from luna.adapters.cli.output_models import (
    COMMAND_OUTPUTS,
    OUTPUT_SCHEMA_VERSION,
    ErrorEnvelope,
    output_models,
)
from luna.core.session_migrations import CURRENT_SCHEMA_VERSION
from luna.core.state import SessionState

JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
SCHEMA_VERSION_KEY = "x-luna-schema-version"
INDEX_FILE = "index.json"
ERROR_FILE = "error.schema.json"
SESSION_FILE = "session-state.schema.json"


def command_file(command: str) -> str:
    return f"cli/{command.replace(' ', '-')}.schema.json"


def output_adapter(command: str) -> TypeAdapter[Any]:
    """Validator of `luna <command> --json` output: the union of every shape the command can print."""
    models = output_models(command)
    shape: Any = models[0] if len(models) == 1 else Union[models]  # noqa: UP007  # a union built from a runtime tuple
    return TypeAdapter(shape)


def _document(schema: dict[str, Any], *, title: str, file_name: str, version: int) -> dict[str, Any]:
    # The keys of the generated schema come first so the publisher's own title and version win.
    return {
        **schema,
        "$schema": JSON_SCHEMA_DIALECT,
        "$id": f"luna/{file_name}",
        "title": title,
        SCHEMA_VERSION_KEY: version,
    }


def build_schema_documents() -> dict[str, dict[str, Any]]:
    """Relative file name -> JSON Schema document, for every published schema (deterministic)."""
    documents: dict[str, dict[str, Any]] = {}
    for command in sorted(COMMAND_OUTPUTS):
        file_name = command_file(command)
        documents[file_name] = _document(
            output_adapter(command).json_schema(),
            title=f"luna {command} --json",
            file_name=file_name,
            version=OUTPUT_SCHEMA_VERSION,
        )
    documents[ERROR_FILE] = _document(
        ErrorEnvelope.model_json_schema(), title="Luna_CLI error object", file_name=ERROR_FILE, version=OUTPUT_SCHEMA_VERSION
    )
    documents[SESSION_FILE] = _document(
        SessionState.model_json_schema(), title="Luna Session_State", file_name=SESSION_FILE, version=CURRENT_SCHEMA_VERSION
    )
    documents[INDEX_FILE] = {
        SCHEMA_VERSION_KEY: OUTPUT_SCHEMA_VERSION,
        "commands": {command: command_file(command) for command in sorted(COMMAND_OUTPUTS)},
        "error": ERROR_FILE,
        "session_state": {"file": SESSION_FILE, SCHEMA_VERSION_KEY: CURRENT_SCHEMA_VERSION},
    }
    return documents


def render(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def write_schema_documents(out_dir: Path) -> list[str]:
    """Writes every document under `out_dir` (LF line ends) and removes published files that no longer exist."""
    documents = build_schema_documents()
    for stale in _published_files(out_dir):
        if stale not in documents:
            (out_dir / stale).unlink()
    for name, document in documents.items():
        target = out_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(render(document), encoding="utf-8", newline="\n")
    return sorted(documents)


def _published_files(out_dir: Path) -> Iterable[str]:
    if not out_dir.is_dir():
        return []
    return sorted(
        p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*.json") if p.is_file()
    )


def schema_drift(out_dir: Path) -> list[str]:
    """Differences between `out_dir` and a fresh generation: missing, unexpected and changed files.

    Files are compared as parsed JSON, so a checkout that turned LF into CRLF is not a drift.
    """
    documents = build_schema_documents()
    present = set(_published_files(out_dir))
    drift = [f"missing: {name}" for name in sorted(set(documents) - present)]
    drift += [f"unexpected: {name}" for name in sorted(present - set(documents))]
    for name in sorted(set(documents) & present):
        try:
            on_disk = json.loads((out_dir / name).read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            drift.append(f"changed: {name} (not valid JSON)")
            continue
        if on_disk != documents[name]:
            drift.append(f"changed: {name}")
    return drift


def validate_output(command: str, payload: Any) -> BaseModel:
    """Parses `payload` (already decoded JSON) with the model that generated the published schema of `command`."""
    parsed = output_adapter(command).validate_python(payload)
    if not isinstance(parsed, BaseModel):  # every output model is a BaseModel; anything else is a registry bug
        raise TypeError(f"output of '{command}' did not parse into a model")
    return parsed


__all__ = [
    "ERROR_FILE",
    "INDEX_FILE",
    "SCHEMA_VERSION_KEY",
    "SESSION_FILE",
    "build_schema_documents",
    "command_file",
    "output_adapter",
    "render",
    "schema_drift",
    "validate_output",
    "write_schema_documents",
]
