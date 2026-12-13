"""BL-04: the HITL events name nobody by default; the two emitters and the resolver still say what they always did."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from luna.agents.delivery_manager import DeliveryManager
from luna.core.events import (
    HITL_REQUIRED_ROLE,
    UNKNOWN_ACTOR,
    BaseEvent,
    EventBus,
    EventType,
    HITLRequestedEvent,
    HITLResolvedEvent,
)
from luna.core.persistence import SessionStorage
from luna.core.rework import HITLAction
from luna.core.security.approval_audit import UNKNOWN_IDENTITY
from luna.core.state import PipelineStatus, SessionState
from luna.core.tickets import DoorType, TicketManager, TicketStorage
from tests.llm_fakes import NoCallLLM


def test_event_models_default_to_unknown_not_to_lead() -> None:
    requested = HITLRequestedEvent(session_id="s", checkpoint_id="c", title="t", description="d")
    resolved = HITLResolvedEvent(session_id="s", checkpoint_id="c", action="reject")
    assert requested.required_role == "unknown"
    assert resolved.actor == "unknown"


def test_the_event_default_equals_the_audit_unknown_identity() -> None:
    assert UNKNOWN_ACTOR == UNKNOWN_IDENTITY


def test_a_type1_cr_request_names_the_role_it_always_named(tmp_path: Path) -> None:
    bus = EventBus()
    seen: list[BaseEvent] = []
    bus.subscribe(seen.append)
    manager = TicketManager(storage=TicketStorage(tickets_dir=tmp_path / "tickets"), event_bus=bus)
    cr = manager.create_cr(title="t", description="d", door_type=DoorType.TYPE_1)
    manager.assess_cr(cr.ticket_id, impact_summary="breaking")
    requests = [e for e in seen if e.event_type == EventType.HITL_REQUESTED]
    assert [e.required_role for e in requests] == [HITL_REQUIRED_ROLE]  # type: ignore[attr-defined]
    # cũ -> mới (BL-04b, Owner 4A): HITL_REQUIRED_ROLE thống nhất với MCP ("Owner or Lead").
    assert HITL_REQUIRED_ROLE == "Owner or Lead"


def _pending_session(tmp_path: Path) -> tuple[SessionStorage, SessionState]:
    storage = SessionStorage(tmp_path / "sessions")
    session = SessionState(
        session_id="bl04",
        title="t",
        status=PipelineStatus.HITL_PENDING,
        artifacts={"requirement": "r"},
        pending_checkpoint={
            "checkpoint_id": "hitl-intake_gate-bl04",
            "phase": "b0_intake",
            "gate_type": "intake_gate",
            "title": "t",
            "description": "d",
        },
    )
    storage.save(session)
    return storage, session


def test_session_checkpoint_request_names_the_role_it_always_named(tmp_path: Path) -> None:
    storage, session = _pending_session(tmp_path)
    bus = EventBus()
    seen: list[BaseEvent] = []
    bus.subscribe(seen.append)
    manager = DeliveryManager(llm=NoCallLLM(), storage=storage, event_bus=bus)
    asyncio.run(manager._pause_for_hitl(session, "bl04", session.pending_checkpoint, "TEST", {}))
    requests = [e for e in seen if e.event_type == EventType.HITL_REQUESTED]
    assert [e.required_role for e in requests] == ["Owner or Lead"]  # type: ignore[attr-defined]


def test_resolution_event_carries_the_audited_identity_not_a_default(tmp_path: Path) -> None:
    storage, _ = _pending_session(tmp_path)
    bus = EventBus()
    seen: list[BaseEvent] = []
    bus.subscribe(seen.append)
    manager = DeliveryManager(llm=NoCallLLM(), storage=storage, event_bus=bus)
    asyncio.run(manager.resolve_hitl("bl04", HITLAction.REJECT, reason="no", claimed_name="Mallory", resume=False))
    resolved = [e for e in seen if e.event_type == EventType.HITL_RESOLVED]
    assert [e.actor for e in resolved] == ["unknown"]  # type: ignore[attr-defined]  # a claimed name is not an identity


@pytest.mark.parametrize("model", [HITLRequestedEvent, HITLResolvedEvent])
def test_no_event_field_default_says_lead(model: type) -> None:
    for name, field in model.model_fields.items():
        assert field.default != "Lead", name
