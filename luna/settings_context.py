"""The Luna_Settings of the running process, and the stores built from it (Requirement 19, D25).

`luna.cli` loads `LunaSettings` once in its start-up callback and activates it here; every adapter
reads it with `current()`. `current()` returns, in this order: the settings of the running CLI
invocation, settings a test injected with `inject()`, else a fresh `LunaSettings()` built from the
process environment (so a unit test calling an adapter directly never sees stale values).

A test passes its own object through `inject(...)` instead of patching the environment (19.5).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from luna.application.container import create_session_storage, create_ticket_storage
from luna.core.persistence import SessionStorage
from luna.core.tickets import TicketStorage
from luna.core.watchdog import WatchdogTimer
from luna.settings import LunaSettings

_active: LunaSettings | None = None
_injected: LunaSettings | None = None


def activate(settings: LunaSettings | None) -> None:
    """Make `settings` the object `current()` returns; `None` deactivates."""
    global _active
    _active = settings


@contextmanager
def inject(settings: LunaSettings) -> Iterator[LunaSettings]:
    """Use `settings` instead of the process environment, for CLI invocations and adapters alike."""
    global _injected
    previous = _injected
    _injected = settings
    try:
        yield settings
    finally:
        _injected = previous


def injected() -> LunaSettings | None:
    return _injected


def current() -> LunaSettings:
    if _active is not None:
        return _active
    if _injected is not None:
        return _injected
    return LunaSettings()


def session_storage(settings: LunaSettings | None = None) -> SessionStorage:
    return create_session_storage((settings or current()).luna_storage_dir)


def ticket_storage(settings: LunaSettings | None = None) -> TicketStorage:
    return create_ticket_storage((settings or current()).luna_tickets_dir)


def watchdog(settings: LunaSettings | None = None) -> WatchdogTimer:
    return WatchdogTimer(default_timeout_seconds=(settings or current()).luna_watchdog_timeout)


__all__ = [
    "activate",
    "current",
    "inject",
    "injected",
    "session_storage",
    "ticket_storage",
    "watchdog",
]
