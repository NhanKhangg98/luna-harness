"""BL-08: ticket creation checks the type of the stored ticket without `assert`, which `python -O` removes."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

import luna.core.tickets as tickets_module
from luna.core.errors import InternalStateError
from luna.core.events import EventBus
from luna.core.tickets import BugTicket, ChangeRequest, DoorType, TicketManager, TicketStorage


def _manager(tmp_path: Path) -> TicketManager:
    return TicketManager(storage=TicketStorage(tickets_dir=tmp_path / "tickets"), event_bus=EventBus())


def test_tickets_module_has_no_assert_statement() -> None:
    tree = ast.parse(Path(tickets_module.__file__).read_text(encoding="utf-8"))
    lines = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Assert)]
    assert lines == []


def _wrong_type(returned: Any) -> Any:
    def allocate_and_save(prefix: str, builder: Any) -> Any:
        return returned

    return allocate_and_save


def test_create_cr_rejects_a_stored_ticket_of_the_wrong_type(tmp_path: Path) -> None:
    manager = _manager(tmp_path)
    bug = BugTicket(ticket_id="BUG-001", title="b", description="d")
    manager.storage.allocate_and_save = _wrong_type(bug)  # type: ignore[method-assign]  # test double
    with pytest.raises(InternalStateError) as err:
        manager.create_cr(title="t", description="d", door_type=DoorType.TYPE_1)
    assert err.value.code == "INTERNAL_STATE_ERROR"
    assert err.value.details == {"requested": "CR", "returned": "BugTicket"}


def test_create_bug_rejects_a_stored_ticket_of_the_wrong_type(tmp_path: Path) -> None:
    manager = _manager(tmp_path)
    cr = ChangeRequest(ticket_id="CR-001", title="t", description="d", door_type=DoorType.TYPE_2)
    manager.storage.allocate_and_save = _wrong_type(cr)  # type: ignore[method-assign]  # test double
    with pytest.raises(InternalStateError) as err:
        manager.create_bug(title="b", description="d")
    assert err.value.details == {"requested": "BUG", "returned": "ChangeRequest"}


def test_normal_creation_is_unchanged(tmp_path: Path) -> None:
    manager = _manager(tmp_path)
    cr = manager.create_cr(title="t", description="d", door_type=DoorType.TYPE_1)
    bug = manager.create_bug(title="b", description="d")
    assert (cr.ticket_id, bug.ticket_id) == ("CR-001", "BUG-001")
