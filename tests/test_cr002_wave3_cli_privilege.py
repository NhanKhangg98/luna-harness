"""Wave 3 Tests for CR-002: CLI vs MCP Privilege Hardening (`human_auth`) & Audit Transparency."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.core.security.human_auth import (
    CLI_CHANNEL_NON_INTERACTIVE,
    CLI_CHANNEL_TTY,
    detect_cli_channel,
    enforce_type1_cli_approval,
    resolve_default_cli_actor,
)
from luna.core.tickets import DoorType, TicketManager, TicketStorage

runner = CliRunner()


def test_human_auth_channel_and_default_actor_separation() -> None:
    assert detect_cli_channel(stdin_is_tty=True) == CLI_CHANNEL_TTY
    assert detect_cli_channel(stdin_is_tty=False) == CLI_CHANNEL_NON_INTERACTIVE

    # No silent `actor="Lead"` spoofing on non-TTY shells
    assert resolve_default_cli_actor(None, stdin_is_tty=False) == "AI-Agent"
    assert resolve_default_cli_actor(None, stdin_is_tty=True) == "Lead"
    assert resolve_default_cli_actor("Lukas", stdin_is_tty=False) == "Lukas"


def test_enforce_type1_cli_approval_matrix() -> None:
    # 1. Non-TTY Type-1 without human_signoff -> BLOCKED
    with pytest.raises(PermissionError, match="HUMAN_APPROVAL_REQUIRED"):
        enforce_type1_cli_approval("CR-002", door_type="type_1", stdin_is_tty=False, strict_tty=False)

    # 2. Strict TTY mode blocks non-TTY Type-1 EVEN WITH human_signoff
    with pytest.raises(PermissionError, match="LUNA_STRICT_TTY_APPROVAL"):
        enforce_type1_cli_approval(
            "CR-002",
            door_type="type_1",
            human_signoff="Owner approved in chat",
            stdin_is_tty=False,
            strict_tty=True,
        )

    # 3. Non-TTY Type-1 with human_signoff (non-strict) -> ALLOWED with transparent channel + DLP redaction
    synthetic_secret = "sk-" + "a" * 28
    actor, channel, signoff = enforce_type1_cli_approval(
        "CR-002",
        door_type="type_1",
        human_signoff=f"Owner approved with key {synthetic_secret}",
        stdin_is_tty=False,
        strict_tty=False,
    )
    assert actor == "AI-Agent"
    assert channel == CLI_CHANNEL_NON_INTERACTIVE
    assert synthetic_secret not in signoff
    assert "Owner approved" in signoff

    # 4. Interactive TTY Type-1 -> ALLOWED with Lead default
    actor_tty, channel_tty, _ = enforce_type1_cli_approval(
        "CR-002",
        door_type="type_1",
        stdin_is_tty=True,
        strict_tty=True,
    )
    assert actor_tty == "Lead"
    assert channel_tty == CLI_CHANNEL_TTY

    # 5. Type-2 CR on non-TTY without signoff -> ALLOWED
    actor_t2, channel_t2, _ = enforce_type1_cli_approval(
        "CR-003",
        door_type="type_2",
        stdin_is_tty=False,
        strict_tty=True,
    )
    assert actor_t2 == "AI-Agent"
    assert channel_t2 == CLI_CHANNEL_NON_INTERACTIVE


def test_cli_cr_assess_and_approve_privilege_enforcement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tickets_dir = tmp_path / "tickets"
    sessions_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tickets_dir))
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions_dir))
    monkeypatch.delenv("LUNA_STRICT_TTY_APPROVAL", raising=False)

    tm = TicketManager(storage=TicketStorage(tickets_dir))
    cr = tm.create_cr("Type-1 Security CR", "Harden CLI approval", door_type=DoorType.TYPE_1)

    # 1. `luna cr assess` in non-TTY defaults to AI-Agent (not Lead) and exits 2 (HITL_PENDING)
    r_assess = runner.invoke(app, ["cr", "assess", cr.ticket_id, "--impact", "Touches CLI security boundary"])
    assert r_assess.exit_code == 2, r_assess.stdout
    assessed = TicketStorage(tickets_dir).get_cr(cr.ticket_id)
    assert assessed is not None
    assert assessed.history[-1]["actor"] == "AI-Agent"

    # 2. `luna cr approve` on Type-1 in non-TTY without --human-signoff -> BLOCKED (HUMAN_APPROVAL_REQUIRED)
    r_block = runner.invoke(
        app,
        ["cr", "approve", cr.ticket_id, "--reason", "AI trying to self-approve", "--json"],
    )
    assert r_block.exit_code == 1
    err_payload = json.loads(r_block.stdout)
    assert err_payload["ok"] is False
    assert err_payload["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"

    # 3. Strict TTY mode blocks even with --human-signoff
    monkeypatch.setenv("LUNA_STRICT_TTY_APPROVAL", "1")
    r_strict = runner.invoke(
        app,
        [
            "cr",
            "approve",
            cr.ticket_id,
            "--reason",
            "Approved",
            "--human-signoff",
            "Owner Lukas confirmed",
            "--json",
        ],
    )
    assert r_strict.exit_code == 1
    assert json.loads(r_strict.stdout)["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"

    # 4. Non-strict with explicit --human-signoff succeeds and records transparent audit trail
    monkeypatch.delenv("LUNA_STRICT_TTY_APPROVAL", raising=False)
    r_ok = runner.invoke(
        app,
        [
            "cr",
            "approve",
            cr.ticket_id,
            "--reason",
            "Owner approved Gate 3",
            "--human-signoff",
            "Owner Lukas replied approve in chat",
        ],
    )
    assert r_ok.exit_code == 0, r_ok.stdout

    approved = TicketStorage(tickets_dir).get_cr(cr.ticket_id)
    assert approved is not None
    assert approved.status.value == "APPROVED"
    assert approved.approval_channel == CLI_CHANNEL_NON_INTERACTIVE
    assert approved.human_signoff_ref == "Owner Lukas replied approve in chat"

    # 5. `luna cr show` renders channel & sign-off ref
    r_show = runner.invoke(app, ["cr", "show", cr.ticket_id])
    assert r_show.exit_code == 0, r_show.stdout
    assert CLI_CHANNEL_NON_INTERACTIVE in r_show.stdout
    assert "Owner Lukas replied approve in chat" in r_show.stdout
