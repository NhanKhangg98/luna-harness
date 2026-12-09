"""Fake Approver_Port adapters for tests.

`HmacFakeApprover` (fake 1) signs with HMAC-SHA256 per registered key.
`LedgerFakeApprover` (fake 2) uses a different mechanism: it remembers every
credential it issued and accepts only exact matches from that ledger.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from luna.core.errors import ApproverKeyNotRegisteredError
from luna.core.ports.approver import (
    ApprovalCredential,
    ApprovalRequest,
    Approver,
    ApproverUnavailableError,
    CredentialInvalidError,
    CredentialPayload,
    VerifiedCredential,
    format_utc,
    signing_message,
)

FAKE_FINGERPRINT = "SHA256:" + "f" * 64
OTHER_FINGERPRINT = "SHA256:" + "e" * 64


def build_payload(
    request: ApprovalRequest,
    *,
    fingerprint: str,
    ttl_seconds: int | None,
    issued_at: datetime | None = None,
) -> CredentialPayload:
    issued = issued_at or datetime.now(UTC)
    expires = None if ttl_seconds is None else format_utc(issued + timedelta(seconds=ttl_seconds))
    return CredentialPayload(
        purpose=request.purpose,
        object_type=request.object_type,
        object_id=request.object_id,
        content_sha256=request.content_sha256,
        issued_at=format_utc(issued),
        expires_at=expires,
        key_fingerprint=fingerprint,
        nonce=secrets.token_hex(16),
    )


class HmacFakeApprover(Approver):
    """Fake 1: HMAC signature, registry of fingerprint -> (label, secret)."""

    def __init__(
        self,
        *,
        label: str = "fake-owner",
        fingerprint: str = FAKE_FINGERPRINT,
        unavailable: bool = False,
    ) -> None:
        self.secret = secrets.token_bytes(32)
        self.fingerprint = fingerprint
        self.label = label
        self.registry: dict[str, tuple[str, bytes]] = {fingerprint: (label, self.secret)}
        self.unavailable = unavailable
        self.verify_calls = 0
        self.issue_calls = 0

    def sign_payload(self, payload: CredentialPayload, *, secret: bytes | None = None) -> ApprovalCredential:
        mac = hmac.new(secret or self.secret, signing_message(payload), hashlib.sha256).digest()
        return ApprovalCredential(payload=payload, signature=base64.b64encode(mac).decode("ascii"))

    def issue(self, request: ApprovalRequest, *, ttl_seconds: int | None) -> ApprovalCredential:
        self.issue_calls += 1
        if self.unavailable:
            raise ApproverUnavailableError("fake approver unavailable")
        return self.sign_payload(build_payload(request, fingerprint=self.fingerprint, ttl_seconds=ttl_seconds))

    def verify(self, credential: ApprovalCredential) -> VerifiedCredential:
        self.verify_calls += 1
        entry = self.registry.get(credential.payload.key_fingerprint)
        if entry is None:
            raise ApproverKeyNotRegisteredError("no registered key for fingerprint")
        label, secret = entry
        expected = hmac.new(secret, signing_message(credential.payload), hashlib.sha256).digest()
        try:
            given = base64.b64decode(credential.signature, validate=True)
        except ValueError as exc:
            raise CredentialInvalidError("bad signature encoding") from exc
        if not hmac.compare_digest(expected, given):
            raise CredentialInvalidError("signature mismatch")
        return VerifiedCredential(
            payload=credential.payload, key_fingerprint=credential.payload.key_fingerprint, approver_label=label
        )


class LedgerFakeApprover(Approver):
    """Fake 2: accepts only credentials it issued itself (ledger lookup, no cryptography)."""

    def __init__(self, *, label: str = "ledger-owner", fingerprint: str = FAKE_FINGERPRINT) -> None:
        self.label = label
        self.fingerprint = fingerprint
        self.registered: set[str] = {fingerprint}
        self.ledger: dict[str, CredentialPayload] = {}
        self.verify_calls = 0

    def sign_payload(self, payload: CredentialPayload) -> ApprovalCredential:
        token = base64.b64encode(secrets.token_bytes(48)).decode("ascii")
        self.ledger[token] = payload
        return ApprovalCredential(payload=payload, signature=token)

    def issue(self, request: ApprovalRequest, *, ttl_seconds: int | None) -> ApprovalCredential:
        return self.sign_payload(build_payload(request, fingerprint=self.fingerprint, ttl_seconds=ttl_seconds))

    def verify(self, credential: ApprovalCredential) -> VerifiedCredential:
        self.verify_calls += 1
        if credential.payload.key_fingerprint not in self.registered:
            raise ApproverKeyNotRegisteredError("fingerprint not registered in ledger")
        recorded = self.ledger.get(credential.signature)
        if recorded is None or recorded != credential.payload:
            raise CredentialInvalidError("credential not in ledger")
        return VerifiedCredential(
            payload=credential.payload, key_fingerprint=credential.payload.key_fingerprint, approver_label=self.label
        )


class FakeSecretReader:
    """Stand-in for ConsoleSecretReader: returns queued answers, records prompts.

    `on_read` is called before each answer, so a test can capture what had been
    printed at the moment the passphrase was requested.
    """

    def __init__(self, *answers: str, on_read=None) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []
        self.on_read = on_read

    def read_secret(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if self.on_read is not None:
            self.on_read(prompt)
        if not self.answers:
            raise ApproverUnavailableError("fake reader: no console answer queued")
        return self.answers.pop(0)

class ConstantSecretReader:
    """Always types the same passphrase; records prompts and calls `on_read` first."""

    def __init__(self, passphrase: str, on_read=None) -> None:
        self.passphrase = passphrase
        self.prompts: list[str] = []
        self.on_read = on_read

    def read_secret(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if self.on_read is not None:
            self.on_read(prompt)
        return self.passphrase
