"""Wave A catch point for Luna domain errors in CLI commands (Requirements 6.5, 11.6).

Every registered Typer command callback is wrapped once at start-up: a LunaError that
escapes a command (CONCURRENT_MODIFICATION, EVENT_LOG_WRITE_FAILED, ...) is printed with its
stable code and details, and the command exits 1. With `--json` the error is a JSON envelope.
The full Error_Catalog and a single CLI-wide boundary belong to Requirement 22 (Wave C).
"""
from __future__ import annotations

import functools
import json
from collections.abc import Callable
from typing import Any

import typer

from luna.core.errors import LunaError

_WRAPPED_FLAG = "__luna_errors_wrapped__"


def report_luna_error(err: LunaError, *, json_output: bool = False) -> None:
    if json_output:
        typer.echo(
            json.dumps(
                {"ok": False, "error": {"code": err.code, "message": err.message, "details": err.details}},
                ensure_ascii=False,
                default=str,
            )
        )
    else:
        from luna.adapters.cli.console import console

        sid = err.details.get("session_id")
        where = f" (phiên '{sid}')" if sid else ""
        console.print(f"[bold red]❌ {err.code}{where}: {err.message}[/bold red]", markup=True, highlight=False)
    raise typer.Exit(code=1)


def _wrap(callback: Callable[..., Any]) -> Callable[..., Any]:
    if getattr(callback, _WRAPPED_FLAG, False):
        return callback

    @functools.wraps(callback)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return callback(*args, **kwargs)
        except LunaError as err:
            report_luna_error(err, json_output=bool(kwargs.get("json_output", False)))

    setattr(wrapper, _WRAPPED_FLAG, True)
    return wrapper


def wrap_luna_errors(app: typer.Typer) -> None:
    """Wrap the callbacks of every command of `app` and of its sub-groups."""
    for command in app.registered_commands:
        if command.callback is not None:
            command.callback = _wrap(command.callback)
    for group in app.registered_groups:
        if group.typer_instance is not None:
            wrap_luna_errors(group.typer_instance)


__all__ = ["report_luna_error", "wrap_luna_errors"]
