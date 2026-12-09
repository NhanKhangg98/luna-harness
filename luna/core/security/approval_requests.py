"""Builds ApprovalRequest objects for CRs, session checkpoints and baselines (D3, D6).

`summary` is what the human approver sees before typing the passphrase (2.16):
CR title + impact assessment; checkpoint title + Type-1 reasons of the plan.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

from luna.core.errors import InvalidInputError
from luna.core.ports.approver import ApprovalRequest
from luna.core.security.content_hash import (
    baseline_content_sha256,
    cr_classification_sha256,
    cr_content_sha256,
    is_type1_session_checkpoint,
    session_checkpoint_content_sha256,
    session_door_reasons,
)

#: How much of a CR description the classification request shows the approver (the signed hash covers all of it).
CLASSIFY_SUMMARY_DESCRIPTION_CHARS = 300


def cr_is_type1(cr: Any) -> bool:
    door = getattr(cr, "door_type", None)
    return str(getattr(door, "value", door)) == "type_1"


def cr_approval_request(cr: Any) -> ApprovalRequest:
    title = str(getattr(cr, "title", "") or "")
    impact = str(getattr(cr, "impact_summary", "") or "")
    summary = f"{title} | Đánh giá tác động: {impact}" if impact else title
    return ApprovalRequest(
        purpose="approve",
        object_type="cr",
        object_id=str(cr.ticket_id),
        content_sha256=cr_content_sha256(cr),
        summary=summary,
    )


def cr_classification_request(cr: Any) -> ApprovalRequest:
    """The request the approver is shown before signing that a CR may be Type-2 (reversible, approvable later
    without a signature). It names the CR and what Type-2 will mean."""
    title = str(getattr(cr, "title", "") or "")
    # The hash covers the description and the linked session, so the approver must see them before signing.
    description = " ".join(str(getattr(cr, "description", "") or "").split())
    if len(description) > CLASSIFY_SUMMARY_DESCRIPTION_CHARS:
        description = description[:CLASSIFY_SUMMARY_DESCRIPTION_CHARS].rstrip() + "..."
    session_id = str(getattr(cr, "session_id", "") or "") or "-"
    return ApprovalRequest(
        purpose="classify",
        object_type="cr",
        object_id=str(cr.ticket_id),
        content_sha256=cr_classification_sha256(cr),
        summary=(
            f"{title} | Mô tả: {description} | Phiên liên kết: {session_id} | "
            "Phân loại Type-2: coi là đảo ngược được, về sau duyệt không cần chữ ký"
        ),
    )


def session_pending_checkpoint(session: Any) -> Mapping[str, Any] | None:
    """The pending checkpoint of a session as a plain mapping (JSON form), or None.

    A session holds a typed `HITLCheckpoint`; plain mappings are accepted for callers that build one by hand.
    Returning None for the typed form would let a Type-1 checkpoint through unguarded, so both forms are
    handled here and `tests/test_session_schema.py` pins the typed one.
    """
    checkpoint = getattr(session, "pending_checkpoint", None)
    if isinstance(checkpoint, Mapping):
        return checkpoint
    if isinstance(checkpoint, BaseModel):
        return checkpoint.model_dump(mode="json")
    return None


def session_is_type1_pending(session: Any) -> bool:
    checkpoint = session_pending_checkpoint(session)
    return checkpoint is not None and is_type1_session_checkpoint(session, checkpoint)


def session_approval_request(session: Any, checkpoint: Mapping[str, Any] | None = None) -> ApprovalRequest:
    cp = checkpoint if checkpoint is not None else session_pending_checkpoint(session)
    if cp is None:
        raise InvalidInputError(f"Session '{getattr(session, 'session_id', '')}' has no pending checkpoint.")
    reasons = session_door_reasons(session)
    title = str(cp.get("title", "") or "")
    summary = f"{title} | Lý do Type-1: {'; '.join(str(r) for r in reasons)}" if reasons else title
    return ApprovalRequest(
        purpose="approve",
        object_type="session_checkpoint",
        object_id=str(cp.get("checkpoint_id", "")),
        content_sha256=session_checkpoint_content_sha256(session, cp),
        summary=summary,
    )


def baseline_approval_request(test_dir: str, suite_hash: str, files_map: Mapping[str, str]) -> ApprovalRequest:
    return ApprovalRequest(
        purpose="baseline",
        object_type="test_baseline",
        object_id=str(test_dir),
        content_sha256=baseline_content_sha256(test_dir, suite_hash, files_map),
        summary=f"Test baseline {test_dir}: {len(files_map)} file(s), suite {suite_hash[:16]}",
    )


__all__ = [
    "baseline_approval_request",
    "cr_approval_request",
    "cr_classification_request",
    "cr_is_type1",
    "session_approval_request",
    "session_is_type1_pending",
    "session_pending_checkpoint",
]
