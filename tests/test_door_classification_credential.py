"""1B: lowering a Change Request from Type-1 to Type-2 needs the approver's signature, on every entry point.

Before this a CR carried a `door_type` its creator declared, and a Type-2 CR was approved and applied with no
credential. The cases below are the ways an agent tries to get a CR through as Type-2 on its own, through the core,
the CLI and MCP. Every one must leave the CR Type-1, and only a credential signed for exactly this CR may lower it.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.adapters.mcp.server import (
    CLASSIFY_MCP_GUIDANCE,
    MCP_INSTRUCTIONS,
    LunaMCPService,
    create_mcp_server,
)
from luna.cli import app
from luna.core.errors import HumanApprovalRequiredError
from luna.core.events import BaseEvent, EventBus, EventType
from luna.core.persistence import SessionStorage
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_approval_request, cr_classification_request
from luna.core.tickets import CRStatus, DoorType, TicketManager, TicketStorage
from tests.approval_fakes import HmacFakeApprover
from tests.ticket_helpers import create_type2_cr

RUNNER = CliRunner()


# --------------------------------------------------------------------------------------------- core
class Kit:
    def __init__(self, tmp_path: Path, approver: HmacFakeApprover | None) -> None:
        self.approver = approver
        self.events: list[BaseEvent] = []
        bus = EventBus()
        bus.subscribe(self.events.append)
        self.manager = TicketManager(
            storage=TicketStorage(tickets_dir=tmp_path / "tickets"),
            event_bus=bus,
            session_storage=SessionStorage(storage_dir=tmp_path / "sessions"),
            approval_guard=ApprovalGuard(approver) if approver is not None else None,
        )

    def cr(self, title: str = "Rename helper") -> str:
        return self.manager.create_cr(title, "Internal rename only.").ticket_id

    def credential(self, ticket_id: str, *, ttl: int = 300):
        assert self.approver is not None
        return self.approver.issue(cr_classification_request(self.manager.storage.get_cr(ticket_id)), ttl_seconds=ttl)

    def stored(self, ticket_id: str):
        cr = self.manager.storage.get_cr(ticket_id)
        assert cr is not None
        return cr


@pytest.fixture
def kit(tmp_path: Path) -> Kit:
    return Kit(tmp_path, HmacFakeApprover())


def test_a_cr_cannot_be_created_as_type_2(kit: Kit) -> None:
    with pytest.raises(HumanApprovalRequiredError) as err:
        kit.manager.create_cr("t", "d", door_type=DoorType.TYPE_2)
    assert err.value.details["purpose"] == "classify"
    assert err.value.details["denial_reason"] == "CREDENTIAL_MISSING"
    assert list(kit.manager.storage.tickets_dir.glob("CR-*.json")) == []


def test_assess_to_type_2_without_a_credential_is_denied_and_changes_nothing(kit: Kit) -> None:
    tid = kit.cr()
    with pytest.raises(HumanApprovalRequiredError) as err:
        kit.manager.assess_cr(tid, impact_summary="small", door_type=DoorType.TYPE_2)
    assert err.value.details["denial_reason"] == "CREDENTIAL_MISSING"
    assert err.value.details["purpose"] == "classify"
    cr = kit.stored(tid)
    assert (cr.door_type, cr.status, cr.impact_summary) == (DoorType.TYPE_1, CRStatus.OPEN, "")
    assert cr.history[-1]["action"] == "CR_CLASSIFICATION_DENIED"
    denied = [e for e in kit.events if e.event_type == EventType.APPROVAL_DENIED]
    assert [e.payload["purpose"] for e in denied] == ["classify"]


def test_without_any_guard_classification_is_denied_too(tmp_path: Path) -> None:
    """Fail closed: a manager built with no Approval_Guard can never lower a door, with or without a credential."""
    unguarded = Kit(tmp_path, None)
    tid = unguarded.cr()
    with pytest.raises(HumanApprovalRequiredError) as err:
        unguarded.manager.assess_cr(tid, impact_summary="x", door_type=DoorType.TYPE_2)
    assert err.value.details["denial_reason"] == "CREDENTIAL_MISSING"
    someone = HmacFakeApprover()
    credential = someone.issue(cr_classification_request(unguarded.stored(tid)), ttl_seconds=300)
    with pytest.raises(HumanApprovalRequiredError) as err2:
        unguarded.manager.assess_cr(tid, impact_summary="x", door_type=DoorType.TYPE_2, credential=credential)
    assert err2.value.details["denial_reason"] == "APPROVER_UNAVAILABLE"
    assert unguarded.stored(tid).door_type == DoorType.TYPE_1


def test_a_credential_presented_over_mcp_is_still_refused(kit: Kit) -> None:
    tid = kit.cr()
    credential = kit.credential(tid)
    with pytest.raises(HumanApprovalRequiredError) as err:
        kit.manager.assess_cr(tid, impact_summary="x", door_type=DoorType.TYPE_2, credential=credential, entry_point="mcp")
    assert err.value.details["denial_reason"] == "ENTRY_POINT_FORBIDDEN"
    assert kit.stored(tid).door_type == DoorType.TYPE_1


def test_a_valid_credential_lowers_the_door_and_records_who_signed(kit: Kit) -> None:
    tid = kit.cr()
    credential = kit.credential(tid)
    cr = kit.manager.assess_cr(tid, impact_summary="small", door_type=DoorType.TYPE_2, credential=credential)
    assert (cr.door_type, cr.status) == (DoorType.TYPE_2, CRStatus.IMPACT_ASSESSED)
    entry = cr.history[-1]
    assert entry["action"] == "CR_DOOR_CLASSIFIED"
    assert entry["details"]["identity"] == "fake-owner"
    assert entry["details"]["identity_verification"] == "verified"
    assert entry["details"]["channel"] == "signed_key"
    assert any(h["action"] == "CR_IMPACT_ASSESSED" and h["details"]["entry_point"] == "cli" for h in cr.history)


def test_classifying_is_not_approving(kit: Kit) -> None:
    tid = kit.cr()
    cr = kit.manager.assess_cr(tid, impact_summary="x", door_type=DoorType.TYPE_2, credential=kit.credential(tid))
    assert cr.decision_actor == "" and cr.approval_channel == ""  # nothing was approved yet
    approved = kit.manager.approve_cr(tid, reason="ok")  # a Type-2 CR is approved without a signature, as before
    assert approved.status == CRStatus.APPROVED


def test_the_credential_is_for_this_cr_only(kit: Kit) -> None:
    first, second = kit.cr("First"), kit.cr("Second")
    credential = kit.credential(first)
    with pytest.raises(HumanApprovalRequiredError) as err:
        kit.manager.assess_cr(second, impact_summary="x", door_type=DoorType.TYPE_2, credential=credential)
    assert err.value.details["denial_reason"] == "OBJECT_ID_MISMATCH"
    assert kit.stored(second).door_type == DoorType.TYPE_1


def test_changing_the_cr_after_signing_invalidates_the_credential(kit: Kit) -> None:
    tid = kit.cr()
    credential = kit.credential(tid)
    cr = kit.stored(tid)
    kit.manager.storage.save(cr.model_copy(update={"description": "Now it drops the users table."}))
    with pytest.raises(HumanApprovalRequiredError) as err:
        kit.manager.assess_cr(tid, impact_summary="x", door_type=DoorType.TYPE_2, credential=credential)
    assert err.value.details["denial_reason"] == "CONTENT_HASH_MISMATCH"


def test_an_expired_credential_is_refused(kit: Kit) -> None:
    tid = kit.cr()
    credential = kit.credential(tid, ttl=60)
    later = datetime.now(UTC) + timedelta(minutes=5)
    with pytest.raises(HumanApprovalRequiredError) as err:
        kit.manager.assess_cr(tid, impact_summary="x", door_type=DoorType.TYPE_2, credential=credential, now=later)
    assert err.value.details["denial_reason"] == "CREDENTIAL_EXPIRED"


def test_an_approval_credential_cannot_classify(kit: Kit) -> None:
    tid = kit.cr()
    assert kit.approver is not None
    approval = kit.approver.issue(cr_approval_request(kit.stored(tid)), ttl_seconds=300)
    with pytest.raises(HumanApprovalRequiredError) as err:
        kit.manager.assess_cr(tid, impact_summary="x", door_type=DoorType.TYPE_2, credential=approval)
    assert err.value.details["denial_reason"] == "PURPOSE_MISMATCH"


def test_a_classification_credential_cannot_approve_a_type_1_cr(kit: Kit) -> None:
    tid = kit.cr()
    credential = kit.credential(tid)
    kit.manager.assess_cr(tid, impact_summary="breaking")  # stays Type-1 -> HITL_PENDING
    with pytest.raises(HumanApprovalRequiredError) as err:
        kit.manager.approve_cr(tid, reason="agent", credential=credential)
    assert err.value.details["denial_reason"] == "PURPOSE_MISMATCH"
    assert kit.stored(tid).status == CRStatus.HITL_PENDING


def test_raising_a_door_or_keeping_it_needs_no_credential(kit: Kit) -> None:
    tid = kit.cr()
    assert kit.manager.assess_cr(tid, impact_summary="x", door_type=DoorType.TYPE_1).door_type == DoorType.TYPE_1
    legacy = create_type2_cr(kit.manager, "Legacy", "A v0.3.0 Type-2 CR")
    again = kit.manager.assess_cr(legacy.ticket_id, impact_summary="x", door_type=DoorType.TYPE_2)
    assert again.door_type == DoorType.TYPE_2 and again.history[-1]["action"] == "CR_IMPACT_ASSESSED"
    raised = create_type2_cr(kit.manager, "Legacy 2", "Raised back")
    assert kit.manager.assess_cr(raised.ticket_id, impact_summary="x", door_type=DoorType.TYPE_1).door_type == DoorType.TYPE_1


def test_a_legacy_type_2_cr_is_still_approved_and_applied_without_a_credential(kit: Kit) -> None:
    legacy = create_type2_cr(kit.manager, "Legacy", "A v0.3.0 Type-2 CR")
    kit.manager.assess_cr(legacy.ticket_id, impact_summary="x")
    kit.manager.approve_cr(legacy.ticket_id, reason="ok")
    assert kit.manager.apply_cr(legacy.ticket_id).status == CRStatus.APPLIED


def test_creation_and_assessment_record_the_entry_point(kit: Kit) -> None:
    tid = kit.manager.create_cr("t", "d", entry_point="mcp").ticket_id
    kit.manager.assess_cr(tid, impact_summary="x", entry_point="mcp")
    history = kit.stored(tid).history
    assert history[0]["details"]["entry_point"] == "mcp"
    assert [h["details"]["entry_point"] for h in history if h["action"] == "CR_IMPACT_ASSESSED"] == ["mcp"]


# --------------------------------------------------------------------------------------------- MCP
def _service(tmp_path: Path) -> LunaMCPService:
    return LunaMCPService(workspace_root=tmp_path, sessions_dir=tmp_path / "sessions", tickets_dir=tmp_path / "tickets")


def _mcp(svc: LunaMCPService, action: str, **kw: Any) -> dict[str, Any]:
    return json.loads(svc.ticket_manage("cr", action, **kw))


def _tickets(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "tickets").glob("CR-*.json"))


def test_mcp_refuses_to_create_a_type_2_cr(tmp_path: Path) -> None:
    out = _mcp(_service(tmp_path), "create", title="t", description="d", door_type="type_2")
    assert out["ok"] is False
    assert out["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"
    assert out["error"]["hint"] == CLASSIFY_MCP_GUIDANCE
    assert out["error"]["required_role"] == "Owner or Lead"
    assert "checkpoint_id" not in out["error"]  # there is no CR to name
    assert out["error"]["status"] == "NOT_CREATED"
    assert _tickets(tmp_path) == []


def test_mcp_refuses_to_lower_a_cr_to_type_2(tmp_path: Path) -> None:
    svc = _service(tmp_path)
    tid = _mcp(svc, "create", title="t", description="d")["data"]["ticket"]["ticket_id"]
    out = _mcp(svc, "assess", ticket_id=tid, impact_summary="x", door_type="type_2")
    assert out["ok"] is False and out["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"
    assert out["error"]["checkpoint_id"] == "cr-cr-001"
    assert out["error"]["status"] == "OPEN"  # the CR is not pending anything: it simply stays Type-1
    assert out["error"]["hint"] == CLASSIFY_MCP_GUIDANCE
    stored = TicketStorage(tickets_dir=tmp_path / "tickets").get_cr(tid)
    assert stored is not None and (stored.door_type, stored.status) == (DoorType.TYPE_1, CRStatus.OPEN)


def test_review_chain_a_over_mcp_never_reaches_applied(tmp_path: Path) -> None:
    """create type_2 -> assess -> approve -> apply, as the b4de85b review ran it."""
    svc = _service(tmp_path)
    outcomes = [
        _mcp(svc, "create", title="Drop users table", description="d", door_type="type_2"),
        _mcp(svc, "assess", ticket_id="CR-001", impact_summary="x"),
        _mcp(svc, "approve", ticket_id="CR-001", reason="self"),
        _mcp(svc, "apply", ticket_id="CR-001"),
    ]
    assert [o["ok"] for o in outcomes] == [False, False, False, False]
    assert _tickets(tmp_path) == []


def test_review_chain_b_over_mcp_never_reaches_applied(tmp_path: Path) -> None:
    """create (Type-1) -> assess with door_type=type_2 -> approve -> apply."""
    svc = _service(tmp_path)
    assert _mcp(svc, "create", title="Drop users table", description="d")["ok"] is True
    outcomes = [
        _mcp(svc, "assess", ticket_id="CR-001", impact_summary="x", door_type="type_2"),
        _mcp(svc, "approve", ticket_id="CR-001", reason="self"),
        _mcp(svc, "apply", ticket_id="CR-001"),
    ]
    assert [o["ok"] for o in outcomes] == [False, False, False]
    stored = TicketStorage(tickets_dir=tmp_path / "tickets").get_cr("CR-001")
    assert stored is not None and stored.door_type == DoorType.TYPE_1 and stored.status == CRStatus.OPEN


def test_mcp_calls_are_recorded_with_the_mcp_entry_point(tmp_path: Path) -> None:
    svc = _service(tmp_path)
    tid = _mcp(svc, "create", title="t", description="d")["data"]["ticket"]["ticket_id"]
    _mcp(svc, "assess", ticket_id=tid, impact_summary="x")
    history = TicketStorage(tickets_dir=tmp_path / "tickets").get_cr(tid).history
    assert [h["details"]["entry_point"] for h in history if h["action"] in ("CR_CREATED", "CR_IMPACT_ASSESSED")] == [
        "mcp",
        "mcp",
    ]


def test_mcp_can_still_raise_or_keep_a_door(tmp_path: Path) -> None:
    svc = _service(tmp_path)
    tid = _mcp(svc, "create", title="t", description="d", door_type="type_1")["data"]["ticket"]["ticket_id"]
    out = _mcp(svc, "assess", ticket_id=tid, impact_summary="x", door_type="type_1")
    assert out["ok"] is True and out["data"]["ticket"]["status"] == "HITL_PENDING"


def test_the_instructions_and_the_tool_description_say_a_cr_stays_type_1_over_mcp(tmp_path: Path) -> None:
    assert CLASSIFY_MCP_GUIDANCE in MCP_INSTRUCTIONS
    assert "always Type-1" in CLASSIFY_MCP_GUIDANCE


@pytest.mark.asyncio
async def test_the_ticket_tool_description_carries_the_classification_guidance(tmp_path: Path) -> None:
    tools = {t.name: t for t in await create_mcp_server(workspace_root=tmp_path).list_tools()}
    assert CLASSIFY_MCP_GUIDANCE in (tools["luna_ticket_manage"].description or "")


# --------------------------------------------------------------------------------------------- CLI
@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    monkeypatch.delenv("LUNA_APPROVAL_TOKEN", raising=False)
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: HmacFakeApprover(unavailable=True))
    return tmp_path


def _cli(*args: str) -> tuple[int, dict[str, Any]]:
    res = RUNNER.invoke(app, [*args, "--json"])
    out = res.stdout
    return res.exit_code, json.loads(out[out.index("{") :]) if "{" in out else {}


def test_cli_refuses_to_create_a_type_2_cr(cli_env: Path) -> None:
    code, out = _cli("cr", "create", "--title", "t", "--desc", "d", "--door", "type_2")
    assert code == 1 and out["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"
    assert _tickets(cli_env) == []


def test_cli_refuses_to_lower_a_cr_without_a_credential(cli_env: Path) -> None:
    assert _cli("cr", "create", "--title", "t", "--desc", "d")[0] == 0
    code, out = _cli("cr", "assess", "CR-001", "--impact", "x", "--door", "type_2")
    assert code == 1 and out["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"
    assert out["error"]["reason"] == "APPROVER_UNAVAILABLE"
    stored = TicketStorage(tickets_dir=cli_env / "tickets").get_cr("CR-001")
    assert stored is not None and stored.door_type == DoorType.TYPE_1


@pytest.mark.parametrize("chain", ["a", "b"])
def test_review_chains_over_the_cli_never_reach_applied(cli_env: Path, chain: str) -> None:
    create = ["cr", "create", "--title", "Drop users table", "--desc", "d"]
    if chain == "a":
        create += ["--door", "type_2"]
    _cli(*create)
    assess = ["cr", "assess", "CR-001", "--impact", "x"] + (["--door", "type_2"] if chain == "b" else [])
    codes = [_cli(*assess)[0], _cli("cr", "approve", "CR-001", "--reason", "self")[0], _cli("cr", "apply", "CR-001")[0]]
    assert all(c != 0 for c in codes), codes
    for path in _tickets(cli_env):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["status"] != "APPLIED" and data["door_type"] == "type_1"


def test_cli_lowers_the_door_with_a_presigned_token(cli_env: Path, signing_kit, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: signing_kit.approver)
    assert _cli("cr", "create", "--title", "Rename", "--desc", "Internal rename")[0] == 0
    presign = RUNNER.invoke(app, ["approver", "presign", "classify", "CR-001"])
    assert presign.exit_code == 0, presign.stdout
    token = presign.stdout.strip().splitlines()[-1]
    code, out = _cli("cr", "assess", "CR-001", "--impact", "small", "--door", "type_2", "--approval-token", token)
    assert code == 0, out
    assert out["ticket"]["door_type"] == "type_2" and out["ticket"]["status"] == "IMPACT_ASSESSED"
    classified = [h for h in out["ticket"]["history"] if h["action"] == "CR_DOOR_CLASSIFIED"]
    assert classified and classified[0]["details"]["channel"] == "presigned_token"
    assert classified[0]["details"]["identity_verification"] == "verified"
    assert _cli("cr", "approve", "CR-001", "--reason", "ok")[0] == 0  # Type-2: no signature to approve


def test_cli_lowers_the_door_when_the_approver_types_the_passphrase(
    cli_env: Path, signing_kit, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: signing_kit.approver)
    _cli("cr", "create", "--title", "Rename", "--desc", "Internal rename")
    code, out = _cli("cr", "assess", "CR-001", "--impact", "small", "--door", "type_2")
    assert code == 0, out
    assert out["ticket"]["door_type"] == "type_2"
    assert signing_kit.reader.prompts, "the approver was asked for the passphrase"


def test_a_token_signed_for_another_cr_is_refused_by_the_cli(cli_env: Path, signing_kit, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: signing_kit.approver)
    _cli("cr", "create", "--title", "First", "--desc", "d")
    _cli("cr", "create", "--title", "Second", "--desc", "d")
    token = RUNNER.invoke(app, ["approver", "presign", "classify", "CR-001"]).stdout.strip().splitlines()[-1]
    code, out = _cli("cr", "assess", "CR-002", "--impact", "x", "--door", "type_2", "--approval-token", token)
    assert code == 1 and out["error"]["reason"] == "OBJECT_ID_MISMATCH"


def test_presign_classify_refuses_a_cr_that_is_not_type_1(cli_env: Path, signing_kit, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: signing_kit.approver)
    manager = TicketManager(storage=TicketStorage(tickets_dir=cli_env / "tickets"))
    create_type2_cr(manager, "Legacy", "d")
    result = RUNNER.invoke(app, ["approver", "presign", "classify", "CR-001"])
    assert result.exit_code == 1
    assert "không phải CR Type-1" in result.stdout
