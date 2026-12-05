"""Signing_Key_Approver: Ed25519 + scrypt/AES-GCM key file + approvers registry (2.12-2.18)."""
from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from luna.adapters.approval.signing_key import (
    DEFAULT_SCRYPT_N,
    SigningKeyApprover,
    fingerprint_of,
)
from luna.core.errors import ApproverKeyNotRegisteredError
from luna.core.ports.approver import (
    ApprovalRequest,
    ApproverUnavailableError,
    CredentialInvalidError,
    parse_utc,
)
from luna.core.security.approval_guard import ApprovalGuard
from tests.approval_fakes import ConstantSecretReader, FakeSecretReader
from tests.conftest import TEST_PASSPHRASE, TEST_SCRYPT_N

REQ = ApprovalRequest(purpose="approve", object_type="cr", object_id="CR-001", content_sha256="a" * 64)


def _approver(tmp_path: Path, reader, *, env_present: bool = False, name: str = "approver") -> SigningKeyApprover:
    return SigningKeyApprover(
        secret_reader=reader,
        key_file=tmp_path / f"{name}.key.json",
        approvers_file=tmp_path / "luna-approvers.json",
        passphrase_env_present=lambda: env_present,
        scrypt_n=TEST_SCRYPT_N,
    )


def test_keygen_writes_encrypted_key_without_plaintext(tmp_path: Path) -> None:
    approver = _approver(tmp_path, FakeSecretReader(TEST_PASSPHRASE, TEST_PASSPHRASE))
    fp = approver.generate_key("lukas")
    doc = json.loads(approver.key_file.read_text(encoding="utf-8"))
    assert doc["version"] == 1 and doc["algorithm"] == "ed25519" and doc["label"] == "lukas"
    assert doc["fingerprint"] == fp
    assert fp.startswith("SHA256:") and len(fp) == len("SHA256:") + 64
    assert fp == fingerprint_of(base64.b64decode(doc["public_key"]))
    assert doc["kdf"]["name"] == "scrypt" and doc["kdf"]["r"] == 8 and doc["kdf"]["p"] == 1
    assert doc["cipher"]["name"] == "aes-256-gcm"
    assert len(base64.b64decode(doc["cipher"]["nonce"])) == 12
    assert len(base64.b64decode(doc["kdf"]["salt"])) == 16
    raw = approver.key_file.read_text(encoding="utf-8")
    assert TEST_PASSPHRASE not in raw
    assert "private" not in raw.lower()
    assert DEFAULT_SCRYPT_N == 2**17


def test_short_passphrase_is_rejected(tmp_path: Path) -> None:
    approver = _approver(tmp_path, FakeSecretReader("short-11chr", "short-11chr"))
    with pytest.raises(ValueError, match="at least 12"):
        approver.generate_key("lukas")
    assert not approver.key_file.exists()


def test_keygen_refuses_overwrite_and_mismatch(tmp_path: Path) -> None:
    approver = _approver(tmp_path, FakeSecretReader(TEST_PASSPHRASE, TEST_PASSPHRASE + "x"))
    with pytest.raises(ValueError, match="do not match"):
        approver.generate_key("lukas")
    approver = _approver(tmp_path, ConstantSecretReader(TEST_PASSPHRASE))
    approver.generate_key("lukas")
    with pytest.raises(FileExistsError):
        approver.generate_key("lukas")
    approver.generate_key("lukas", force=True)


def test_wrong_passphrase_is_rejected(signing_kit) -> None:
    signing_kit.approver.secret_reader = FakeSecretReader("wrong passphrase!!")
    with pytest.raises(ApproverUnavailableError, match="wrong passphrase"):
        signing_kit.approver.issue(REQ, ttl_seconds=300)


def test_sign_then_verify_returns_label_and_fingerprint(signing_kit) -> None:
    cred = signing_kit.approver.issue(REQ, ttl_seconds=300)
    verified = signing_kit.approver.verify(cred)
    assert verified.approver_label == "lukas"
    assert verified.key_fingerprint == signing_kit.fingerprint
    assert signing_kit.reader.prompts == ["Approver passphrase: "]
    decision = ApprovalGuard(signing_kit.approver).authorize(REQ, cred, entry_point="cli")
    assert decision.accepted and decision.audit.key_fingerprint == signing_kit.fingerprint


@pytest.mark.parametrize("field", ["object_id", "content_sha256", "expires_at", "purpose"])
def test_tampered_payload_fails_verification(signing_kit, field: str) -> None:
    cred = signing_kit.approver.issue(REQ, ttl_seconds=300)
    new_value = {
        "object_id": "CR-002",
        "content_sha256": "b" * 64,
        "expires_at": "2099-01-01T00:00:00Z",
        "purpose": "baseline",
    }[field]
    forged = cred.model_copy(update={"payload": cred.payload.model_copy(update={field: new_value})})
    with pytest.raises(CredentialInvalidError):
        signing_kit.approver.verify(forged)


def test_unregistered_key_raises_not_registered(signing_kit, tmp_path: Path) -> None:
    cred = signing_kit.approver.issue(REQ, ttl_seconds=300)
    signing_kit.approvers_file.unlink()
    with pytest.raises(ApproverKeyNotRegisteredError) as exc:
        signing_kit.approver.verify(cred)
    assert exc.value.code == "APPROVER_KEY_NOT_REGISTERED"
    rogue = _approver(tmp_path, ConstantSecretReader("rogue passphrase 123"), name="rogue")
    rogue.generate_key("agent")
    with pytest.raises(ApproverKeyNotRegisteredError):
        signing_kit.approver.verify(rogue.issue(REQ, ttl_seconds=300))


def test_selects_key_by_fingerprint_among_many(signing_kit, tmp_path: Path) -> None:
    lead = SigningKeyApprover(
        secret_reader=ConstantSecretReader("lead passphrase 456"),
        key_file=tmp_path / "lead.key.json",
        approvers_file=signing_kit.approvers_file,
        passphrase_env_present=lambda: False,
        scrypt_n=TEST_SCRYPT_N,
    )
    lead_fp = lead.generate_key("lead")
    lead.register()
    registry = json.loads(signing_kit.approvers_file.read_text(encoding="utf-8"))
    assert {a["label"] for a in registry["approvers"]} == {"lukas", "lead"}
    assert signing_kit.approver.verify(lead.issue(REQ, ttl_seconds=60)).approver_label == "lead"
    assert lead.verify(signing_kit.approver.issue(REQ, ttl_seconds=60)).approver_label == "lukas"
    assert {r["fingerprint"] for r in lead.registered()} == {lead_fp, signing_kit.fingerprint}


def test_passphrase_env_var_is_refused(signing_kit) -> None:
    signing_kit.approver._passphrase_env_present = lambda: True
    with pytest.raises(ApproverUnavailableError, match="LUNA_APPROVER_PASSPHRASE"):
        signing_kit.approver.issue(REQ, ttl_seconds=300)
    assert signing_kit.reader.prompts == []


def test_passphrase_env_var_is_refused_via_real_env(signing_kit, monkeypatch) -> None:
    # cũ → mới (task 24.2): cũ `env.passphrase_env_present` (luna/adapters/approval/env.py); mới
    # `passphrase_in_environment` (đọc môi trường qua LunaSettings khi được gọi).
    from luna.adapters.approval.signing_key import passphrase_in_environment

    signing_kit.approver._passphrase_env_present = passphrase_in_environment
    monkeypatch.setenv("LUNA_APPROVER_PASSPHRASE", TEST_PASSPHRASE)
    with pytest.raises(ApproverUnavailableError):
        signing_kit.approver.issue(REQ, ttl_seconds=300)


def test_issue_binds_id_hash_and_expiry(signing_kit) -> None:
    fixed = datetime(2026, 12, 4, 3, 0, 0, tzinfo=UTC)
    signing_kit.approver._clock = lambda: fixed
    cred = signing_kit.approver.issue(REQ, ttl_seconds=300)
    p = cred.payload
    assert (p.purpose, p.object_type, p.object_id, p.content_sha256) == ("approve", "cr", "CR-001", "a" * 64)
    assert parse_utc(p.issued_at) == fixed
    assert parse_utc(p.expires_at or "") == fixed + timedelta(seconds=300)
    assert p.key_fingerprint == signing_kit.fingerprint
    assert len(p.nonce) == 32


def test_baseline_purpose_has_no_expiry(signing_kit) -> None:
    req = ApprovalRequest(purpose="baseline", object_type="test_baseline", object_id="tests", content_sha256="c" * 64)
    cred = signing_kit.approver.issue(req, ttl_seconds=300)
    assert cred.payload.expires_at is None
    assert signing_kit.approver.verify(cred).approver_label == "lukas"


def test_tampered_fingerprint_in_key_file_fails_decrypt(signing_kit) -> None:
    doc = json.loads(signing_kit.key_file.read_text(encoding="utf-8"))
    doc["fingerprint"] = "SHA256:" + "0" * 64
    signing_kit.key_file.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(ApproverUnavailableError, match="altered key file"):
        signing_kit.approver.issue(REQ, ttl_seconds=300)


def test_missing_key_file_points_to_keygen(tmp_path: Path) -> None:
    approver = _approver(tmp_path, ConstantSecretReader(TEST_PASSPHRASE))
    with pytest.raises(ApproverUnavailableError, match="luna approver keygen"):
        approver.issue(REQ, ttl_seconds=300)
