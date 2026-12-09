"""Stores for tests that point the CLI at a temp directory through LUNA_STORAGE_DIR / LUNA_TICKETS_DIR.

`SessionStorage()` and `TicketStorage()` no longer read the environment (Requirement 19.2). A test
that drives the CLI with `monkeypatch.setenv` and then inspects the same files builds its store here,
which resolves the directory through Luna_Settings exactly as the CLI does.
"""

from luna.core.persistence import SessionStorage
from luna.core.tickets import TicketStorage
from luna.settings import LunaSettings


def env_session_storage() -> SessionStorage:
    return SessionStorage(LunaSettings().luna_storage_dir)


def env_ticket_storage() -> TicketStorage:
    return TicketStorage(LunaSettings().luna_tickets_dir)
