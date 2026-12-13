"""The one place Luna builds its Session_Store, Ticket_Store and Approval_Guard (Requirement 20.3, D26).

Luna_CLI and Luna_MCP_Server both obtain their stores here. No other module in `luna/` constructs
`SessionStorage` or `TicketStorage` (tests/test_application_container.py scans for it), so a store can
never come up with a directory that ignores Luna_Settings.

The Approver_Port adapter and the LLM_Port adapter are created by the entry point (they touch a
console, a key file, a network) and handed in; the container only wires them to the guard and keeps
them next to the stores.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from luna.core.persistence import SessionStorage
from luna.core.ports.approver import Approver
from luna.core.ports.llm import BaseLLMProvider
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.nonce_store import FileNonceStore
from luna.core.tickets import TicketStorage
from luna.settings import LunaSettings


def create_session_storage(directory: Path, *, entry_point: str = "cli") -> SessionStorage:
    """The only constructor call of `SessionStorage` in `luna/`."""
    return SessionStorage(directory, entry_point=entry_point)


def create_ticket_storage(directory: Path) -> TicketStorage:
    """The only constructor call of `TicketStorage` in `luna/`."""
    return TicketStorage(directory)


@dataclass(frozen=True)
class Container:
    """What one Luna process shares between its commands: configuration, stores, guard, provider."""

    settings: LunaSettings
    session_storage: SessionStorage
    ticket_storage: TicketStorage
    approval_guard: ApprovalGuard
    llm: BaseLLMProvider | None = None


def build_container(
    settings: LunaSettings,
    *,
    entry_point: str = "cli",
    workspace_root: Path | None = None,
    sessions_dir: Path | None = None,
    tickets_dir: Path | None = None,
    approver: Approver | None = None,
    llm: BaseLLMProvider | None = None,
) -> Container:
    """Build the shared objects once.

    Directory choice: an explicit `sessions_dir` / `tickets_dir` wins; then the value of
    `LUNA_STORAGE_DIR` / `LUNA_TICKETS_DIR` when the environment (or an injected settings object) set
    it; then, when a `workspace_root` is given (the MCP server confines itself to one), the folder under
    the workspace; otherwise the settings default.
    """
    explicit = settings.model_fields_set
    if sessions_dir is not None:
        sessions = Path(sessions_dir)
    elif workspace_root is not None and "luna_storage_dir" not in explicit:
        sessions = Path(workspace_root) / ".luna" / "sessions"
    else:
        sessions = settings.luna_storage_dir
    if tickets_dir is not None:
        tickets = Path(tickets_dir)
    elif workspace_root is not None and "luna_tickets_dir" not in explicit:
        tickets = Path(workspace_root) / ".luna" / "tickets"
    else:
        tickets = settings.luna_tickets_dir
    if sessions_dir is not None:
        nonce_dir = sessions.parent if sessions.name == "sessions" and sessions.parent != Path(".") else sessions / ".approval-state"
    else:
        nonce_dir = settings.approval_state_dir(workspace_root)
    return Container(
        settings=settings,
        session_storage=create_session_storage(sessions, entry_point=entry_point),
        ticket_storage=create_ticket_storage(tickets),
        approval_guard=ApprovalGuard(
            approver,
            pinned_fingerprints=settings.pinned_fingerprints(),
            nonce_store=FileNonceStore(nonce_dir / "used-nonces.json"),
        ),
        llm=llm,
    )
