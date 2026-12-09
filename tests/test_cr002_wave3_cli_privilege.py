"""Wave 3 Tests for CR-002: CLI vs MCP Privilege Hardening & Audit Transparency.

Rewritten in Wave A (task 4.4): `human_auth` (TTY detection, default actor `Lead`,
`--human-signoff` as approval evidence) is gone. Type-1 approval now needs an
Approval_Credential verified by the Approval_Guard.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.cli import app
from luna.core.errors import HumanApprovalRequiredError
from luna.core.ports.approver import encode_token
from luna.core.security.approval_audit import build_audit_record
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_approval_request
from luna.core.tickets import CRStatus, DoorType, TicketManager, TicketStorage
from tests.approval_fakes import ConstantSecretReader, FakeSecretReader
from tests.conftest import TEST_PASSPHRASE

# cũ → mới (1B): cũ `create_cr(door_type=TYPE_2)` tạo thẳng CR Type-2; mới điều đó cần chữ ký người duyệt,
# nên test (không nói về phân loại) lấy một CR Type-2 đời cũ qua `create_type2_cr`.
from tests.ticket_helpers import create_type2_cr

runner = CliRunner()


class _Stdin:
    def __init__(self, tty: bool) -> None:
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


@pytest.mark.parametrize("tty", [True, False])
def test_human_auth_channel_and_default_actor_separation(tty: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    # cũ -> mới (task 4.4): cũ TTY cho actor `Lead`, non-TTY cho `AI-Agent`;
    # mới không có credential thì danh tính là `unknown`, kênh `cli_unverified`, bất kể TTY.
    monkeypatch.setattr(sys, "stdin", _Stdin(tty))
    record = build_audit_record(outcome="approved", entry_point="cli")
    assert record.identity == "unknown"
    assert record.channel == "cli_unverified"
    assert record.identity_verification == "unverified"
    named = build_audit_record(outcome="approved", entry_point="cli", claimed_name="Lukas")
    assert named.identity == "unknown"
    assert named.claimed_name == "Lukas"


def test_enforce_type1_cli_approval_matrix(tmp_path: Path, signing_kit, monkeypatch: pytest.MonkeyPatch) -> None:
    # cũ -> mới (task 4.4): cũ TTY được duyệt với `Lead`, non-TTY kèm `--human-signoff` được duyệt;
    # mới cả hai bị từ chối khi không có credential; chỉ credential hợp lệ được chấp nhận; Type_2 không cần credential.
    manager = TicketManager(storage=TicketStorage(tmp_path / "tickets"), approval_guard=ApprovalGuard(signing_kit.approver))
    cr = manager.create_cr("Type-1", "Desc", door_type=DoorType.TYPE_1)
    cr = manager.assess_cr(cr.ticket_id, impact_summary="Impact")

    monkeypatch.setattr(sys, "stdin", _Stdin(True))
    with pytest.raises(HumanApprovalRequiredError):
        manager.approve_cr(cr.ticket_id, reason="TTY only", claimed_name="Lead")
    monkeypatch.setattr(sys, "stdin", _Stdin(False))
    synthetic_secret = "sk-" + "a" * 28
    with pytest.raises(HumanApprovalRequiredError):
        manager.approve_cr(
            cr.ticket_id, reason="signoff only", claimed_signoff=f"Owner approved with key {synthetic_secret}"
        )
    stored = manager.storage.get_cr(cr.ticket_id)
    assert stored.status == CRStatus.HITL_PENDING
    assert synthetic_secret not in json.dumps(stored.model_dump(mode="json"))

    credential = signing_kit.approver.issue(cr_approval_request(stored), ttl_seconds=300)
    approved = manager.approve_cr(cr.ticket_id, reason="signed", credential=credential)
    assert approved.status == CRStatus.APPROVED
    assert approved.decision_actor == "lukas"

    t2 = create_type2_cr(manager, "Type-2", "Desc")
    manager.assess_cr(t2.ticket_id, impact_summary="none")
    assert manager.approve_cr(t2.ticket_id, reason="low risk").status == CRStatus.APPROVED


def test_cli_cr_assess_and_approve_privilege_enforcement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, signing_kit
) -> None:
    tickets_dir = tmp_path / "tickets"
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tickets_dir))
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))
    monkeypatch.delenv("LUNA_STRICT_TTY_APPROVAL", raising=False)
    monkeypatch.delenv("LUNA_APPROVAL_TOKEN", raising=False)
    # The CLI's console reader has no one typing: every interactive attempt fails.
    signing_kit.approver.secret_reader = FakeSecretReader()
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: signing_kit.approver)

    tm = TicketManager(storage=TicketStorage(tickets_dir))
    cr = tm.create_cr("Type-1 Security CR", "Harden CLI approval", door_type=DoorType.TYPE_1)

    # 1. cũ -> mới (Owner 2026-12-04): cũ actor mặc định `AI-Agent` khi non-TTY; mới mặc định `unknown`,
    #    giá trị --actor chỉ vào trường tự khai. Exit 2 (HITL_PENDING) giữ nguyên.
    r_assess = runner.invoke(
        app, ["cr", "assess", cr.ticket_id, "--impact", "Touches CLI security boundary", "--actor", "Lukas"]
    )
    assert r_assess.exit_code == 2, r_assess.stdout
    assessed = TicketStorage(tickets_dir).get_cr(cr.ticket_id)
    assert assessed is not None
    assert assessed.history[-1]["actor"] == "unknown"
    assert assessed.history[-2]["details"]["claimed_name"] == "Lukas"

    # 2. `luna cr approve` on Type-1 without credential -> BLOCKED (HUMAN_APPROVAL_REQUIRED)
    r_block = runner.invoke(app, ["cr", "approve", cr.ticket_id, "--reason", "AI trying to self-approve", "--json"])
    assert r_block.exit_code == 1
    err_payload = json.loads(r_block.stdout)
    assert err_payload["ok"] is False
    assert err_payload["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"
    assert err_payload["error"]["reason"] == "APPROVER_UNAVAILABLE"

    # 3. Legacy strict-TTY switch: accepted, no effect, one warning line (still denied without credential)
    monkeypatch.setenv("LUNA_STRICT_TTY_APPROVAL", "1")
    r_strict = runner.invoke(
        app,
        ["cr", "approve", cr.ticket_id, "--reason", "Approved", "--human-signoff", "Owner Lukas confirmed", "--json"],
    )
    assert r_strict.exit_code == 1
    assert json.loads(r_strict.stdout)["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"
    assert "LUNA_STRICT_TTY_APPROVAL" in r_strict.stderr

    # 4. cũ -> mới (task 4.4): cũ --human-signoff (không strict) exit 0, approval_channel == cli_non_interactive;
    #    mới exit 1 với HUMAN_APPROVAL_REQUIRED, rồi --approval-token hợp lệ exit 0 với kênh presigned_token.
    monkeypatch.delenv("LUNA_STRICT_TTY_APPROVAL", raising=False)
    r_signoff = runner.invoke(
        app,
        [
            "cr", "approve", cr.ticket_id, "--reason", "Owner approved Gate 3",
            "--human-signoff", "Owner Lukas replied approve in chat",
        ],
    )
    assert r_signoff.exit_code == 1, r_signoff.stdout
    assert "HUMAN_APPROVAL_REQUIRED" in r_signoff.stdout
    assert TicketStorage(tickets_dir).get_cr(cr.ticket_id).status == CRStatus.HITL_PENDING

    signing_kit.approver.secret_reader = ConstantSecretReader(TEST_PASSPHRASE)
    token = encode_token(
        signing_kit.approver.issue(cr_approval_request(TicketStorage(tickets_dir).get_cr(cr.ticket_id)), ttl_seconds=3600)
    )
    signing_kit.approver.secret_reader = FakeSecretReader()
    r_ok = runner.invoke(
        app,
        [
            "cr", "approve", cr.ticket_id, "--reason", "Owner approved Gate 3",
            "--human-signoff", "Owner Lukas replied approve in chat", "--approval-token", token,
        ],
    )
    assert r_ok.exit_code == 0, r_ok.stdout

    approved = TicketStorage(tickets_dir).get_cr(cr.ticket_id)
    assert approved is not None
    assert approved.status.value == "APPROVED"
    assert approved.approval_channel == "presigned_token"
    assert approved.decision_actor == "lukas"
    assert approved.human_signoff_ref == "Owner Lukas replied approve in chat"

    # 5. `luna cr show` still renders the recorded channel & self-declared sign-off ref
    r_show = runner.invoke(app, ["cr", "show", cr.ticket_id])
    assert r_show.exit_code == 0, r_show.stdout
    assert "presigned_token" in r_show.stdout
    assert "Owner Lukas replied approve in chat" in r_show.stdout
