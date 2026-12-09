"""Single emitter for machine-readable CLI output (`--json`), DLP-filtered (Requirement 8.4, D14, 29.2).

Session_State can hold secrets that reached it before inbound DLP existed or through a path
this spec does not cover; every `--json` payload therefore passes the DLP_Filter on the way out.

`emit_model` is what a command calls: it prints one model of `luna/adapters/cli/output_models.py`, the
models `luna schema` publishes. `dlp=False` keeps the few outputs that never passed the filter as they were
(Doc-Sync hashes, approver fingerprints, Knowledge Base records already filtered when stored).
"""
from __future__ import annotations

import json
from typing import Any

import typer
from pydantic import BaseModel

from luna.core.security.dlp import sanitize_data


def emit_json(payload: Any, *, indent: int | None = 2) -> None:
    typer.echo(json.dumps(sanitize_data(payload), indent=indent, ensure_ascii=False, default=str))


def emit_model(model: BaseModel, *, indent: int | None = 2, dlp: bool = True) -> None:
    payload = model.model_dump(mode="json")
    if dlp:
        emit_json(payload, indent=indent)
    else:
        typer.echo(json.dumps(payload, indent=indent, ensure_ascii=False))


__all__ = ["emit_json", "emit_model"]
