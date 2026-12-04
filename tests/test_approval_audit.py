"""Audit_Trail records say only what is known (Requirement 3, D8)."""
from __future__ import annotations

import itertools
import sys
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from luna.core.security.approval_audit import (
    build_audit_record,
    write_cr_audit,
    write_session_audit,
)

FP = "SHA256:" + "f" * 64
OUTCOMES = ("approved", "rejected", "denied")
ENTRY_POINTS = ("cli", "mcp")
LABELS = (None, "", "lukas")
FINGERPRINTS = ("", FP)
REFS = ("", "0123456789abcdef")
NAMES = ("", "Lead")
SIGNOFFS = ("", "OWNER-OK-42")
SOURCES = ("signed_key", "presigned_token")

ALL_COMBOS = list(itertools.product(OUTCOMES, ENTRY_POINTS, LABELS, FINGERPRINTS, REFS, NAMES, SIGNOFFS, SOURCES))


@pytest.mark.parametrize("combo", ALL_COMBOS, ids=lambda c: "-".join(str(x) or "_" for x in c))
def test_property5_identity_known_implies_verified_with_refs(combo) -> None:
    outcome, entry, label, fp, ref, name, signoff, source = combo
    rec = build_audit_record(
        outcome=outcome,
        entry_point=entry,
        verified_label=label,
        key_fingerprint=fp,
        credential_ref=ref,
        credential_source=source,
        claimed_name=name,
        claimed_signoff=signoff,
        reason="r",
        denial_reason="CREDENTIAL_MISSING" if outcome == "denied" else "",
    )
    if rec.identity != "unknown":
        assert rec.identity_verification == "verified"
        assert rec.credential_ref and rec.key_fingerprint
        assert rec.channel in ("signed_key", "presigned_token")
    else:
        assert rec.identity_verification == "unverified"
        assert rec.channel == ("mcp" if entry == "mcp" else "cli_unverified")
    if rec.identity_verification == "verified":
        assert rec.identity == label
    for free in (name, signoff):
        if free:
            dumped = rec.model_dump()
            holders = {k for k, v in dumped.items() if free in str(v)}
            assert holders <= {"claimed_name", "claimed_signoff"}
    assert rec.claimed_name == name and rec.claimed_signoff == signoff
    assert "Lead" != rec.identity


def test_unverified_decision_records_unknown_identity() -> None:
    rec = build_audit_record(outcome="approved", entry_point="cli", reason="Type-2 ok")
    assert (rec.identity, rec.identity_verification, rec.channel) == ("unknown", "unverified", "cli_unverified")
    assert rec.credential_ref == "" and rec.key_fingerprint == ""


def test_tty_only_caller_records_cli_unverified(monkeypatch) -> None:
    class _Tty:
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(sys, "stdin", _Tty())
    rec = build_audit_record(outcome="approved", entry_point="cli", claimed_name="Lead")
    assert rec.channel == "cli_unverified"
    assert rec.identity == "unknown"


def test_actor_value_goes_to_claimed_name_only() -> None:
    rec = build_audit_record(outcome="rejected", entry_point="cli", claimed_name="Lukas")
    assert rec.claimed_name == "Lukas"
    assert rec.identity == "unknown"
    cr = SimpleNamespace(history=[], decision_actor="", decision_claimed_name="", approval_channel="",
                         human_signoff_ref="", updated_at=None)
    write_cr_audit(cr, rec, action="CR_REJECTED")
    assert cr.decision_actor == "unknown"
    assert cr.decision_claimed_name == "Lukas"
    assert cr.history[-1]["actor"] == "unknown"
    assert cr.history[-1]["details"]["claimed_name"] == "Lukas"


def test_denied_attempt_records_time_entry_point_and_reason() -> None:
    moment = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
    rec = build_audit_record(
        outcome="denied", entry_point="mcp", denial_reason="ENTRY_POINT_FORBIDDEN", reason="agent", now=moment
    )
    assert rec.decided_at == moment.isoformat()
    assert rec.entry_point == "mcp"
    assert rec.denial_reason == "ENTRY_POINT_FORBIDDEN"
    cr = SimpleNamespace(history=[], decision_actor="old", decision_claimed_name="", approval_channel="",
                         human_signoff_ref="", updated_at=None)
    write_cr_audit(cr, rec, action="CR_APPROVAL_DENIED")
    assert cr.decision_actor == "old"  # a denial is not a decision
    assert cr.history[-1]["details"]["denial_reason"] == "ENTRY_POINT_FORBIDDEN"
    session = SimpleNamespace(audit_log=[], human_feedback_history=[], updated_at=None)
    write_session_audit(session, rec, action="HITL_APPROVAL_DENIED", checkpoint={"checkpoint_id": "c"},
                        include_feedback_history=False)
    assert session.audit_log[-1]["details"]["denial_reason"] == "ENTRY_POINT_FORBIDDEN"
    assert session.audit_log[-1]["details"]["entry_point"] == "mcp"
    assert session.audit_log[-1]["timestamp"] == moment.isoformat()
    assert session.human_feedback_history == []


def test_lead_is_never_a_default() -> None:
    import inspect

    from luna.core.security import approval_audit

    assert '"Lead"' not in inspect.getsource(approval_audit)
