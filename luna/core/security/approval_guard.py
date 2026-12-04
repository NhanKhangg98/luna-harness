"""Approval_Guard: pure-Python decision on Type-1 approval requests (Requirement 2).

The guard only knows the Approver_Port. It never inspects TTY state or free
strings; those reach the audit record as self-declared fields and nothing else.

Check order (first failure wins): entry point `mcp`; credential present; adapter
present; signature + registered key; purpose; object type + id; content hash;
expiry; pinned fingerprint. Denials are returned, not raised, so callers can
record the attempt (Requirement 3.6).

Addresses Pain Points: A-01 (AI self-approving Type-1 decisions).
"""
from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel

from luna.core.errors import ApproverKeyNotRegisteredError
from luna.core.ports.approver import (
    ApprovalCredential,
    ApprovalRequest,
    Approver,
    ApproverUnavailableError,
    CredentialInvalidError,
    credential_ref,
    parse_utc,
)
from luna.core.security.approval_audit import (
    ApprovalAuditRecord,
    CredentialSource,
    EntryPoint,
    build_audit_record,
)


class ApprovalDecision(BaseModel):
    accepted: bool
    denial_reason: str | None
    audit: ApprovalAuditRecord


class ApprovalGuard:
    def __init__(
        self,
        approver: Approver | None,
        *,
        pinned_fingerprints: frozenset[str] = frozenset(),
    ) -> None:
        self.approver = approver
        self.pinned_fingerprints = frozenset(f.strip() for f in pinned_fingerprints if f and f.strip())

    def authorize(
        self,
        request: ApprovalRequest,
        credential: ApprovalCredential | None,
        *,
        entry_point: EntryPoint,
        claimed_name: str = "",
        claimed_signoff: str = "",
        reason: str = "",
        now: datetime | None = None,
        credential_source: CredentialSource = "signed_key",
        approver_unavailable: bool = False,
    ) -> ApprovalDecision:
        """`credential_source` and `approver_unavailable` only shape the audit record: the
        first names the channel of an accepted credential, the second reports that the
        adapter failed to produce one (no console, timeout, wrong passphrase, no key)."""
        return self._decide(
            request,
            credential,
            entry_point=entry_point,
            forbid_mcp=True,
            claimed_name=claimed_name,
            claimed_signoff=claimed_signoff,
            reason=reason,
            now=now,
            credential_source=credential_source,
            approver_unavailable=approver_unavailable,
        )

    def verify_signature(
        self,
        request: ApprovalRequest,
        credential: ApprovalCredential | None,
        *,
        entry_point: EntryPoint,
        now: datetime | None = None,
    ) -> ApprovalDecision:
        """Checks an existing signature (e.g. a Baseline_Signature) with the same rules as
        `authorize`, except the entry-point rule: verifying a signature a human made earlier
        is not an approval, so MCP may verify but never sign (Requirement 7, D10)."""
        return self._decide(request, credential, entry_point=entry_point, forbid_mcp=False, now=now)

    def _decide(
        self,
        request: ApprovalRequest,
        credential: ApprovalCredential | None,
        *,
        entry_point: EntryPoint,
        forbid_mcp: bool,
        claimed_name: str = "",
        claimed_signoff: str = "",
        reason: str = "",
        now: datetime | None = None,
        credential_source: CredentialSource = "signed_key",
        approver_unavailable: bool = False,
    ) -> ApprovalDecision:
        moment = now or datetime.now(UTC)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        cred_ref = credential_ref(credential.signature) if credential is not None else ""

        def deny(code: str, fingerprint: str = "") -> ApprovalDecision:
            audit = build_audit_record(
                outcome="denied",
                entry_point=entry_point,
                credential_ref=cred_ref,
                key_fingerprint=fingerprint,
                claimed_name=claimed_name,
                claimed_signoff=claimed_signoff,
                reason=reason,
                denial_reason=code,
                now=moment,
            )
            return ApprovalDecision(accepted=False, denial_reason=code, audit=audit)

        if forbid_mcp and entry_point == "mcp":
            return deny("ENTRY_POINT_FORBIDDEN")
        if credential is None:
            return deny("APPROVER_UNAVAILABLE" if approver_unavailable else "CREDENTIAL_MISSING")
        if self.approver is None:
            return deny("APPROVER_UNAVAILABLE")
        try:
            verified = self.approver.verify(credential)
        except ApproverKeyNotRegisteredError:
            return deny("PUBLIC_KEY_NOT_REGISTERED")
        except CredentialInvalidError:
            return deny("SIGNATURE_INVALID")
        except ApproverUnavailableError:
            return deny("APPROVER_UNAVAILABLE")

        payload = verified.payload
        fingerprint = verified.key_fingerprint
        if payload != credential.payload or payload.key_fingerprint != fingerprint:
            return deny("SIGNATURE_INVALID", fingerprint)
        if payload.purpose != request.purpose:
            return deny("PURPOSE_MISMATCH", fingerprint)
        if payload.object_type != request.object_type or payload.object_id != request.object_id:
            return deny("OBJECT_ID_MISMATCH", fingerprint)
        if payload.content_sha256 != request.content_sha256:
            return deny("CONTENT_HASH_MISMATCH", fingerprint)
        if payload.expires_at is None:
            # Only baseline signatures are timeless (7.10); an approval must carry an expiry.
            if payload.purpose != "baseline":
                return deny("CREDENTIAL_EXPIRED", fingerprint)
        else:
            try:
                expires = parse_utc(payload.expires_at)
            except ValueError:
                return deny("SIGNATURE_INVALID", fingerprint)
            if moment > expires:
                return deny("CREDENTIAL_EXPIRED", fingerprint)
        if self.pinned_fingerprints and fingerprint not in self.pinned_fingerprints:
            return deny("FINGERPRINT_PIN_MISMATCH", fingerprint)

        audit = build_audit_record(
            outcome="approved",
            entry_point=entry_point,
            verified_label=verified.approver_label,
            key_fingerprint=fingerprint,
            credential_ref=cred_ref,
            credential_source=credential_source,
            claimed_name=claimed_name,
            claimed_signoff=claimed_signoff,
            reason=reason,
            now=moment,
        )
        return ApprovalDecision(accepted=True, denial_reason=None, audit=audit)


__all__ = ["ApprovalDecision", "ApprovalGuard"]
