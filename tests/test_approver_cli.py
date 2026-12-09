"""`luna approver keygen|register|show|presign` (2.15, 2.16, 2.17)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.adapters.approval.signing_key import SigningKeyApprover
from luna.cli import app
from luna.core.persistence import SessionStorage
from luna.core.ports.approver import decode_token, parse_utc
from luna.core.security.approval_requests import cr_approval_request, session_approval_request
from luna.core.state import PipelineStatus, SessionState
from luna.core.tickets import DoorType, TicketManager, TicketStorage
from tests.approval_fakes import ConstantSecretReader, FakeSecretReader
from tests.conftest import TEST_PASSPHRASE, TEST_SCRYPT_N

# cũ → mới (1B): cũ `create_cr(door_type=TYPE_2)` tạo thẳng CR Type-2; mới điều đó cần chữ ký người duyệt,
# nên test (không nói về phân loại) lấy một CR Type-2 đời cũ qua `create_type2_cr`.
from tests.ticket_helpers import create_type2_cr

RUNNER = CliRunner()


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    return tmp_path


def _use(monkeypatch, approver: SigningKeyApprover) -> None:
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: approver)


def _new_approver(tmp_path: Path, reader) -> SigningKeyApprover:
    return SigningKeyApprover(
        secret_reader=reader,
        key_file=tmp_path / "keys" / "approver.key.json",
        approvers_file=tmp_path / "luna-approvers.json",
        passphrase_env_present=lambda: False,
        scrypt_n=TEST_SCRYPT_N,
    )


def _type1_cr(tmp_path: Path) -> str:
    manager = TicketManager(storage=TicketStorage(tmp_path / "tickets"))
    cr = manager.create_cr("Đổi schema", "Thêm cột", door_type=DoorType.TYPE_1)
    manager.assess_cr(cr.ticket_id, impact_summary="Ảnh hưởng DB")
    return cr.ticket_id


def _type1_session(tmp_path: Path, sid: str = "sess-t1") -> SessionState:
    storage = SessionStorage(tmp_path / "sessions")
    session = SessionState(
        session_id=sid,
        title="t",
        status=PipelineStatus.HITL_PENDING,
        artifacts={"requirement": "r", "bezos_door_classification": {"door_type": "type_1_one_way", "reasons": ["DB"]}},
        pending_checkpoint={
            "checkpoint_id": f"hitl-type1-approval-{sid}",
            "phase": "b0_planning",
            "gate_type": "type1_door",
            "title": "Type-1",
            "description": "d",
        },
    )
    storage.save(session)
    return session


def test_keygen_refuses_overwrite_without_force(isolated: Path, monkeypatch) -> None:
    approver = _new_approver(isolated, ConstantSecretReader(TEST_PASSPHRASE))
    _use(monkeypatch, approver)
    first = RUNNER.invoke(app, ["approver", "keygen", "--label", "lukas"])
    assert first.exit_code == 0, first.output
    assert "Key_Fingerprint: SHA256:" in first.output
    before = approver.key_file.read_bytes()
    second = RUNNER.invoke(app, ["approver", "keygen", "--label", "lukas"])
    assert second.exit_code == 1
    assert "--force" in second.output
    assert approver.key_file.read_bytes() == before
    third = RUNNER.invoke(app, ["approver", "keygen", "--label", "lukas", "--force"])
    assert third.exit_code == 0
    assert approver.key_file.read_bytes() != before


def test_keygen_asks_passphrase_twice(isolated: Path, monkeypatch) -> None:
    reader = FakeSecretReader(TEST_PASSPHRASE, TEST_PASSPHRASE)
    _use(monkeypatch, _new_approver(isolated, reader))
    result = RUNNER.invoke(app, ["approver", "keygen", "--label", "lukas"])
    assert result.exit_code == 0, result.output
    assert len(reader.prompts) == 2


def test_register_writes_public_key_registry(isolated: Path, monkeypatch) -> None:
    approver = _new_approver(isolated, ConstantSecretReader(TEST_PASSPHRASE))
    fp = approver.generate_key("lukas")
    _use(monkeypatch, approver)
    result = RUNNER.invoke(app, ["approver", "register", "--label", "owner-lukas"])
    assert result.exit_code == 0, result.output
    data = json.loads(approver.approvers_file.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["approvers"] == [
        {
            "label": "owner-lukas",
            "algorithm": "ed25519",
            "public_key": data["approvers"][0]["public_key"],
            "fingerprint": fp,
            "registered_at": data["approvers"][0]["registered_at"],
        }
    ]
    assert "ciphertext" not in approver.approvers_file.read_text(encoding="utf-8")


def test_show_json_lists_label_and_fingerprint(signing_kit, monkeypatch) -> None:
    _use(monkeypatch, signing_kit.approver)
    result = RUNNER.invoke(app, ["approver", "show", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["approvers"] == [{"label": "lukas", "fingerprint": signing_kit.fingerprint}]
    assert data["ci_pin"].endswith("=" + signing_kit.fingerprint)
    assert data["ci_pin"].startswith("LUNA_APPROVER_KEY_FINGERPRINT=")


def test_presign_shows_id_summary_hash_before_prompt(isolated: Path, signing_kit, monkeypatch) -> None:
    cr_id = _type1_cr(isolated)
    seen: list[str] = []

    def _capture(_prompt: str) -> None:
        sys.stdout.flush()
        seen.append(sys.stdout.buffer.getvalue().decode("utf-8", "replace"))

    signing_kit.approver.secret_reader = ConstantSecretReader(TEST_PASSPHRASE, on_read=_capture)
    _use(monkeypatch, signing_kit.approver)
    result = RUNNER.invoke(app, ["approver", "presign", "cr", cr_id])
    assert result.exit_code == 0, result.output
    request = cr_approval_request(TicketStorage(isolated / "tickets").get_cr(cr_id))
    assert len(seen) == 1
    printed = seen[0]
    assert cr_id in printed
    assert "Đổi schema" in printed and "Ảnh hưởng DB" in printed
    assert request.content_sha256 in printed
    assert "luna-appr-v1." not in printed  # token comes only after the prompt


def test_presign_token_binds_id_hash_and_ttl(isolated: Path, signing_kit, monkeypatch) -> None:
    _use(monkeypatch, signing_kit.approver)
    cr_id = _type1_cr(isolated)
    result = RUNNER.invoke(app, ["approver", "presign", "cr", cr_id])
    assert result.exit_code == 0, result.output
    token = result.output.strip().splitlines()[-1]
    cred = decode_token(token)
    request = cr_approval_request(TicketStorage(isolated / "tickets").get_cr(cr_id))
    assert cred.payload.object_id == cr_id
    assert cred.payload.content_sha256 == request.content_sha256
    assert cred.payload.purpose == "approve"
    delta = parse_utc(cred.payload.expires_at or "") - parse_utc(cred.payload.issued_at)
    assert delta.total_seconds() == 24 * 3600

    session = _type1_session(isolated)
    result = RUNNER.invoke(app, ["approver", "presign", "session", session.session_id, "--ttl", "2h"])
    assert result.exit_code == 0, result.output
    cred = decode_token(result.output.strip().splitlines()[-1])
    assert cred.payload.object_type == "session_checkpoint"
    assert cred.payload.object_id == f"hitl-type1-approval-{session.session_id}"
    assert cred.payload.content_sha256 == session_approval_request(session).content_sha256
    delta = parse_utc(cred.payload.expires_at or "") - parse_utc(cred.payload.issued_at)
    assert delta.total_seconds() == 2 * 3600


def test_presign_ttl_above_168h_is_rejected(isolated: Path, signing_kit, monkeypatch) -> None:
    _use(monkeypatch, signing_kit.approver)
    cr_id = _type1_cr(isolated)
    assert RUNNER.invoke(app, ["approver", "presign", "cr", cr_id, "--ttl", "168h"]).exit_code == 0
    for ttl in ("169h", "8d", "604801"):
        result = RUNNER.invoke(app, ["approver", "presign", "cr", cr_id, "--ttl", ttl])
        assert result.exit_code == 1, ttl
        assert "168" in result.output
    assert signing_kit.reader.prompts.count("Approver passphrase: ") == 1


def test_presign_refuses_non_type1_objects(isolated: Path, signing_kit, monkeypatch) -> None:
    _use(monkeypatch, signing_kit.approver)
    manager = TicketManager(storage=TicketStorage(isolated / "tickets"))
    cr = create_type2_cr(manager, "Nhỏ", "Đổi nhãn")
    result = RUNNER.invoke(app, ["approver", "presign", "cr", cr.ticket_id])
    assert result.exit_code == 1
    assert signing_kit.reader.prompts == []


def _walk(command, path: tuple[str, ...] = ()):
    yield path, command
    if hasattr(command, "commands"):
        for name, sub in command.commands.items():
            yield from _walk(sub, (*path, name))


def test_no_command_accepts_passphrase_option() -> None:
    root = typer.main.get_command(app)
    targets = {("approve",), ("cr", "approve"), ("verify-tests",)}
    checked = []
    for path, command in _walk(root):
        if not (path[:1] == ("approver",) or path in targets):
            continue
        checked.append(path)
        for param in command.params:
            names = [param.name or "", *getattr(param, "opts", []), *getattr(param, "secondary_opts", [])]
            assert not any(
                word in n.lower() for n in names for word in ("passphrase", "password", "secret")
            ), (path, names)
    assert {("approver", "keygen"), ("approver", "register"), ("approver", "show"), ("approver", "presign")} <= set(
        checked
    )
    assert targets <= set(checked)
