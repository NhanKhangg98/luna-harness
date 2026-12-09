"""Luna_CLI approval paths: `luna approve`, `luna cr approve`, `run --interactive` (task 4.4)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import typer.testing
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.adapters.approval.console_secret import ConsoleSecretReader
from luna.adapters.approval.signing_key import SigningKeyApprover
from luna.cli import app
from luna.core.persistence import SessionStorage
from luna.core.ports.approver import encode_token
from luna.core.security.approval_audit import ApprovalAuditRecord
from luna.core.security.approval_requests import cr_approval_request, session_approval_request
from luna.core.state import PipelineStatus, SessionState
from luna.core.tickets import CRStatus, DoorType, TicketManager, TicketStorage
from tests.approval_fakes import ConstantSecretReader, FakeSecretReader, HmacFakeApprover
from tests.conftest import TEST_PASSPHRASE
from tests.ticket_helpers import force_type2

RUNNER = CliRunner()


@pytest.fixture
def env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    monkeypatch.delenv("LUNA_APPROVAL_TOKEN", raising=False)
    monkeypatch.delenv("LUNA_STRICT_TTY_APPROVAL", raising=False)
    return tmp_path


def _use(monkeypatch, approver) -> None:
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: approver)


def _session(tmp_path: Path, gate_type: str = "type1_door", sid: str = "cli-t1") -> SessionState:
    session = SessionState(
        session_id=sid,
        title="VietQR refund",
        status=PipelineStatus.HITL_PENDING,
        artifacts={
            "requirement": "Xây API hoàn tiền",
            "bezos_door_classification": {"door_type": "type_1_one_way", "reasons": ["Public API mới"]},
        },
        pending_checkpoint={
            "checkpoint_id": f"hitl-{gate_type}-{sid}",
            "phase": "b0_planning",
            "gate_type": gate_type,
            "title": "Phê duyệt quyết định Type-1",
            "description": "d",
        },
    )
    SessionStorage(tmp_path / "sessions").save(session)
    return session


def _type1_cr(tmp_path: Path, door: DoorType = DoorType.TYPE_1) -> str:
    manager = TicketManager(storage=TicketStorage(tmp_path / "tickets"))
    # cũ → mới (1B): cũ `create_cr(door_type=TYPE_2)` tạo thẳng CR Type-2; mới CR luôn sinh ra là Type-1 và
    # Type-2 phải được người duyệt ký, nên khi test cần Type-2 (không nói về phân loại) thì đặt cửa trên đĩa.
    cr = manager.create_cr("Đổi schema", "Thêm cột")
    if door == DoorType.TYPE_2:
        force_type2(manager.storage, cr.ticket_id)
    manager.assess_cr(cr.ticket_id, impact_summary="Ảnh hưởng DB")
    return cr.ticket_id


def _stored(tmp_path: Path, sid: str = "cli-t1") -> SessionState:
    return SessionStorage(tmp_path / "sessions").get(sid)


def test_approve_type1_session_without_credential_exits_1_with_code(env: Path, monkeypatch) -> None:
    _session(env)
    _use(monkeypatch, HmacFakeApprover(unavailable=True))
    result = RUNNER.invoke(app, ["approve", "cli-t1", "--reason", "agent", "--no-resume"])
    assert result.exit_code == 1
    assert "HUMAN_APPROVAL_REQUIRED" in result.stdout
    stored = _stored(env)
    assert stored.status == PipelineStatus.HITL_PENDING
    assert stored.audit_log[-1].details["denial_reason"] == "APPROVER_UNAVAILABLE"


def test_approve_type1_session_with_presigned_token_exits_0(env: Path, monkeypatch) -> None:
    session = _session(env)
    approver = HmacFakeApprover()
    token = encode_token(approver.issue(session_approval_request(session), ttl_seconds=3600))
    approver.unavailable = True  # interactive path would fail: only the token can pass
    approver.issue_calls = 0
    _use(monkeypatch, approver)
    result = RUNNER.invoke(app, ["approve", "cli-t1", "--reason", "owner", "--no-resume", "--approval-token", token])
    assert result.exit_code == 0, result.stdout
    assert approver.issue_calls == 0
    stored = _stored(env)
    assert stored.status == PipelineStatus.RUNNING
    entry = stored.human_feedback_history[-1]
    assert entry.channel == "presigned_token"
    assert entry.identity_verification == "verified"
    assert entry.key_fingerprint == approver.fingerprint


def test_token_from_env_var_is_accepted(env: Path, monkeypatch) -> None:
    session = _session(env)
    approver = HmacFakeApprover()
    # cũ → mới (task 24.5): cũ đặt LUNA_APPROVAL_TOKEN bằng monkeypatch.setenv; mới truyền LunaSettings.
    from luna import settings_context
    from luna.settings import LunaSettings

    token = encode_token(approver.issue(session_approval_request(session), ttl_seconds=60))
    approver.unavailable = True
    _use(monkeypatch, approver)
    with settings_context.inject(LunaSettings(luna_approval_token=token)):
        result = RUNNER.invoke(app, ["approve", "cli-t1", "--reason", "owner", "--no-resume"])
    assert result.exit_code == 0, result.stdout
    assert _stored(env).human_feedback_history[-1].channel == "presigned_token"


def test_cr_approve_type1_without_credential_exits_1_with_code(env: Path, monkeypatch) -> None:
    cr_id = _type1_cr(env)
    _use(monkeypatch, HmacFakeApprover(unavailable=True))
    result = RUNNER.invoke(app, ["cr", "approve", cr_id, "--reason", "agent", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert set(payload["error"]) == {"code", "message", "reason"}
    assert payload["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"
    assert payload["error"]["reason"] == "APPROVER_UNAVAILABLE"
    assert TicketStorage(env / "tickets").get_cr(cr_id).status == CRStatus.HITL_PENDING


def test_actor_and_signoff_alone_are_denied(env: Path, monkeypatch) -> None:
    cr_id = _type1_cr(env)
    _session(env)
    _use(monkeypatch, HmacFakeApprover(unavailable=True))
    r_cr = RUNNER.invoke(
        app, ["cr", "approve", cr_id, "--reason", "x", "--actor", "Lead", "--human-signoff", "Owner said yes"]
    )
    assert r_cr.exit_code == 1
    r_sess = RUNNER.invoke(app, ["approve", "cli-t1", "--reason", "x", "--actor", "Lead", "--no-resume"])
    assert r_sess.exit_code == 1
    cr = TicketStorage(env / "tickets").get_cr(cr_id)
    assert cr.status == CRStatus.HITL_PENDING
    assert cr.history[-1]["details"]["claimed_name"] == "Lead"
    assert cr.history[-1]["details"]["identity"] == "unknown"
    assert _stored(env).status == PipelineStatus.HITL_PENDING


def test_isatty_true_alone_is_denied(env: Path, monkeypatch) -> None:
    cr_id = _type1_cr(env)
    _session(env)
    monkeypatch.setattr(typer.testing._NamedTextIOWrapper, "isatty", lambda self: True, raising=False)
    _use(monkeypatch, HmacFakeApprover(unavailable=True))
    seen_tty: list[bool] = []
    monkeypatch.setattr(wiring, "token_from_option_or_env", lambda opt: seen_tty.append(sys.stdin.isatty()) or None)
    r_cr = RUNNER.invoke(app, ["cr", "approve", cr_id, "--reason", "tty"])
    r_sess = RUNNER.invoke(app, ["approve", "cli-t1", "--reason", "tty", "--no-resume"])
    assert seen_tty == [True, True]  # the CLI really ran with a TTY stdin
    assert r_cr.exit_code == 1 and r_sess.exit_code == 1
    assert TicketStorage(env / "tickets").get_cr(cr_id).history[-1]["details"]["channel"] == "cli_unverified"
    assert _stored(env).audit_log[-1].details["channel"] == "cli_unverified"


def test_run_interactive_approve_choice_requests_credential(env: Path, monkeypatch) -> None:
    monkeypatch.setenv("LUNA_WATCHDOG_TIMEOUT", "300")
    approver = HmacFakeApprover(unavailable=True)
    _use(monkeypatch, approver)
    result = RUNNER.invoke(
        app,
        ["run", "Demo VietQR", "--offline-demo", "--session-id", "cli-run-i", "-i"],
        input="approve\nTech Lead duyệt\nreject\nHủy\n",
    )
    assert approver.issue_calls == 1, result.stdout
    assert "HUMAN_APPROVAL_REQUIRED" in result.stdout
    stored = SessionStorage(env / "sessions").get("cli-run-i")
    assert stored.status == PipelineStatus.CANCELLED
    actions = [e.action for e in stored.audit_log]
    assert "HITL_APPROVAL_DENIED" in actions
    assert "HITL_APPROVE" not in actions


def test_interactive_approval_shows_id_summary_hash_before_prompt(env: Path, monkeypatch, signing_kit) -> None:
    session = _session(env)
    request = session_approval_request(session)
    seen: list[str] = []

    def _capture(_prompt: str) -> None:
        sys.stdout.flush()
        seen.append(sys.stdout.buffer.getvalue().decode("utf-8", "replace"))

    signing_kit.approver.secret_reader = ConstantSecretReader(TEST_PASSPHRASE, on_read=_capture)
    _use(monkeypatch, signing_kit.approver)
    result = RUNNER.invoke(app, ["approve", "cli-t1", "--reason", "owner", "--no-resume"])
    assert result.exit_code == 0, result.stdout
    assert len(seen) == 1
    assert request.object_id in seen[0]
    assert "Phê duyệt quyết định Type-1" in seen[0] and "Public API mới" in seen[0]
    assert request.content_sha256 in seen[0]
    entry = _stored(env).human_feedback_history[-1]
    assert (entry.identity, entry.channel) == ("lukas", "signed_key")


def test_non_type1_objects_never_prompt(env: Path, monkeypatch) -> None:
    reader = FakeSecretReader()
    approver = SigningKeyApprover(
        secret_reader=reader, key_file=env / "k.json", approvers_file=env / "a.json", passphrase_env_present=lambda: False
    )
    _use(monkeypatch, approver)
    cr_id = _type1_cr(env, DoorType.TYPE_2)
    assert RUNNER.invoke(app, ["cr", "approve", cr_id, "--reason", "low risk"]).exit_code == 0
    _session(env, gate_type="intake_self_evaluated", sid="cli-intake")
    r = RUNNER.invoke(app, ["approve", "cli-intake", "--reason", "ok"])
    assert r.exit_code == 0, r.stdout
    assert reader.prompts == []


def test_cli_default_approver_is_signing_key_approver(env: Path) -> None:
    approver = wiring.make_approver()
    assert isinstance(approver, SigningKeyApprover)
    assert isinstance(approver.secret_reader, ConsoleSecretReader)
    assert approver.secret_reader.timeout_seconds == 120.0


def test_strict_tty_env_only_warns(env: Path, monkeypatch) -> None:
    monkeypatch.setenv("LUNA_STRICT_TTY_APPROVAL", "1")
    _use(monkeypatch, HmacFakeApprover(unavailable=True))
    cr_id = _type1_cr(env, DoorType.TYPE_2)
    result = RUNNER.invoke(app, ["cr", "approve", cr_id, "--reason", "low risk"])
    assert result.exit_code == 0, result.stdout
    assert "LUNA_STRICT_TTY_APPROVAL không còn tác dụng" in result.stdout
    assert TicketStorage(env / "tickets").get_cr(cr_id).status == CRStatus.APPROVED


def test_approve_and_cr_approve_write_same_audit_field_set(env: Path, monkeypatch) -> None:
    approver = HmacFakeApprover()
    _use(monkeypatch, approver)
    cr_id = _type1_cr(env)
    session = _session(env)
    cr_token = encode_token(approver.issue(cr_approval_request(TicketStorage(env / "tickets").get_cr(cr_id)), ttl_seconds=60))
    s_token = encode_token(approver.issue(session_approval_request(session), ttl_seconds=60))
    assert RUNNER.invoke(app, ["cr", "approve", cr_id, "--reason", "ok", "--approval-token", cr_token]).exit_code == 0
    assert RUNNER.invoke(app, ["approve", "cli-t1", "--reason", "ok", "--no-resume", "--approval-token", s_token]).exit_code == 0
    cr_keys = set(TicketStorage(env / "tickets").get_cr(cr_id).history[-1]["details"])
    sess_keys = set(_stored(env).audit_log[-1].details) - {"checkpoint_id", "gate_type"}
    assert cr_keys == sess_keys == set(ApprovalAuditRecord.model_fields)
