"""One rule for the error code an adapter reports (Requirement 20.2; Owner decision 3A, 2026-12-05).

A Luna domain error reports its own `code`. A plain `ValueError` that the core has not classified yet
reports `VALIDATION_ERROR` in every channel (before Wave C the MCP server said `TICKET_GUARD_BLOCKED` /
`TASK_GUARD_BLOCKED` and the CLI said `VALIDATION_ERROR`). Requirement 22 (task 27.1) replaces those
`ValueError`s with domain errors that carry precise codes.
"""

from __future__ import annotations

from luna.core.errors import LunaError

UNCLASSIFIED_VALUE_ERROR = "VALIDATION_ERROR"


def error_code(err: BaseException) -> str:
    if isinstance(err, LunaError):
        return err.code
    return UNCLASSIFIED_VALUE_ERROR


__all__ = ["UNCLASSIFIED_VALUE_ERROR", "error_code"]
