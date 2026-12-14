"""Approval_Guard: pure-Python decision on Type-1 approval requests (Requirement 2).

The guard only knows the Approver_Port. It never inspects TTY state or free
strings; those reach the audit record as self-declared fields and nothing else.

Check order (first failure wins): entry point `mcp`; credential present; adapter
present; signature + registered key; purpose; object type + id; content hash;
expiry + 168h TTL cap; pinned fingerprint; single-use nonce replay (`authorize` only).
Denials are returned, not raised, so callers can record the attempt (Requirement 3.6).

Addresses Pain Points: A-01 (AI self-approving Type-1 decisions).
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel

from luna.core.errors import ApproverKeyNotRegisteredError
from luna.core.ports.approver import (
    MAX_APPROVAL_TTL_SECONDS,
    MAX_CLOCK_SKEW_SECONDS,
    ApprovalCredential,
    ApprovalRequest,
    Approver,
    ApproverUnavailableError,
    CredentialInvalidError,
    CredentialPayload,
    VerifiedCredential,
    credential_ref,
    parse_utc,
)
from luna.core.security.approval_audit import (
    ApprovalAuditRecord,
    CredentialSource,
    EntryPoint,
    build_audit_record,
)
from luna.core.security.nonce_store import InMemoryNonceStore, NonceStore

logger = logging.getLogger(__name__)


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
        nonce_store: NonceStore | None = None,
        max_ttl_seconds: int = MAX_APPROVAL_TTL_SECONDS,
    ) -> None:
        if max_ttl_seconds <= 0:
            raise ValueError("max_ttl_seconds must be > 0.")
        self.approver = approver
        self.pinned_fingerprints = frozenset(f.strip() for f in pinned_fingerprints if f and f.strip())
        self.nonce_store: NonceStore = nonce_store if nonce_store is not None else InMemoryNonceStore()
        self.max_ttl_seconds = max_ttl_seconds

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
            consume_nonce=True,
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
        `authorize`, except the entry-point and nonce-consumption rules: verifying a signature
        a human made earlier is repeatable and not an approval (Requirement 7, D10)."""
        return self._decide(
            request, credential, entry_point=entry_point, forbid_mcp=False, consume_nonce=False, now=now
        )

    def _decide(
        self,
        request: ApprovalRequest,
        credential: ApprovalCredential | None,
        *,
        entry_point: EntryPoint,
        forbid_mcp: bool,
        consume_nonce: bool,
        claimed_name: str = "",
        claimed_signoff: str = "",
        reason: str = "",
        now: datetime | None = None,
        credential_source: CredentialSource = "signed_key",
        approver_unavailable: bool = False,
    ) -> ApprovalDecision:
        moment = _as_utc(now)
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

        # Checks 1-2: entry point, then credential present.
        if forbid_mcp and entry_point == "mcp":
            return deny("ENTRY_POINT_FORBIDDEN")
        if credential is None:
            return deny("APPROVER_UNAVAILABLE" if approver_unavailable else "CREDENTIAL_MISSING")
        # Checks 3-4: adapter present, then signature against a registered key.
        verified, verify_denial = self._verify_through_port(credential)
        if verified is None:
            return deny(verify_denial)
        # Checks 5-9: what was signed must be exactly what is being approved, within TTL and pin.
        fingerprint = verified.key_fingerprint
        payload_denial, expires_at = self._payload_denial(request, credential, verified, moment)
        if payload_denial is not None:
            return deny(payload_denial, fingerprint)
        # Check 10 (BL-26 M3): consume single-use nonce for approvals (never for repeatable baseline verifies).
        if consume_nonce and expires_at is not None and not self.nonce_store.consume(
            verified.payload.nonce, expires_at, now=moment
        ):
            return deny("CREDENTIAL_REPLAYED", fingerprint)
        if consume_nonce and not self.pinned_fingerprints:
            logger.warning(
                "ApprovalGuard accepted key %s without pinned_fingerprints configured; "
                "any registered key in the approver registry is trusted.",
                fingerprint,
            )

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

    def _verify_through_port(self, credential: ApprovalCredential) -> tuple[VerifiedCredential | None, str]:
        """Checks 3-4: the adapter exists and verifies the signature. Returns (verified, "") or (None, code)."""
        if self.approver is None:
            return None, "APPROVER_UNAVAILABLE"
        try:
            return self.approver.verify(credential), ""
        except ApproverKeyNotRegisteredError:
            return None, "PUBLIC_KEY_NOT_REGISTERED"
        except CredentialInvalidError:
            return None, "SIGNATURE_INVALID"
        except ApproverUnavailableError:
            return None, "APPROVER_UNAVAILABLE"

    def _payload_denial(
        self,
        request: ApprovalRequest,
        credential: ApprovalCredential,
        verified: VerifiedCredential,
        moment: datetime,
    ) -> tuple[str | None, datetime | None]:
        """Checks 5-9 in order (first failure wins): verified payload equals the presented one,
        purpose, object type + id, content hash, expiry + TTL cap, pinned fingerprint."""
        payload = verified.payload
        fingerprint = verified.key_fingerprint
        if payload != credential.payload or payload.key_fingerprint != fingerprint:
            return "SIGNATURE_INVALID", None
        if payload.purpose != request.purpose:
            return "PURPOSE_MISMATCH", None
        if payload.object_type != request.object_type or payload.object_id != request.object_id:
            return "OBJECT_ID_MISMATCH", None
        if payload.content_sha256 != request.content_sha256:
            return "CONTENT_HASH_MISMATCH", None
        expiry_denial, expires_at = _expiry_denial(payload, moment, max_ttl_seconds=self.max_ttl_seconds)
        if expiry_denial is not None:
            return expiry_denial, None
        if self.pinned_fingerprints and fingerprint not in self.pinned_fingerprints:
            return "FINGERPRINT_PIN_MISMATCH", None
        return None, expires_at


def _as_utc(now: datetime | None) -> datetime:
    moment = now or datetime.now(UTC)
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _expiry_denial(
    payload: CredentialPayload, moment: datetime, *, max_ttl_seconds: int
) -> tuple[str | None, datetime | None]:
    """Only baseline signatures are timeless (7.10); an approval must carry a non-empty nonce,
    valid issued/expires bounds within `max_ttl_seconds` (BL-26 M3), and not have expired."""
    try:
        issued = parse_utc(payload.issued_at)
    except ValueError:
        return "SIGNATURE_INVALID", None
    if payload.expires_at is None:
        return (None, None) if payload.purpose == "baseline" else ("CREDENTIAL_EXPIRED", None)
    if not payload.nonce or not payload.nonce.strip():
        return "SIGNATURE_INVALID", None
    try:
        expires = parse_utc(payload.expires_at)
    except ValueError:
        return "SIGNATURE_INVALID", None
    if expires <= issued or issued > moment + timedelta(seconds=MAX_CLOCK_SKEW_SECONDS):
        return "SIGNATURE_INVALID", None
    if (expires - issued).total_seconds() > max_ttl_seconds:
        return "CREDENTIAL_TTL_EXCEEDED", None
    if moment > expires:
        return "CREDENTIAL_EXPIRED", None
    return None, expires


__all__ = ["ApprovalDecision", "ApprovalGuard"]
