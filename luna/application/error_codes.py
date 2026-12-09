"""One rule for the error an adapter reports (Requirements 20.2 and 22.4, 22.5; Owner decision 3A, 2026-12-05).

Luna_CLI and Luna_MCP_Server both turn an exception into a catalog error with `to_domain_error`, so the same
failure has the same code in both channels:

- A `LunaError` reports its own `code`, message and details.
- A plain `ValueError` that the core has not classified reports `VALIDATION_ERROR` (Owner decision 3A: before
  Wave C the MCP server said `TICKET_GUARD_BLOCKED` / `TASK_GUARD_BLOCKED` and the CLI said `VALIDATION_ERROR`).
  A Pydantic `ValidationError` is one of these.
- Any other exception is `INTERNAL_ERROR`. Its message is `<ExceptionType>: <text>` after the DLP filter, so a
  key or an e-mail address inside an exception does not reach a terminal, a CI log or an agent.
"""
from __future__ import annotations

from luna.core.errors import InternalError, InvalidInputError, LunaError
from luna.core.security.dlp import ZeroTrustDLP

UNCLASSIFIED_VALUE_ERROR = "VALIDATION_ERROR"
_dlp = ZeroTrustDLP()


def to_domain_error(err: BaseException) -> LunaError:
    """The catalog error an adapter reports for `err` (`err` itself when it already is one)."""
    if isinstance(err, LunaError):
        return err
    if isinstance(err, ValueError):
        return InvalidInputError(_dlp.sanitize(str(err)).clean_text, details={"exception": type(err).__name__})
    text = f"{type(err).__name__}: {err}".strip().rstrip(":")
    return InternalError(_dlp.sanitize(text).clean_text, details={"exception": type(err).__name__})


def error_code(err: BaseException) -> str:
    return to_domain_error(err).code


__all__ = ["UNCLASSIFIED_VALUE_ERROR", "error_code", "to_domain_error"]
