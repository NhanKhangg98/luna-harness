"""Session lookups shared by the application services (fail-closed)."""

from __future__ import annotations

from luna.core.errors import InvalidSessionIdError, NotFoundError
from luna.core.persistence import SessionStorage
from luna.core.state import SessionState


def find_session(storage: SessionStorage, session_id: str) -> SessionState | None:
    """The stored session or `None`; an id that fails validation raises INVALID_SESSION_ID."""
    try:
        return storage.get(session_id)
    except ValueError as err:
        raise InvalidSessionIdError(str(err), details={"session_id": session_id}) from None


def require_session(storage: SessionStorage, session_id: str) -> SessionState:
    """The stored session; a missing one raises NOT_FOUND (an operation never invents a session)."""
    session = find_session(storage, session_id)
    if session is None:
        raise NotFoundError(
            f"Fail-Closed: Session '{session_id}' does not exist.", details={"session_id": session_id, "kind": "session"}
        )
    return session


__all__ = ["find_session", "require_session"]
