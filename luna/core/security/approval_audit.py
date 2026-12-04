"""Audit_Trail record of approval decisions (Requirement 3, D8).

One model for CRs and sessions. Identity is only known when a credential was
verified; free strings the caller types (`--actor`, `--human-signoff`) only land
in `claimed_name` / `claimed_signoff`.

Addresses Pain Points: O-05 (audit says only what is known), A-01.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel

from luna.core.security.dlp import ZeroTrustDLP

EntryPoint = Literal["cli", "mcp"]
Outcome = Literal["approved", "rejected", "denied"]
Channel = Literal["signed_key", "presigned_token", "cli_unverified", "mcp"]
CredentialSource = Literal["signed_key", "presigned_token"]

UNKNOWN_IDENTITY = "unknown"

DENIAL_REASONS = (
    "ENTRY_POINT_FORBIDDEN",
    "CREDENTIAL_MISSING",
    "APPROVER_UNAVAILABLE",
    "SIGNATURE_INVALID",
    "PUBLIC_KEY_NOT_REGISTERED",
    "PURPOSE_MISMATCH",
    "OBJECT_ID_MISMATCH",
    "CONTENT_HASH_MISMATCH",
    "CREDENTIAL_EXPIRED",
    "FINGERPRINT_PIN_MISMATCH",
)


class ApprovalAuditRecord(BaseModel):
    """Fields of D8."""

    decided_at: str
    entry_point: EntryPoint
    outcome: Outcome
    identity: str
    identity_verification: Literal["verified", "unverified"]
    channel: Channel
    claimed_name: str = ""
    claimed_signoff: str = ""
    credential_ref: str = ""
    key_fingerprint: str = ""
    reason: str = ""
    denial_reason: str = ""


_DLP = ZeroTrustDLP()


def _clean(value: str | None) -> str:
    if not value:
        return ""
    return _DLP.sanitize(str(value)).clean_text.strip()


def build_audit_record(
    *,
    outcome: Outcome,
    entry_point: EntryPoint,
    verified_label: str | None = None,
    key_fingerprint: str = "",
    credential_ref: str = "",
    credential_source: CredentialSource = "signed_key",
    claimed_name: str = "",
    claimed_signoff: str = "",
    reason: str = "",
    denial_reason: str = "",
    now: datetime | None = None,
) -> ApprovalAuditRecord:
    """The single builder for approval audit records (Requirement 3.5).

    `verified_label` is passed only when a credential was verified and accepted;
    otherwise identity is `unknown` and the record is `unverified`.
    """
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    verified = bool(verified_label) and bool(credential_ref) and bool(key_fingerprint)
    if outcome == "denied":
        verified = False
    channel: Channel
    if verified:
        channel = credential_source
    else:
        channel = "mcp" if entry_point == "mcp" else "cli_unverified"
    return ApprovalAuditRecord(
        decided_at=moment.astimezone(UTC).isoformat(),
        entry_point=entry_point,
        outcome=outcome,
        identity=_clean(verified_label) if verified else UNKNOWN_IDENTITY,
        identity_verification="verified" if verified else "unverified",
        channel=channel,
        claimed_name=_clean(claimed_name),
        claimed_signoff=_clean(claimed_signoff),
        credential_ref=credential_ref or "",
        key_fingerprint=key_fingerprint or "",
        reason=_clean(reason),
        denial_reason=denial_reason if outcome == "denied" else "",
    )


__all__ = [
    "DENIAL_REASONS",
    "UNKNOWN_IDENTITY",
    "ApprovalAuditRecord",
    "build_audit_record",
]
