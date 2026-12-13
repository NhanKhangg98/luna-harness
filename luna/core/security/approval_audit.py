"""Audit_Trail record of approval decisions (Requirement 3, D8).

One model for CRs and sessions. Identity is only known when a credential was
verified; free strings the caller types (`--actor`, `--human-signoff`) only land
in `claimed_name` / `claimed_signoff`.

Addresses Pain Points: O-05 (audit says only what is known), A-01.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

from luna.core.security.dlp import ZeroTrustDLP
from luna.core.session_models import AuditLogEntry, HumanFeedbackEntry

EntryPoint = Literal["cli", "mcp"]
Outcome = Literal["approved", "rejected", "denied"]
Channel = Literal["signed_key", "presigned_token", "cli_unverified", "mcp"]

#: Channels on which the identity was verified by a signature. The other channels carry a self-declared
#: name at best, so nothing derived from them may be called human-approved (N3).
VERIFIED_CHANNELS: frozenset[str] = frozenset({"signed_key", "presigned_token"})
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
    "CREDENTIAL_TTL_EXCEEDED",
    "FINGERPRINT_PIN_MISMATCH",
    "CREDENTIAL_REPLAYED",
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


def write_cr_history(cr: Any, record: ApprovalAuditRecord, *, action: str) -> None:
    """Appends an audit record to the history of a Change Request and nothing else.

    Used for a classification (Type-1 to Type-2): the approver verified who they are, but nothing was approved,
    so `decision_actor` and `approval_channel` must stay as they were.
    """
    cr.history.append(
        {
            "timestamp": record.decided_at,
            "actor": record.identity,
            "action": action,
            "details": record.model_dump(),
        }
    )
    cr.updated_at = datetime.now(UTC)


def write_cr_audit(cr: Any, record: ApprovalAuditRecord, *, action: str) -> None:
    """Writes an audit record into a Change Request.

    Every outcome lands in `history`. Only real decisions (`approved`, `rejected`) set
    `decision_actor` (= verified identity or `unknown`), `decision_claimed_name` and
    `approval_channel`; a guard denial leaves the decision fields untouched.
    """
    write_cr_history(cr, record, action=action)
    if record.outcome in ("approved", "rejected"):
        cr.decision_actor = record.identity
        cr.decision_claimed_name = record.claimed_name
        cr.approval_channel = record.channel
        cr.human_signoff_ref = record.claimed_signoff
    cr.updated_at = datetime.now(UTC)


def write_session_audit(
    session: Any,
    record: ApprovalAuditRecord,
    *,
    action: str,
    checkpoint: Mapping[str, Any],
    feedback: str = "",
    include_feedback_history: bool = True,
) -> None:
    """Writes an audit record into a session: `audit_log` and, for real decisions,
    `human_feedback_history`. Same field set as the CR record (Requirement 3.5)."""
    details = {
        **record.model_dump(),
        "checkpoint_id": checkpoint.get("checkpoint_id", ""),
        "gate_type": checkpoint.get("gate_type", ""),
    }
    session.audit_log.append(
        AuditLogEntry(timestamp=record.decided_at, actor=record.identity, action=action, details=details)
    )
    if include_feedback_history:
        session.human_feedback_history.append(
            HumanFeedbackEntry(
                **record.model_dump(),
                checkpoint_id=checkpoint.get("checkpoint_id", ""),
                phase=checkpoint.get("phase", ""),
                action=action_value(action),
                actor=record.identity,
                feedback=feedback,
                timestamp=record.decided_at,
            )
        )
    session.updated_at = datetime.now(UTC)


def action_value(action: str) -> str:
    """`HITL_APPROVE` -> `approve` for human_feedback_history (kept for reflexion readers)."""
    return action.removeprefix("HITL_").lower()


__all__ = [
    "DENIAL_REASONS",
    "UNKNOWN_IDENTITY",
    "ApprovalAuditRecord",
    "action_value",
    "build_audit_record",
    "write_cr_audit",
    "write_cr_history",
    "write_session_audit",
]
