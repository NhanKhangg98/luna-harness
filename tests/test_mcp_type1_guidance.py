"""Requirement 4 / D9: MCP denial of Type-1 approval guides the agent to report and stop."""
from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from luna.adapters.mcp.server import TYPE1_MCP_GUIDANCE, LunaMCPService, create_mcp_server
from luna.core.events import EventType
from tests.ticket_helpers import force_type2_in

EXPECTED_GUIDANCE = (
    "Type-1 approval needs a human approver (Owner or Lead). Report the pending checkpoint to the Owner "
    "and stop there. The checkpoint stays in HITL_PENDING until the Owner approves it with their signing key. "
    "Do not run the approval command yourself."
)


def _service(tmp_path: Path) -> LunaMCPService:
    return LunaMCPService(
        workspace_root=tmp_path, sessions_dir=tmp_path / "sessions", tickets_dir=tmp_path / "tickets"
    )


def _type1_denial(tmp_path: Path) -> tuple[LunaMCPService, dict]:
    svc = _service(tmp_path)
    created = json.loads(svc.ticket_manage("cr", "create", title="Change Auth", description="mTLS", door_type="type_1"))
    tid = created["data"]["ticket"]["ticket_id"]
    json.loads(svc.ticket_manage("cr", "assess", ticket_id=tid, impact_summary="Breaking TLS"))
    denied = json.loads(svc.ticket_manage("cr", "approve", ticket_id=tid, reason="AI tries"))
    return svc, denied


def test_denial_names_checkpoint_status_and_required_role(tmp_path: Path) -> None:
    _, denied = _type1_denial(tmp_path)
    assert denied["ok"] is False
    err = denied["error"]
    assert err["code"] == "HUMAN_APPROVAL_REQUIRED"
    assert err["checkpoint_id"] == "cr-cr-001"
    assert err["status"] == "HITL_PENDING"
    assert err["required_role"] == "Owner or Lead"


def test_denial_hint_tells_agent_to_report_and_stop(tmp_path: Path) -> None:
    _, denied = _type1_denial(tmp_path)
    assert TYPE1_MCP_GUIDANCE == EXPECTED_GUIDANCE
    assert denied["error"]["hint"] == EXPECTED_GUIDANCE


def test_denial_does_not_suggest_running_cli_approve(tmp_path: Path) -> None:
    svc, denied = _type1_denial(tmp_path)
    text = json.dumps(denied)
    assert "luna cr approve" not in text
    assert "luna approve" not in text
    src = inspect.getsource(LunaMCPService.ticket_manage)
    assert "luna cr approve" not in src
    stored = svc.ticket_storage.get_cr("CR-001")
    assert stored.status.value == "HITL_PENDING"
    assert stored.history[-1]["details"]["denial_reason"] == "ENTRY_POINT_FORBIDDEN"
    assert any(e.event_type == EventType.APPROVAL_DENIED for e in svc.event_bus.history)


async def _ticket_tool(tmp_path: Path):
    mcp = create_mcp_server(workspace_root=tmp_path)
    tools = {t.name: t for t in await mcp.list_tools()}
    return tools["luna_ticket_manage"]


@pytest.mark.asyncio
async def test_tool_description_contains_same_guidance(tmp_path: Path) -> None:
    tool = await _ticket_tool(tmp_path)
    assert EXPECTED_GUIDANCE in (tool.description or "")


@pytest.mark.asyncio
async def test_mcp_tool_has_no_credential_parameter(tmp_path: Path) -> None:
    tool = await _ticket_tool(tmp_path)
    params = set((tool.inputSchema or {}).get("properties", {}))
    assert params
    assert not any(word in p.lower() for p in params for word in ("token", "credential", "signature", "passphrase"))


def test_mcp_type2_approve_records_unverified_mcp_channel(tmp_path: Path) -> None:
    svc = _service(tmp_path)
    # cũ → mới (1B): cũ tạo thẳng CR Type-2 qua MCP; mới MCP không tạo được Type-2 (xem
    # tests/test_door_classification_credential.py), nên lấy một CR Type-2 đời cũ rồi duyệt nó qua MCP.
    created = json.loads(svc.ticket_manage("cr", "create", title="Rename", description="internal"))
    tid = created["data"]["ticket"]["ticket_id"]
    force_type2_in(tmp_path / "tickets", tid, signed=True)  # unsigned legacy Type-2: tests/test_door_floor_session.py
    svc.ticket_manage("cr", "assess", ticket_id=tid, impact_summary="none")
    ok = json.loads(svc.ticket_manage("cr", "approve", ticket_id=tid, reason="low risk"))
    assert ok["ok"] is True
    ticket = ok["data"]["ticket"]
    assert ticket["status"] == "APPROVED"
    assert ticket["approval_channel"] == "mcp"
    assert ticket["decision_actor"] == "unknown"
    assert ticket["history"][-1]["details"]["entry_point"] == "mcp"
    assert ticket["history"][-1]["details"]["identity_verification"] == "unverified"
