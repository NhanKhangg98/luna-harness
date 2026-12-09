"""N3: the KB worker writes `human_approved` from a CR event only when the approval was verified by a signature."""

from __future__ import annotations

from pathlib import Path

import pytest

from luna.core.events import BaseEvent, EventBus, EventType
from luna.core.kb import KBWorker, KnowledgeTier, KnowledgeTrustLevel, SQLiteKBStore
from luna.core.persistence import SessionStorage
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_approval_request
from luna.core.tickets import DoorType, TicketManager, TicketStorage

# cũ → mới (1B): cũ `create_cr(door_type=TYPE_2)` tạo thẳng CR Type-2; mới điều đó cần chữ ký người duyệt,
# nên test (không nói về phân loại) lấy một CR Type-2 đời cũ qua `create_type2_cr`.
from tests.ticket_helpers import create_type2_cr


def _worker(tmp_path: Path) -> tuple[SQLiteKBStore, EventBus]:
    store = SQLiteKBStore(tmp_path / "kb.sqlite")
    bus = EventBus()
    KBWorker(tmp_path, store, event_bus=bus).attach(bus)
    return store, bus


def _cr_event(status: str, **extra: str) -> BaseEvent:
    return BaseEvent(
        session_id="sess-n3",
        event_type=EventType.TICKET_TRANSITIONED,
        payload={"ticket_id": "CR-010", "to_status": status, "title": "Adopt WAL", "reason": "zero-infra", **extra},
    )


def _adr_trust(store: SQLiteKBStore) -> list[KnowledgeTrustLevel]:
    units = store.list_units(tier=KnowledgeTier.TIER_2_SYSTEM_REALITY)
    return [u.trust_level for u in units if "CR-010" in u.title]


@pytest.mark.parametrize("channel", ["signed_key", "presigned_token"])
@pytest.mark.parametrize("status", ["APPROVED", "APPLIED"])
def test_signature_verified_approval_is_human_approved(tmp_path: Path, channel: str, status: str) -> None:
    store, bus = _worker(tmp_path)
    with store:
        bus.publish_sync(_cr_event(status, approval_channel=channel))
        assert _adr_trust(store) == [KnowledgeTrustLevel.HUMAN_APPROVED]


@pytest.mark.parametrize("channel", ["cli_unverified", "mcp", "", "cli_tty", "something_new"])
@pytest.mark.parametrize("status", ["APPROVED", "APPLIED"])
def test_any_other_channel_is_only_verified_evidence(tmp_path: Path, channel: str, status: str) -> None:
    store, bus = _worker(tmp_path)
    with store:
        bus.publish_sync(_cr_event(status, approval_channel=channel))
        assert _adr_trust(store) == [KnowledgeTrustLevel.VERIFIED_EVIDENCE]


@pytest.mark.parametrize("status", ["APPROVED", "APPLIED"])
def test_event_without_a_channel_is_only_verified_evidence(tmp_path: Path, status: str) -> None:
    store, bus = _worker(tmp_path)
    with store:
        bus.publish_sync(_cr_event(status))
        assert _adr_trust(store) == [KnowledgeTrustLevel.VERIFIED_EVIDENCE]


def test_other_statuses_write_nothing(tmp_path: Path) -> None:
    store, bus = _worker(tmp_path)
    with store:
        bus.publish_sync(_cr_event("REJECTED", approval_channel="signed_key"))
        assert _adr_trust(store) == []


def _manager(tmp_path: Path, bus: EventBus, guard: ApprovalGuard | None = None) -> TicketManager:
    return TicketManager(
        storage=TicketStorage(tickets_dir=tmp_path / "tickets"),
        event_bus=bus,
        session_storage=SessionStorage(storage_dir=tmp_path / "sessions"),
        approval_guard=guard,
    )


def test_end_to_end_type2_cr_approved_on_the_unverified_cli_is_not_human_approved(tmp_path: Path) -> None:
    store, bus = _worker(tmp_path)
    with store:
        manager = _manager(tmp_path, bus)
        cr = create_type2_cr(manager, title="Adopt WAL", description="d")
        manager.assess_cr(cr.ticket_id, impact_summary="small")
        approved = manager.approve_cr(cr.ticket_id, reason="ok")
        assert approved.approval_channel == "cli_unverified"
        manager.apply_cr(cr.ticket_id)
        units = [u for u in store.list_units(tier=KnowledgeTier.TIER_2_SYSTEM_REALITY) if cr.ticket_id in u.title]
        assert [u.trust_level for u in units] == [KnowledgeTrustLevel.VERIFIED_EVIDENCE]


def test_applied_event_carries_the_channel_of_the_approval(tmp_path: Path) -> None:
    bus = EventBus()
    events: list[BaseEvent] = []
    bus.subscribe(events.append)
    manager = _manager(tmp_path, bus)
    cr = create_type2_cr(manager, title="Adopt WAL", description="d")
    manager.assess_cr(cr.ticket_id, impact_summary="small")
    manager.approve_cr(cr.ticket_id, reason="ok")
    manager.apply_cr(cr.ticket_id)
    applied = [e for e in events if e.payload.get("to_status") == "APPLIED"]
    assert [e.payload["approval_channel"] for e in applied] == ["cli_unverified"]


def test_end_to_end_type1_cr_with_a_signed_credential_stays_human_approved_through_apply(
    tmp_path: Path, signing_kit
) -> None:
    store, bus = _worker(tmp_path)
    with store:
        manager = _manager(tmp_path, bus, ApprovalGuard(signing_kit.approver))
        cr = manager.create_cr(title="Adopt WAL", description="d", door_type=DoorType.TYPE_1)
        manager.assess_cr(cr.ticket_id, impact_summary="breaking")
        credential = signing_kit.approver.issue(cr_approval_request(manager.storage.get_cr(cr.ticket_id)), ttl_seconds=300)
        approved = manager.approve_cr(cr.ticket_id, reason="owner", credential=credential)
        assert approved.approval_channel == "signed_key"
        trust_after_approve = [
            u.trust_level for u in store.list_units(tier=KnowledgeTier.TIER_2_SYSTEM_REALITY) if cr.ticket_id in u.title
        ]
        assert trust_after_approve == [KnowledgeTrustLevel.HUMAN_APPROVED]
        manager.apply_cr(cr.ticket_id)
        trust_after_apply = [
            u.trust_level for u in store.list_units(tier=KnowledgeTier.TIER_2_SYSTEM_REALITY) if cr.ticket_id in u.title
        ]
        assert trust_after_apply == [KnowledgeTrustLevel.HUMAN_APPROVED]
