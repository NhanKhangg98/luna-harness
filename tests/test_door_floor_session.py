"""1D: a CR linked to a session whose plan is Type-1 cannot be lowered to Type-2, signature or not.

The plan's classification is computed in Python (`door_signals`), so it is a fact the CR cannot argue with. The floor
is checked before the Approval_Guard is asked, so no one types a passphrase for a classification that cannot succeed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.adapters.mcp.server import LunaMCPService
from luna.cli import app
from luna.core.errors import REASON_CR_DOOR_BELOW_SESSION, InvalidInputError, TicketNotFoundError
from luna.core.events import EventBus
from luna.core.persistence import SessionStorage
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_classification_request
from luna.core.session_models import DoorClassification
from luna.core.state import SessionState
from luna.core.tickets import CRStatus, DoorType, TicketManager, TicketStorage
from tests.approval_fakes import HmacFakeApprover

RUNNER = CliRunner()
TYPE1 = "type_1_one_way"
TYPE2 = "type_2_two_way"


class World:
    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path
        self.approver = HmacFakeApprover()
        self.sessions = SessionStorage(storage_dir=tmp_path / "sessions")
        self.manager = TicketManager(
            storage=TicketStorage(tickets_dir=tmp_path / "tickets"),
            event_bus=EventBus(),
            session_storage=self.sessions,
            approval_guard=ApprovalGuard(self.approver),
        )

    def session(self, sid: str, door: str | None) -> None:
        session = SessionState(session_id=sid, title="t")
        if door is not None:
            session.artifacts.bezos_door_classification = DoorClassification(door_type=door, reasons=["r"])
        self.sessions.save(session)

    def set_door(self, sid: str, door: str) -> None:
        session = self.sessions.get(sid)
        assert session is not None
        session.artifacts.bezos_door_classification = DoorClassification(door_type=door, reasons=["r"])
        self.sessions.save(session)

    def cr(self, session_id: str | None) -> str:
        return self.manager.create_cr("Rename helper", "Internal rename only.", session_id=session_id).ticket_id

    def credential(self, ticket_id: str):
        cr = self.manager.storage.get_cr(ticket_id)
        return self.approver.issue(cr_classification_request(cr), ttl_seconds=300)

    def lower(self, ticket_id: str):
        return self.manager.assess_cr(
            ticket_id, impact_summary="x", door_type=DoorType.TYPE_2, credential=self.credential(ticket_id)
        )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_a_valid_credential_cannot_lower_a_cr_of_a_type_1_session(world: World) -> None:
    world.session("s1", TYPE1)
    tid = world.cr("s1")
    with pytest.raises(InvalidInputError) as err:
        world.lower(tid)
    assert err.value.details["reason"] == REASON_CR_DOOR_BELOW_SESSION
    assert err.value.details["session_id"] == "s1" and err.value.details["session_door"] == TYPE1
    cr = world.manager.storage.get_cr(tid)
    assert (cr.door_type, cr.status) == (DoorType.TYPE_1, CRStatus.OPEN)


def test_the_floor_is_checked_before_the_guard_is_asked(world: World) -> None:
    world.session("s1", TYPE1)
    tid = world.cr("s1")
    with pytest.raises(InvalidInputError):
        world.lower(tid)
    assert world.approver.verify_calls == 0
    history = [h["action"] for h in world.manager.storage.get_cr(tid).history]
    assert "CR_CLASSIFICATION_DENIED" not in history  # the guard was never consulted, so nothing was "denied"


def test_a_type_2_session_does_not_block_the_classification(world: World) -> None:
    world.session("s2", TYPE2)
    tid = world.cr("s2")
    assert world.lower(tid).door_type == DoorType.TYPE_2


def test_a_session_with_no_classification_yet_does_not_block(world: World) -> None:
    world.session("s3", None)
    tid = world.cr("s3")
    assert world.lower(tid).door_type == DoorType.TYPE_2


def test_the_floor_follows_the_plan_even_when_it_is_classified_after_the_cr_was_linked(world: World) -> None:
    world.session("s4", None)
    tid = world.cr("s4")
    world.set_door("s4", TYPE1)
    with pytest.raises(InvalidInputError) as err:
        world.lower(tid)
    assert err.value.details["reason"] == REASON_CR_DOOR_BELOW_SESSION


def test_a_cr_with_no_session_is_not_floored(world: World) -> None:
    assert world.lower(world.cr(None)).door_type == DoorType.TYPE_2


def test_keeping_or_raising_the_door_of_a_floored_cr_is_free(world: World) -> None:
    world.session("s1", TYPE1)
    tid = world.cr("s1")
    assert world.manager.assess_cr(tid, impact_summary="x", door_type=DoorType.TYPE_1).door_type == DoorType.TYPE_1


def test_check_door_floor_is_public_and_names_a_missing_cr(world: World) -> None:
    world.session("s1", TYPE1)
    tid = world.cr("s1")
    with pytest.raises(InvalidInputError):
        world.manager.check_door_floor(tid)
    with pytest.raises(TicketNotFoundError):
        world.manager.check_door_floor("CR-404")


def test_a_type_2_cr_cannot_be_bound_to_a_type_1_session(world: World) -> None:
    world.session("s1", TYPE1)
    tid = world.lower(world.cr(None)).ticket_id
    with pytest.raises(InvalidInputError) as err:
        world.manager.bind_session(tid, "s1")
    assert err.value.details["reason"] == REASON_CR_DOOR_BELOW_SESSION
    assert err.value.details["session_id"] == "s1"
    assert world.manager.storage.get_cr(tid).session_id is None


def test_a_type_2_cr_can_still_be_bound_to_a_type_2_session(world: World) -> None:
    world.session("s2", TYPE2)
    tid = world.lower(world.cr(None)).ticket_id
    assert world.manager.bind_session(tid, "s2").session_id == "s2"


def test_approving_a_type_2_cr_is_refused_when_its_session_became_type_1(world: World) -> None:
    world.session("s4", TYPE2)
    tid = world.lower(world.cr("s4")).ticket_id
    world.set_door("s4", TYPE1)
    with pytest.raises(InvalidInputError) as err:
        world.manager.approve_cr(tid, reason="ok")
    assert err.value.details["reason"] == REASON_CR_DOOR_BELOW_SESSION
    assert world.manager.storage.get_cr(tid).status == CRStatus.IMPACT_ASSESSED


# --------------------------------------------------------------------------------------------- MCP
def _mcp(svc: LunaMCPService, action: str, **kw: Any) -> dict[str, Any]:
    return json.loads(svc.ticket_manage("cr", action, **kw))


def _legacy_type2(w: World) -> str:
    """A Type-2 CR as v0.3.0 / v0.4.0 wrote it: declared Type-2, no classification signature in its history."""
    tid = w.cr(None)
    cr = w.manager.storage.get_cr(tid)
    cr.door_type = DoorType.TYPE_2
    cr.status = CRStatus.IMPACT_ASSESSED
    w.manager.storage.save(cr)
    return tid


def test_mcp_cannot_approve_a_legacy_type_2_cr(tmp_path: Path) -> None:
    w = World(tmp_path)
    tid = _legacy_type2(w)
    svc = LunaMCPService(workspace_root=tmp_path, sessions_dir=tmp_path / "sessions", tickets_dir=tmp_path / "tickets")
    out = _mcp(svc, "approve", ticket_id=tid, reason="ok")
    assert out["ok"] is False
    assert out["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"
    cr = w.manager.storage.get_cr(tid)
    assert cr.status == CRStatus.IMPACT_ASSESSED
    assert cr.history[-1]["action"] == "CR_APPROVAL_DENIED"


def test_the_cli_can_still_approve_a_legacy_type_2_cr(world: World) -> None:
    tid = _legacy_type2(world)
    assert world.manager.approve_cr(tid, reason="ok", entry_point="cli").status == CRStatus.APPROVED


def test_mcp_can_approve_a_type_2_cr_classified_with_a_signature(tmp_path: Path) -> None:
    w = World(tmp_path)
    tid = w.lower(w.cr(None)).ticket_id
    svc = LunaMCPService(workspace_root=tmp_path, sessions_dir=tmp_path / "sessions", tickets_dir=tmp_path / "tickets")
    out = _mcp(svc, "approve", ticket_id=tid, reason="ok")
    assert out["ok"] is True, out
    assert w.manager.storage.get_cr(tid).status == CRStatus.APPROVED


def test_mcp_cannot_lower_a_floored_cr(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.session("s1", TYPE1)
    svc = LunaMCPService(workspace_root=tmp_path, sessions_dir=tmp_path / "sessions", tickets_dir=tmp_path / "tickets")
    tid = _mcp(svc, "create", title="t", description="d", session_id="s1")["data"]["ticket"]["ticket_id"]
    out = _mcp(svc, "assess", ticket_id=tid, impact_summary="x", door_type="type_2")
    assert out["ok"] is False
    assert out["error"]["reason"] == REASON_CR_DOOR_BELOW_SESSION
    assert w.manager.storage.get_cr(tid).door_type == DoorType.TYPE_1


# --------------------------------------------------------------------------------------------- CLI
@pytest.fixture
def cli_world(tmp_path: Path, signing_kit, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    monkeypatch.delenv("LUNA_APPROVAL_TOKEN", raising=False)
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: signing_kit.approver)
    return World(tmp_path)


def test_the_cli_refuses_before_asking_for_a_passphrase(cli_world: World, signing_kit) -> None:
    cli_world.session("s1", TYPE1)
    tid = cli_world.cr("s1")
    res = RUNNER.invoke(app, ["cr", "assess", tid, "--impact", "x", "--door", "type_2", "--json"])
    assert res.exit_code == 1, res.stdout
    payload = json.loads(res.stdout[res.stdout.index("{") :])
    assert payload["error"]["details"]["reason"] == REASON_CR_DOOR_BELOW_SESSION
    assert signing_kit.reader.prompts == [], "the approver was asked for a passphrase for a refused classification"
    assert cli_world.manager.storage.get_cr(tid).door_type == DoorType.TYPE_1


def test_the_cli_explains_the_refusal_in_vietnamese(cli_world: World) -> None:
    cli_world.session("s1", TYPE1)
    tid = cli_world.cr("s1")
    res = RUNNER.invoke(app, ["cr", "assess", tid, "--impact", "x", "--door", "type_2"])
    assert res.exit_code == 1
    assert "gắn với phiên 's1'" in " ".join(res.stdout.split())
    assert "kể cả có chữ ký" in " ".join(res.stdout.split())


def test_presign_classify_refuses_to_sign_for_a_floored_cr(cli_world: World, signing_kit) -> None:
    cli_world.session("s1", TYPE1)
    tid = cli_world.cr("s1")
    res = RUNNER.invoke(app, ["approver", "presign", "classify", tid])
    assert res.exit_code == 1
    assert signing_kit.reader.prompts == []
    assert "luna-appr-v1." not in res.stdout  # no token was printed


def test_the_cli_still_lowers_a_cr_of_a_type_2_session(cli_world: World) -> None:
    cli_world.session("s2", TYPE2)
    tid = cli_world.cr("s2")
    res = RUNNER.invoke(app, ["cr", "assess", tid, "--impact", "x", "--door", "type_2", "--json"])
    assert res.exit_code == 0, res.stdout
    assert cli_world.manager.storage.get_cr(tid).door_type == DoorType.TYPE_2
