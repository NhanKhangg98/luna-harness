"""Approver_Port: abstract interface for creating and verifying Approval_Credentials.

Adapters only sign and verify signatures. Every accept/deny rule (purpose, object id,
content hash, expiry, pinned fingerprint, entry point) lives in `ApprovalGuard`, so
swapping the adapter cannot change the rules (Requirement 2.13).

This module defines the wire format (D1, D4) and must not import `cryptography`.

Addresses Pain Points: A-01 (AI self-approving Type-1 decisions), O-05 (honest audit).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from luna.core.errors import LunaError

TOKEN_PREFIX = "luna-appr-v1."
SIGNING_DOMAIN = b"luna-approval-v1\n"
#: Hard ceiling on approval credential lifetime enforced by both `presign` and `ApprovalGuard` (BL-26 M3).
MAX_APPROVAL_TTL_SECONDS = 168 * 3600
#: Small positive clock-skew allowance for `issued_at` validation in `ApprovalGuard`.
MAX_CLOCK_SKEW_SECONDS = 60

Purpose = Literal["approve", "baseline", "classify"]
ObjectType = Literal["cr", "session_checkpoint", "test_baseline"]


class ApproverUnavailableError(LunaError):
    """The adapter could not produce a credential (no console, timeout, wrong passphrase, no key)."""

    code: ClassVar[str] = "APPROVER_UNAVAILABLE"


class CredentialInvalidError(LunaError):
    """The credential is malformed or its signature does not verify."""

    code: ClassVar[str] = "CREDENTIAL_INVALID"


class ApprovalRequest(BaseModel):
    """What a human is asked to approve. `summary` is shown to the approver, never signed."""

    model_config = ConfigDict(frozen=True)

    purpose: Purpose
    object_type: ObjectType
    object_id: str
    content_sha256: str
    summary: str = ""


class CredentialPayload(BaseModel):
    """The signed payload (D4)."""

    model_config = ConfigDict(frozen=True)

    v: int = 1
    purpose: Purpose
    object_type: ObjectType
    object_id: str
    content_sha256: str
    issued_at: str
    expires_at: str | None
    key_fingerprint: str
    nonce: str


class ApprovalCredential(BaseModel):
    model_config = ConfigDict(frozen=True)

    payload: CredentialPayload
    signature: str  # base64 of the raw signature bytes


class VerifiedCredential(BaseModel):
    model_config = ConfigDict(frozen=True)

    payload: CredentialPayload
    key_fingerprint: str
    approver_label: str


class Approver(ABC):
    """Approver_Port."""

    #: Audit channel used when this adapter issues a credential interactively.
    interactive_channel: ClassVar[str] = "signed_key"

    @abstractmethod
    def issue(self, request: ApprovalRequest, *, ttl_seconds: int | None) -> ApprovalCredential:
        """Create a credential. May prompt a human. Raises ApproverUnavailableError on failure."""

    @abstractmethod
    def verify(self, credential: ApprovalCredential) -> VerifiedCredential:
        """Check the signature and look up the registered key only.

        Raises CredentialInvalidError or ApproverKeyNotRegisteredError.
        """


def canonical_json(data: Any) -> bytes:
    """Deterministic UTF-8 JSON (D1): sorted keys, no whitespace, non-ASCII kept."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def signing_message(payload: CredentialPayload) -> bytes:
    """Bytes the signature covers: domain tag + canonical payload."""
    return SIGNING_DOMAIN + canonical_json(payload.model_dump(mode="json"))


def format_utc(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def encode_token(credential: ApprovalCredential) -> str:
    """Presigned_Approval_Token: `luna-appr-v1.` + base64url(canonical_json(credential))."""
    body = canonical_json(credential.model_dump(mode="json"))
    return TOKEN_PREFIX + _b64url_encode(body)


def decode_token(token: str) -> ApprovalCredential:
    """Parse a token. Raises CredentialInvalidError when malformed."""
    text = (token or "").strip()
    if not text.startswith(TOKEN_PREFIX):
        raise CredentialInvalidError("Approval token has no 'luna-appr-v1.' prefix.")
    try:
        raw = _b64url_decode(text[len(TOKEN_PREFIX):])
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or set(data) != {"payload", "signature"}:
            raise ValueError("unexpected token structure")
        return ApprovalCredential.model_validate(data)
    except (binascii.Error, UnicodeDecodeError, ValueError, ValidationError) as exc:
        raise CredentialInvalidError(f"Malformed approval token: {type(exc).__name__}.") from exc


def credential_ref(signature: str) -> str:
    """Audit reference of a credential: first 16 hex chars of SHA-256 over the signature bytes."""
    try:
        raw = base64.b64decode(signature, validate=True)
    except (binascii.Error, ValueError):
        raw = signature.encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


__all__ = [
    "MAX_APPROVAL_TTL_SECONDS",
    "MAX_CLOCK_SKEW_SECONDS",
    "TOKEN_PREFIX",
    "ApprovalCredential",
    "ApprovalRequest",
    "Approver",
    "ApproverUnavailableError",
    "CredentialInvalidError",
    "CredentialPayload",
    "VerifiedCredential",
    "canonical_json",
    "credential_ref",
    "decode_token",
    "encode_token",
    "format_utc",
    "parse_utc",
    "signing_message",
]
