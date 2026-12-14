"""Luna domain errors with stable error codes (seeded in Wave A).

Wave A seeded the root class and five codes. Requirement 22 (Wave C, task 27.1) completes the
Error_Catalog: every domain error that used to be a `ValueError` / `RuntimeError` with a code written
into the message has its own class and code. `docs/ERRORS.md` lists the catalog and a test compares it
with this module (task 27.2).

Rules of the catalog:
- A class that sets `code` in its own body owns that code; no two classes own the same code.
- A class that does not set `code` shares the code of its parent on purpose (the `*NotFoundError`
  classes below all report `NOT_FOUND`).
- A class that replaced a `ValueError` / `RuntimeError` also inherits it, so an existing
  `except ValueError` handler and `pytest.raises(ValueError)` keep working. The message keeps the
  `CODE: ` prefix it always had.

This module imports only the standard library.
"""
from __future__ import annotations

from typing import Any, ClassVar, TypeVar

_T = TypeVar("_T")

# `details["reason"]` values that name one specific failure inside a generic code. The CLI builds its
# Vietnamese text from them (`luna/adapters/cli/messages.py`); the English message stays the exception text.
REASON_TASK_DEPENDENCIES_NOT_DONE = "TASK_DEPENDENCIES_NOT_DONE"
REASON_CR_NOT_HITL_PENDING = "CR_NOT_HITL_PENDING"
REASON_OUTSIDE_WORKSPACE = "OUTSIDE_WORKSPACE"
REASON_IMPACT_REQUIRED = "IMPACT_REQUIRED"
REASON_CR_NOT_ASSESSED = "CR_NOT_ASSESSED"
REASON_CR_DOOR_BELOW_SESSION = "CR_DOOR_BELOW_SESSION"


class LunaError(Exception):
    """Root of Luna domain errors. Carries a stable `code`, a `message` and `details`."""

    code: ClassVar[str] = "LUNA_ERROR"

    def __init__(self, message: str = "", *, details: dict[str, Any] | None = None) -> None:
        self.message = message or self.code
        self.details: dict[str, Any] = dict(details or {})
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


class HumanApprovalRequiredError(LunaError):
    """A Type-1 approval was refused by the Approval_Guard (Requirements 1, 2, 4, 7)."""

    code: ClassVar[str] = "HUMAN_APPROVAL_REQUIRED"


class ApproverKeyNotRegisteredError(LunaError):
    """No registered public key matches the credential (Requirement 7.3)."""

    code: ClassVar[str] = "APPROVER_KEY_NOT_REGISTERED"


class TamperedBaselineError(LunaError):
    """The Test_Integrity_Guard baseline is unsigned, mis-signed or altered (Requirement 7)."""

    code: ClassVar[str] = "TAMPERED_BASELINE"


class ConcurrentModificationError(LunaError):
    """A session or ticket save started from a stale revision (Requirement 6, BL-26 M2)."""

    code: ClassVar[str] = "CONCURRENT_MODIFICATION"


class EventLogWriteError(LunaError):
    """Appending to the session Event_Log failed (Requirement 11.6)."""

    code: ClassVar[str] = "EVENT_LOG_WRITE_FAILED"


class InternalError(LunaError):
    """An exception that is not a Luna domain error reached the entry point (Requirement 22.5).

    The CLI and MCP catch points wrap any other exception in this code; the message has passed the DLP
    filter. A subclass can be raised on purpose for a broken invariant.
    """

    code: ClassVar[str] = "INTERNAL_ERROR"


class InternalStateError(InternalError):
    """A value that must exist at this point is None (Requirement 13.3).

    Own code, kept (task 27.1): tests and callers already read `INTERNAL_STATE_ERROR`, and it says more
    than the catch-all `INTERNAL_ERROR`.
    """

    code: ClassVar[str] = "INTERNAL_STATE_ERROR"


class InvalidInputError(LunaError, ValueError):
    """An input value is outside what the operation accepts, e.g. an unknown enum value (Requirement 20.4).

    Also a `ValueError`, so callers that catch `ValueError` keep working until Requirement 22.
    """

    code: ClassVar[str] = "VALIDATION_ERROR"


class InvalidSessionIdError(InvalidInputError):
    """A session id that fails `validate_session_id` (path-traversal guard C7)."""

    code: ClassVar[str] = "INVALID_SESSION_ID"


class NotFoundError(LunaError, LookupError):
    """A ticket or session that the operation needs does not exist (Requirement 20.2)."""

    code: ClassVar[str] = "NOT_FOUND"


class SessionNotFoundError(NotFoundError):
    """No session file for this id (Requirement 21.5). A `NotFoundError`, so existing handlers still catch it."""

    code: ClassVar[str] = "SESSION_NOT_FOUND"


class SessionSchemaInvalidError(LunaError):
    """A session file exists but fails JSON parsing, the schema migration or the Session_State schema
    (Requirement 21.5). `details` carries `session_id`, `field` (dotted path of the first error, `$` for the
    whole file) and `errors` (path and error type of each problem, capped). Input values are never copied
    in: a session file can hold requirements and audit text.

    Deliberately not a `ValueError`: callers catch `ValueError` for an invalid session id, and a broken
    file must not be reported as INVALID_SESSION_ID.
    """

    code: ClassVar[str] = "SESSION_SCHEMA_INVALID"


class ConfigurationError(LunaError):
    """Luna is configured in a way it cannot run with (Requirements 18.6, 19.3)."""

    code: ClassVar[str] = "CONFIGURATION_ERROR"


class LLMProviderRequiredError(ConfigurationError):
    """A phase or agent that calls a model was given no LLM_Port implementation (Requirement 18.6)."""

    code: ClassVar[str] = "LLM_PROVIDER_REQUIRED"


class LLMCallError(LunaError, RuntimeError):
    """An LLM provider call failed (HTTP/network error, empty output, schema mismatch, or bridge failure)."""

    code: ClassVar[str] = "LLM_CALL_FAILED"


class SandboxUnavailableError(LunaError, RuntimeError):
    """The execution sandbox runtime is unavailable or failed to boot the target service."""

    code: ClassVar[str] = "SANDBOX_UNAVAILABLE"


class SandboxStartupTimeoutError(SandboxUnavailableError, TimeoutError):
    """The sandbox target service failed to open its port before startup timeout. Shares `SANDBOX_UNAVAILABLE`."""


class WatchdogSubprocessError(InternalError, RuntimeError):
    """A WatchdogTimer worker subprocess exited unexpectedly without returning a result. Shares `INTERNAL_ERROR`."""


class WatchdogTimeoutError(LunaError, TimeoutError):
    """An operation exceeded the hard WatchdogTimer barrier (A-02 / H9)."""

    code: ClassVar[str] = "WATCHDOG_TIMEOUT"

    def __init__(
        self,
        message: str = "",
        timeout_seconds: float | None = None,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        merged = dict(details or {})
        if timeout_seconds is not None:
            merged.setdefault("timeout_seconds", timeout_seconds)
        formatted = (
            f"[Watchdog Timeout ({timeout_seconds}s)] {message}"
            if timeout_seconds is not None and not message.startswith("[Watchdog Timeout")
            else message
        )
        super().__init__(formatted, details=merged)


class TicketNotFoundError(NotFoundError, ValueError):
    """A CR or BUG ticket that an operation names does not exist. Shares `NOT_FOUND`."""


class TaskNotFoundError(NotFoundError, ValueError):
    """A PlanTask that an operation names is not in the session. Shares `NOT_FOUND`."""


class LinkedSessionNotFoundError(NotFoundError, ValueError):
    """The session a ticket or task operation points at has no file. Shares `NOT_FOUND`."""


class SessionLineageViolationError(LunaError, ValueError):
    """A CR is already bound to another session and the caller did not supersede it (Requirement 5)."""

    code: ClassVar[str] = "SESSION_LINEAGE_VIOLATION"


class CRSessionBlockedError(LunaError, ValueError):
    """The session linked to a CR is missing, in a terminal state or unverified, so the CR step is refused."""

    code: ClassVar[str] = "CR_SESSION_BLOCKED"


class CRBlockedByCriticalBugError(LunaError, ValueError):
    """An open CRITICAL bug blocks the CR step."""

    code: ClassVar[str] = "CR_BLOCKED_BY_CRITICAL_BUG"


class WorkspaceAccessDeniedError(LunaError, ValueError):
    """A path from an MCP tool is empty, outside `workspace_root`, a URI, missing or of the wrong type (T-03)."""

    code: ClassVar[str] = "WORKSPACE_ACCESS_DENIED"


class TrustPromotionBlockedError(LunaError, ValueError):
    """A Knowledge Base unit was given a trust level its tier or its author may not have."""

    code: ClassVar[str] = "TRUST_PROMOTION_BLOCKED"


class Tier1CapExceededError(LunaError, ValueError):
    """The Knowledge Base already holds the maximum number of active Tier 1 Owner Principles."""

    code: ClassVar[str] = "TIER1_CAP_EXCEEDED"


class ProposalNotFoundError(LunaError, ValueError):
    """The `kb_inbox` proposal id does not exist."""

    code: ClassVar[str] = "PROPOSAL_NOT_FOUND"


class ProposalAlreadyResolvedError(LunaError, ValueError):
    """The `kb_inbox` proposal was already accepted or rejected."""

    code: ClassVar[str] = "PROPOSAL_ALREADY_RESOLVED"


class InvalidTargetTierError(LunaError, ValueError):
    """An accepted proposal must target Tier 1 or Tier 2."""

    code: ClassVar[str] = "INVALID_TARGET_TIER"


class KBDatabaseCorruptError(LunaError, RuntimeError):
    """The Knowledge Base SQLite file fails its integrity check."""

    code: ClassVar[str] = "KB_DB_CORRUPT"


class PathEscapeBlockedError(LunaError, ValueError):
    """A path read by the KB worker resolves outside the workspace."""

    code: ClassVar[str] = "PATH_ESCAPE_BLOCKED"


def require_dependency(value: _T | None, *, component: str, name: str) -> _T:
    """Return `value`, or raise CONFIGURATION_ERROR naming what the caller has to pass in.

    A class that needs a store does not build one with a default directory: the entry point builds it
    from Luna_Settings (Requirements 19, 20.3) and hands it over.
    """
    if value is None:
        raise ConfigurationError(
            f"{component} needs {name}=...; the entry point builds it from Luna_Settings and passes it in",
            details={"component": component, "missing": name},
        )
    return value


__all__ = [
    "ApproverKeyNotRegisteredError",
    "CRBlockedByCriticalBugError",
    "CRSessionBlockedError",
    "ConcurrentModificationError",
    "ConfigurationError",
    "EventLogWriteError",
    "HumanApprovalRequiredError",
    "InternalError",
    "InternalStateError",
    "InvalidInputError",
    "InvalidSessionIdError",
    "InvalidTargetTierError",
    "KBDatabaseCorruptError",
    "LLMCallError",
    "LLMProviderRequiredError",
    "LinkedSessionNotFoundError",
    "LunaError",
    "NotFoundError",
    "PathEscapeBlockedError",
    "ProposalAlreadyResolvedError",
    "ProposalNotFoundError",
    "SandboxStartupTimeoutError",
    "SandboxUnavailableError",
    "SessionLineageViolationError",
    "SessionNotFoundError",
    "SessionSchemaInvalidError",
    "TamperedBaselineError",
    "TaskNotFoundError",
    "TicketNotFoundError",
    "Tier1CapExceededError",
    "TrustPromotionBlockedError",
    "WatchdogSubprocessError",
    "WatchdogTimeoutError",
    "WorkspaceAccessDeniedError",
    "require_dependency",
]
