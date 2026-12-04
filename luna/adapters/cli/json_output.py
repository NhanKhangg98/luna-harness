"""Single emitter for machine-readable CLI output (`--json`), DLP-filtered (Requirement 8.4, D14).

Session_State can hold secrets that reached it before inbound DLP existed or through a path
this spec does not cover; every `--json` payload therefore passes the DLP_Filter on the way out.
"""
from __future__ import annotations

import json
from typing import Any

import typer

from luna.core.security.dlp import sanitize_data


def emit_json(payload: Any, *, indent: int | None = 2) -> None:
    typer.echo(json.dumps(sanitize_data(payload), indent=indent, ensure_ascii=False, default=str))


__all__ = ["emit_json"]
