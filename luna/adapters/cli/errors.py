"""The one error boundary of Luna_CLI (Requirement 22.3, 22.5, 22.6; Wave A 6.5, 11.6).

Every registered Typer command is wrapped once at start-up (`wrap_luna_errors`), and the console script
`luna = "luna.cli:main"` runs the app through `run_with_error_boundary`, which catches whatever escapes
outside a command callback. Both use `report_exception`, so a failure looks the same wherever it is caught:

- A `LunaError` prints its stable code, message and details and the command exits 1.
- A plain `ValueError` is `VALIDATION_ERROR` and any other exception becomes `INTERNAL_ERROR`; the rule is
  `luna.application.error_codes.to_domain_error`, shared with the MCP server, and the text has passed the DLP
  filter, so a key or an e-mail inside an exception message does not reach the terminal or a CI log. The
  original exception stays as `__cause__`.
- With `--json` the error is `{"ok": false, "error": {"code", "message", "details"}}`.

Exit codes of the CLI contract: 0 success, 1 failure, 2 a pipeline that stopped at a HITL checkpoint. Exit 2
is a result of `luna run` / `luna evaluate`, not an error, so no exception maps to it: every error exits 1.
Typer's own exits (`typer.Exit`, usage errors, `Abort`) pass through untouched.
"""
from __future__ import annotations

import functools
import sys
from collections.abc import Callable, Sequence
from typing import Any, NoReturn

import click
import typer
from rich.markup import escape

from luna.adapters.cli.messages import display_message
from luna.application.error_codes import to_domain_error
from luna.core.errors import LunaError

_WRAPPED_FLAG = "__luna_errors_wrapped__"
# Typer 0.29 defines its own `Exit` and `Abort` (they are no longer Click's); Click's stay for older Typer.
_NOT_AN_ERROR = (typer.Exit, typer.Abort, click.exceptions.Exit, click.ClickException, click.Abort)
EXIT_FAILURE = 1
JSON_FLAG_NAMES = ("json_output", "json_out", "as_json")


def exit_code_for(err: LunaError) -> int:
    """Exit code of a command that failed with `err`. See the module docstring: always 1."""
    return EXIT_FAILURE


def as_luna_error(exc: BaseException) -> LunaError:
    """The catalog error for `exc`: the shared rule of both adapters (see the module docstring)."""
    return to_domain_error(exc)


def _display_message(err: LunaError) -> str:
    """The Vietnamese text a person reads (`messages.display_message`); the code is printed once next to it."""
    return display_message(err)


def report_luna_error(err: LunaError, *, json_output: bool = False) -> NoReturn:
    if json_output:
        from luna.adapters.cli.json_output import emit_model
        from luna.adapters.cli.output_models import ErrorEnvelope, ErrorObject

        error = ErrorObject(code=err.code, message=err.message, details=err.details)
        # One line; the message of a non-domain error already passed the DLP_Filter (to_domain_error).
        emit_model(ErrorEnvelope(ok=False, error=error), indent=None, dlp=False)
    else:
        from luna.adapters.cli.console import console

        session_id = err.details.get("session_id")
        where = f" (phiên '{session_id}')" if session_id else ""
        console.print(
            f"[bold red]❌ {err.code}{where}: {escape(_display_message(err))}[/bold red]", markup=True, highlight=False
        )
    raise typer.Exit(code=exit_code_for(err))


def report_exception(exc: BaseException, *, json_output: bool = False) -> NoReturn:
    """Print `exc` as a catalog error and exit. A non-domain exception is reported as INTERNAL_ERROR."""
    err = as_luna_error(exc)
    try:
        report_luna_error(err, json_output=json_output)
    except typer.Exit as done:
        if err is not exc:
            raise done from exc
        raise


def _wants_json(kwargs: dict[str, Any]) -> bool:
    return any(bool(kwargs.get(name, False)) for name in JSON_FLAG_NAMES)


def _wrap(callback: Callable[..., Any]) -> Callable[..., Any]:
    if getattr(callback, _WRAPPED_FLAG, False):
        return callback

    @functools.wraps(callback)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return callback(*args, **kwargs)
        except _NOT_AN_ERROR:
            raise
        except Exception as exc:
            report_exception(exc, json_output=_wants_json(kwargs))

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


def run_with_error_boundary(run: Callable[[], Any], argv: Sequence[str] | None = None) -> None:
    """Run the CLI (`run`) and report whatever escapes it. `luna.cli.main` is this around `app()`."""
    try:
        run()
    except Exception as exc:
        try:
            report_exception(exc, json_output="--json" in (sys.argv[1:] if argv is None else argv))
        except (typer.Exit, click.exceptions.Exit) as done:
            # Outside Click's own main loop an `Exit` is just an exception: turn it into the process exit code.
            raise SystemExit(done.exit_code) from None


__all__ = [
    "EXIT_FAILURE",
    "as_luna_error",
    "exit_code_for",
    "report_exception",
    "report_luna_error",
    "run_with_error_boundary",
    "wrap_luna_errors",
]
