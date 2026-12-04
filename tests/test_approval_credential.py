"""Approval_Credential and Presigned_Approval_Token wire format (D1, D4)."""
from __future__ import annotations

import base64
import json
import re

import pytest

from luna.core.ports.approver import (
    TOKEN_PREFIX,
    ApprovalCredential,
    CredentialInvalidError,
    CredentialPayload,
    canonical_json,
    credential_ref,
    decode_token,
    encode_token,
    signing_message,
)


def _payload(**overrides: object) -> CredentialPayload:
    base: dict[str, object] = {
        "purpose": "approve",
        "object_type": "cr",
        "object_id": "CR-001",
        "content_sha256": "a" * 64,
        "issued_at": "2026-12-04T03:00:00Z",
        "expires_at": "2026-12-04T03:05:00Z",
        "key_fingerprint": "SHA256:" + "b" * 64,
        "nonce": "c" * 32,
    }
    base.update(overrides)
    return CredentialPayload.model_validate(base)


def test_payload_binds_object_id_content_hash_and_expiry() -> None:
    payload = _payload()
    dumped = payload.model_dump(mode="json")
    assert dumped["object_id"] == "CR-001"
    assert dumped["content_sha256"] == "a" * 64
    assert dumped["expires_at"] == "2026-12-04T03:05:00Z"
    assert dumped["v"] == 1
    message = signing_message(payload)
    assert message.startswith(b"luna-approval-v1\n")
    for field, value in (
        ("object_id", "CR-002"),
        ("content_sha256", "d" * 64),
        ("expires_at", "2026-12-05T03:05:00Z"),
        ("purpose", "baseline"),
    ):
        assert signing_message(_payload(**{field: value})) != message, field


def test_token_roundtrip_and_prefix() -> None:
    cred = ApprovalCredential(payload=_payload(), signature=base64.b64encode(b"\x01" * 64).decode())
    token = encode_token(cred)
    assert token.startswith(TOKEN_PREFIX)
    assert re.fullmatch(r"luna-appr-v1\.[A-Za-z0-9_-]+", token)
    assert decode_token(token) == cred
    assert decode_token("  " + token + "\n") == cred


def test_canonical_json_is_deterministic_with_unicode() -> None:
    a = {"b": 1, "a": "Duyệt thay đổi", "c": [1, {"z": None, "y": "ý"}]}
    b = {"c": [1, {"y": "ý", "z": None}], "a": "Duyệt thay đổi", "b": 1}
    assert canonical_json(a) == canonical_json(b)
    out = canonical_json(a)
    assert "Duyệt thay đổi".encode() in out
    assert b" " not in out.replace("Duyệt thay đổi".encode(), b"")
    assert json.loads(out.decode("utf-8")) == a


@pytest.mark.parametrize(
    "token",
    [
        "",
        "not-a-token",
        "luna-appr-v2.eyJ9",
        TOKEN_PREFIX + "%%%",
        TOKEN_PREFIX + base64.urlsafe_b64encode(b"not json").decode(),
        TOKEN_PREFIX + base64.urlsafe_b64encode(b'{"payload": {}, "signature": "x"}').decode(),
        TOKEN_PREFIX + base64.urlsafe_b64encode(b'["list"]').decode(),
    ],
)
def test_malformed_token_is_rejected(token: str) -> None:
    with pytest.raises(CredentialInvalidError) as exc:
        decode_token(token)
    assert exc.value.code == "CREDENTIAL_INVALID"


def test_credential_ref_is_16_hex() -> None:
    sig = base64.b64encode(b"\x07" * 64).decode()
    ref = credential_ref(sig)
    assert re.fullmatch(r"[0-9a-f]{16}", ref)
    assert ref == credential_ref(sig)
    assert ref != credential_ref(base64.b64encode(b"\x08" * 64).decode())


def test_ports_module_does_not_import_cryptography() -> None:
    from pathlib import Path

    src = Path(__file__).resolve().parent.parent / "luna" / "core" / "ports" / "approver.py"
    assert "cryptography" not in src.read_text(encoding="utf-8").replace(
        "must not import `cryptography`", ""
    )
