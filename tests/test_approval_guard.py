"""Approval_Guard (Requirement 2): accept/deny rules, audit, properties 2 to 4."""
from __future__ import annotations

import ast
import base64
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from luna.core.ports.approver import ApprovalCredential, ApprovalRequest, Approver
from luna.core.security.approval_audit import DENIAL_REASONS
from luna.core.security.approval_guard import ApprovalGuard
from tests.approval_fakes import (
    FAKE_FINGERPRINT,
    OTHER_FINGERPRINT,
    HmacFakeApprover,
    build_payload,
)
from tests.conftest import FIXED_NOW

TTL = 300


def _cred(approver: HmacFakeApprover, request: ApprovalRequest, **payload_overrides: Any) -> ApprovalCredential:
    payload = build_payload(request, fingerprint=approver.fingerprint, ttl_seconds=TTL, issued_at=FIXED_NOW)
    if payload_overrides:
        payload = payload.model_copy(update=payload_overrides)
    return approver.sign_payload(payload)


def test_valid_credential_is_accepted_with_verified_audit(
    guard: ApprovalGuard, fake_approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]
) -> None:
    req = make_request()
    decision = guard.authorize(req, _cred(fake_approver, req), entry_point="cli", reason="ok", now=FIXED_NOW)
    assert decision.accepted is True
    assert decision.denial_reason is None
    audit = decision.audit
    assert audit.outcome == "approved"
    assert audit.identity == "fake-owner"
    assert audit.identity_verification == "verified"
    assert audit.channel == "signed_key"
    assert audit.entry_point == "cli"
    assert audit.reason == "ok"
    assert len(audit.credential_ref) == 16


def _denial_case(code: str, approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]):
    """Returns (guard, request, credential, entry_point, now) producing `code`."""
    req = make_request()
    good = _cred(approver, req)
    now = FIXED_NOW
    guard = ApprovalGuard(approver)
    entry = "cli"
    cred: ApprovalCredential | None = good
    if code == "ENTRY_POINT_FORBIDDEN":
        entry = "mcp"
    elif code == "CREDENTIAL_MISSING":
        cred = None
    elif code == "APPROVER_UNAVAILABLE":
        guard = ApprovalGuard(None)
    elif code == "SIGNATURE_INVALID":
        cred = good.model_copy(update={"signature": base64.b64encode(b"\x00" * 32).decode()})
    elif code == "PUBLIC_KEY_NOT_REGISTERED":
        cred = approver.sign_payload(good.payload.model_copy(update={"key_fingerprint": OTHER_FINGERPRINT}))
    elif code == "PURPOSE_MISMATCH":
        req = make_request(purpose="baseline")
    elif code == "OBJECT_ID_MISMATCH":
        req = make_request(object_id="CR-002")
    elif code == "CONTENT_HASH_MISMATCH":
        req = make_request(content_sha256="b" * 64)
    elif code == "CREDENTIAL_EXPIRED":
        now = FIXED_NOW + timedelta(seconds=TTL + 1)
    elif code == "CREDENTIAL_TTL_EXCEEDED":
        cred = _cred(
            approver,
            req,
            expires_at=(FIXED_NOW + timedelta(hours=168, seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
    elif code == "FINGERPRINT_PIN_MISMATCH":
        guard = ApprovalGuard(approver, pinned_fingerprints=frozenset({OTHER_FINGERPRINT}))
    elif code == "CREDENTIAL_REPLAYED":
        assert guard.authorize(req, good, entry_point="cli", now=now).accepted is True
    return guard, req, cred, entry, now


@pytest.mark.parametrize("code", DENIAL_REASONS)
def test_denial_matrix(code: str, fake_approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]) -> None:
    # cũ -> mới (BL-26 M3): thêm CREDENTIAL_TTL_EXCEEDED và CREDENTIAL_REPLAYED (10 -> 12).
    assert len(DENIAL_REASONS) == 12
    guard, req, cred, entry, now = _denial_case(code, fake_approver, make_request)
    decision = guard.authorize(req, cred, entry_point=entry, now=now)  # type: ignore[arg-type]
    assert decision.accepted is False
    assert decision.denial_reason == code
    assert decision.audit.outcome == "denied"
    assert decision.audit.denial_reason == code
    assert decision.audit.identity == "unknown"
    assert decision.audit.identity_verification == "unverified"
    assert decision.audit.entry_point == entry
    assert decision.audit.decided_at


def test_first_failing_check_wins(fake_approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]) -> None:
    req = make_request()
    cred = _cred(fake_approver, req)
    guard = ApprovalGuard(fake_approver, pinned_fingerprints=frozenset({OTHER_FINGERPRINT}))
    late = FIXED_NOW + timedelta(days=30)
    wrong = make_request(object_id="CR-009", content_sha256="c" * 64)
    assert guard.authorize(wrong, cred, entry_point="mcp", now=late).denial_reason == "ENTRY_POINT_FORBIDDEN"
    assert guard.authorize(wrong, None, entry_point="cli", now=late).denial_reason == "CREDENTIAL_MISSING"
    assert guard.authorize(wrong, cred, entry_point="cli", now=late).denial_reason == "OBJECT_ID_MISMATCH"
    assert guard.authorize(make_request(content_sha256="c" * 64), cred, entry_point="cli", now=late).denial_reason == (
        "CONTENT_HASH_MISMATCH"
    )
    assert guard.authorize(req, cred, entry_point="cli", now=late).denial_reason == "CREDENTIAL_EXPIRED"
    assert guard.authorize(req, cred, entry_point="cli", now=FIXED_NOW).denial_reason == "FINGERPRINT_PIN_MISMATCH"


def test_guard_verifies_only_through_port(
    fake_approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]
) -> None:
    req = make_request()
    cred = _cred(fake_approver, req)
    guard = ApprovalGuard(fake_approver)
    assert guard.authorize(req, cred, entry_point="cli", now=FIXED_NOW).accepted
    assert fake_approver.verify_calls == 1

    class RejectingApprover(Approver):
        def issue(self, request, *, ttl_seconds):  # pragma: no cover - not used
            raise AssertionError

        def verify(self, credential):
            from luna.core.ports.approver import CredentialInvalidError

            raise CredentialInvalidError("spy says no")

    assert ApprovalGuard(RejectingApprover()).authorize(req, cred, entry_point="cli", now=FIXED_NOW).denial_reason == (
        "SIGNATURE_INVALID"
    )
    src = Path(__file__).resolve().parent.parent / "luna" / "core" / "security" / "approval_guard.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not any(m.startswith(("luna.adapters", "cryptography")) for m in modules)


def test_missing_registered_key_is_denied(fake_approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]) -> None:
    req = make_request()
    cred = _cred(fake_approver, req)
    fake_approver.registry.clear()
    decision = ApprovalGuard(fake_approver).authorize(req, cred, entry_point="cli", now=FIXED_NOW)
    assert decision.denial_reason == "PUBLIC_KEY_NOT_REGISTERED"


def test_pinned_fingerprint_mismatch_is_denied(
    fake_approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]
) -> None:
    req = make_request()
    cred = _cred(fake_approver, req)
    pinned_ok = ApprovalGuard(fake_approver, pinned_fingerprints=frozenset({FAKE_FINGERPRINT, OTHER_FINGERPRINT}))
    assert pinned_ok.authorize(req, cred, entry_point="cli", now=FIXED_NOW).accepted
    pinned_bad = ApprovalGuard(fake_approver, pinned_fingerprints=frozenset({OTHER_FINGERPRINT}))
    assert pinned_bad.authorize(req, cred, entry_point="cli", now=FIXED_NOW).denial_reason == "FINGERPRINT_PIN_MISMATCH"


def test_accept_records_key_fingerprint(
    guard: ApprovalGuard, fake_approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]
) -> None:
    req = make_request()
    decision = guard.authorize(req, _cred(fake_approver, req), entry_point="cli", now=FIXED_NOW)
    assert decision.accepted
    assert decision.audit.key_fingerprint == FAKE_FINGERPRINT


def test_presigned_token_source_is_recorded_as_channel(
    guard: ApprovalGuard, fake_approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]
) -> None:
    req = make_request()
    decision = guard.authorize(
        req, _cred(fake_approver, req), entry_point="cli", now=FIXED_NOW, credential_source="presigned_token"
    )
    assert decision.audit.channel == "presigned_token"


def test_approve_credential_without_expiry_is_denied(
    guard: ApprovalGuard, fake_approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]
) -> None:
    req = make_request()
    cred = _cred(fake_approver, req, expires_at=None)
    assert guard.authorize(req, cred, entry_point="cli", now=FIXED_NOW).denial_reason == "CREDENTIAL_EXPIRED"


# --- Property 2: a credential is bound to what is approved -------------------------------

PROPERTY2_MUTATIONS = ["object_id", "content_byte", "purpose", "expiry"]


def property2_table(
    approver: Approver, sign: Callable[[Any], ApprovalCredential], fingerprint: str = FAKE_FINGERPRINT
) -> dict[str, bool]:
    base_req = ApprovalRequest(
        purpose="approve", object_type="cr", object_id="CR-001", content_sha256="a" * 64, summary=""
    )
    payload = build_payload(base_req, fingerprint=fingerprint, ttl_seconds=TTL, issued_at=FIXED_NOW)
    cred = sign(payload)
    guard = ApprovalGuard(approver)
    results = {"baseline_ok": guard.authorize(base_req, cred, entry_point="cli", now=FIXED_NOW).accepted}
    for mutation in PROPERTY2_MUTATIONS:
        req, now = base_req, FIXED_NOW
        if mutation == "object_id":
            req = base_req.model_copy(update={"object_id": "CR-002"})
        elif mutation == "content_byte":
            req = base_req.model_copy(update={"content_sha256": "b" + "a" * 63})
        elif mutation == "purpose":
            req = base_req.model_copy(update={"purpose": "baseline"})
        else:
            now = FIXED_NOW + timedelta(seconds=TTL, microseconds=1)
        results[mutation] = guard.authorize(req, cred, entry_point="cli", now=now).accepted
    return results


@pytest.mark.parametrize("mutation", PROPERTY2_MUTATIONS)
def test_property2_any_single_change_invalidates_credential(mutation: str, fake_approver: HmacFakeApprover) -> None:
    table = property2_table(fake_approver, fake_approver.sign_payload)
    assert table["baseline_ok"] is True
    assert table[mutation] is False


def test_property2_content_byte_change_through_real_hash() -> None:
    """A one-byte change of covered CR content changes the hash the guard compares."""
    from luna.core.security.content_hash import cr_content_sha256

    a = {"ticket_id": "CR-001", "title": "t", "description": "abc", "door_type": "type_1"}
    b = dict(a, description="abd")
    assert cr_content_sha256(a) != cr_content_sha256(b)


# --- Property 3: TTY and free strings carry no weight ------------------------------------

PROPERTY3_COMBOS = [
    (tty, name, signoff, cred_kind)
    for tty in (True, False)
    for name in ("", "Lead")
    for signoff in ("", "Owner OK via chat")
    for cred_kind in ("none", "invalid")
]


class _FakeStdin:
    def __init__(self, tty: bool) -> None:
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty

    def read(self, *_a: object) -> str:  # pragma: no cover - never called
        raise AssertionError("guard must not read stdin")

    readline = read


def property3_table(
    approver: Approver,
    sign: Callable[[Any], ApprovalCredential],
    monkeypatch,
    fingerprint: str = FAKE_FINGERPRINT,
) -> dict[tuple, bool]:
    import sys

    req = ApprovalRequest(purpose="approve", object_type="cr", object_id="CR-001", content_sha256="a" * 64)
    good = sign(build_payload(req, fingerprint=fingerprint, ttl_seconds=TTL, issued_at=FIXED_NOW))
    invalid = good.model_copy(update={"signature": base64.b64encode(b"\x09" * 48).decode()})
    guard = ApprovalGuard(approver)
    table: dict[tuple, bool] = {}
    for tty, name, signoff, kind in PROPERTY3_COMBOS:
        monkeypatch.setattr(sys, "stdin", _FakeStdin(tty))
        cred = None if kind == "none" else invalid
        decision = guard.authorize(
            req, cred, entry_point="cli", claimed_name=name, claimed_signoff=signoff, now=FIXED_NOW
        )
        table[(tty, name, signoff, kind)] = decision.accepted
    return table


def test_property3_tty_and_free_strings_never_grant_approval(fake_approver: HmacFakeApprover, monkeypatch) -> None:
    table = property3_table(fake_approver, fake_approver.sign_payload, monkeypatch)
    assert len(table) == 16
    assert not any(table.values()), {k: v for k, v in table.items() if v}


def test_claimed_strings_only_land_in_claimed_fields(
    fake_approver: HmacFakeApprover, make_request: Callable[..., ApprovalRequest]
) -> None:
    req = make_request()
    guard = ApprovalGuard(fake_approver)
    for cred in (None, _cred(fake_approver, req)):
        decision = guard.authorize(
            req, cred, entry_point="cli", claimed_name="Mallory", claimed_signoff="SIGNOFF-XYZ", now=FIXED_NOW
        )
        dumped = decision.audit.model_dump()
        assert dumped["claimed_name"] == "Mallory"
        assert dumped["claimed_signoff"] == "SIGNOFF-XYZ"
        others = {k: v for k, v in dumped.items() if k not in ("claimed_name", "claimed_signoff")}
        assert not any("Mallory" in str(v) or "SIGNOFF-XYZ" in str(v) for v in others.values())
        assert dumped["identity"] in ("unknown", "fake-owner")

# --- Property 4: rules do not depend on the adapter --------------------------------------


def _signing_key_signer(kit) -> Callable[[Any], ApprovalCredential]:
    from luna.core.ports.approver import signing_message

    def sign(payload: Any) -> ApprovalCredential:
        private_key, _ = kit.approver._unlock()
        signature = base64.b64encode(private_key.sign(signing_message(payload))).decode("ascii")
        return ApprovalCredential(payload=payload, signature=signature)

    return sign


def test_property4_rules_identical_across_adapters(signing_kit, monkeypatch) -> None:
    from tests.approval_fakes import LedgerFakeApprover

    fake1 = HmacFakeApprover()
    fake2 = LedgerFakeApprover()
    adapters = {
        "fake1_hmac": (fake1, fake1.sign_payload, FAKE_FINGERPRINT),
        "fake2_ledger": (fake2, fake2.sign_payload, FAKE_FINGERPRINT),
        "signing_key": (signing_kit.approver, _signing_key_signer(signing_kit), signing_kit.fingerprint),
    }
    p2 = {name: property2_table(a, s, fp) for name, (a, s, fp) in adapters.items()}
    p3 = {name: property3_table(a, s, monkeypatch, fp) for name, (a, s, fp) in adapters.items()}
    assert p2["fake1_hmac"] == p2["fake2_ledger"] == p2["signing_key"]
    assert p3["fake1_hmac"] == p3["fake2_ledger"] == p3["signing_key"]
    assert p2["fake1_hmac"]["baseline_ok"] is True
    assert not any(v for k, v in p2["fake1_hmac"].items() if k != "baseline_ok")
    assert not any(p3["fake1_hmac"].values())
