"""Test helpers for Type-2 Change Requests (1B).

Since 1B a CR cannot be created as Type-2 and an agent cannot lower a Type-1 CR to Type-2 without the approver's
signature. A Type-2 CR still exists in two ways: one classified with a credential (`tests/test_door_classification
_credential.py` covers that), and one written by v0.3.0, which let anyone declare Type-2. Tests whose subject is
something else (approving, applying, listing, schemas...) only need "a Type-2 CR", so they get one the second way:
created normally, then its door is set on disk.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from luna.core.tickets import ChangeRequest, DoorType, TicketStorage


def force_type2(storage: TicketStorage, ticket_id: str, *, signed: bool = False) -> ChangeRequest:
    """Sets an existing CR's door to Type-2 on disk, as a v0.3.0 CR would be.

    `signed=True` also records the `CR_DOOR_CLASSIFIED` entry a signature-verified classification leaves, so MCP
    may approve the CR. Without it the CR is a legacy Type-2 that only the CLI can approve."""
    cr = storage.get_cr(ticket_id)
    assert cr is not None, ticket_id
    cr.door_type = DoorType.TYPE_2
    if signed:
        cr.record_history("approver", "CR_DOOR_CLASSIFIED", {"outcome": "approved", "test_fixture": True})
    storage.save(cr)
    return cr


def force_type2_in(tickets_dir: Path, ticket_id: str, *, signed: bool = False) -> ChangeRequest:
    return force_type2(TicketStorage(tickets_dir=tickets_dir), ticket_id, signed=signed)


def create_type2_cr(manager: Any, *args: Any, signed: bool = False, **kwargs: Any) -> ChangeRequest:
    """`manager.create_cr(...)` for a TicketManager or a GovernanceService, then the door set to Type-2 on disk."""
    ticket_manager = getattr(manager, "ticket_manager", manager)
    kwargs.pop("door_type", None)
    cr = ticket_manager.create_cr(*args, **kwargs)
    return force_type2(ticket_manager.storage, cr.ticket_id, signed=signed)
