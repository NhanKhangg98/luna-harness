"""The Luna_Settings of the running CLI invocation, plus stores built from it (Requirement 19, D25).

`luna.cli` loads `LunaSettings` once in its start-up callback and activates it here; the command
modules read it with `current()`. Outside a CLI invocation (a unit test calling a helper directly)
`current()` builds a fresh object from the process environment, so nothing goes stale between calls.
"""

from __future__ import annotations

from luna.core.persistence import SessionStorage
from luna.core.tickets import TicketStorage
from luna.settings import LunaSettings

_active: LunaSettings | None = None


def activate(settings: LunaSettings | None) -> None:
    """Make `settings` the object `current()` returns; `None` deactivates."""
    global _active
    _active = settings


def current() -> LunaSettings:
    return _active if _active is not None else LunaSettings()


def session_storage(settings: LunaSettings | None = None) -> SessionStorage:
    return SessionStorage((settings or current()).luna_storage_dir)


def ticket_storage(settings: LunaSettings | None = None) -> TicketStorage:
    return TicketStorage((settings or current()).luna_tickets_dir)


__all__ = ["activate", "current", "session_storage", "ticket_storage"]
