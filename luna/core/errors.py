"""Luna domain errors with stable error codes (seeded in Wave A).

Wave A seeds only the root class and the five codes Wave A needs. The full
Error_Catalog, its documentation and the single CLI catch point belong to
Requirement 22 (Wave C).

This module imports only the standard library.
"""
from __future__ import annotations

from typing import Any, ClassVar, TypeVar

_T = TypeVar("_T")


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
    """A session save started from a stale revision (Requirement 6)."""

    code: ClassVar[str] = "CONCURRENT_MODIFICATION"


class EventLogWriteError(LunaError):
    """Appending to the session Event_Log failed (Requirement 11.6)."""

    code: ClassVar[str] = "EVENT_LOG_WRITE_FAILED"


class InternalStateError(LunaError):
    """A value that must exist at this point is None (Requirement 13.3).

    The code `INTERNAL_STATE_ERROR` is provisional: confirm it when the full
    Error_Catalog is completed (task 27.1).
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
    "ConcurrentModificationError",
    "ConfigurationError",
    "EventLogWriteError",
    "HumanApprovalRequiredError",
    "InternalStateError",
    "InvalidInputError",
    "InvalidSessionIdError",
    "SessionNotFoundError",
    "SessionSchemaInvalidError",
    "LLMProviderRequiredError",
    "NotFoundError",
    "LunaError",
    "require_dependency",
    "TamperedBaselineError",
]
