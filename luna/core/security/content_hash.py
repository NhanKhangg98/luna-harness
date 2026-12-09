"""Content hashes of approvable objects and Type-1 classification of session checkpoints (D3).

The hash covers only what the human approves. It excludes status, history,
timestamps and decision fields, so a credential issued while an object is
HITL_PENDING still verifies at approval time, and any change to the approved
content invalidates it (Requirement 2.7).

Functions accept Pydantic models or plain mappings to avoid import cycles with
`luna.core.tickets` and `luna.core.state`.

Addresses Pain Points: A-01 (approval bound to the exact content approved).
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from luna.core.ports.approver import canonical_json

TYPE1_DOOR_GATE = "type1_door"
PLAN_DEPENDENT_GATES = frozenset({"planning_gate", "dependency_audit"})
TYPE1_PLAN_DOOR = "type_1_one_way"
CHECKPOINT_GATE_TYPES = (
    "intake_gate",
    "intake_self_evaluated",
    "planning_gate",
    "dependency_audit",
    "type1_door",
)


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _plain(value: Any) -> Any:
    """Convert enums and models to JSON-safe primitives."""
    if hasattr(value, "model_dump"):
        return _plain(value.model_dump(mode="json"))
    if hasattr(value, "value") and not isinstance(value, (str, int, float, bool)):
        return value.value
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, str) or value is None or isinstance(value, (int, float, bool)):
        return value
    return str(value)


def _sha256(data: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(_plain(data))).hexdigest()


def cr_content_sha256(cr: Any) -> str:
    """Hash of a Change Request: ticket_id, title, description, door_type, impact_summary,
    affected_task_ids (sorted), session_id."""
    return _sha256(
        {
            "ticket_id": _get(cr, "ticket_id", ""),
            "title": _get(cr, "title", ""),
            "description": _get(cr, "description", ""),
            "door_type": _plain(_get(cr, "door_type", "")),
            "impact_summary": _get(cr, "impact_summary", ""),
            "affected_task_ids": sorted(str(t) for t in (_get(cr, "affected_task_ids") or [])),
            "session_id": _get(cr, "session_id"),
        }
    )


def cr_classification_sha256(cr: Any) -> str:
    """Hash of what the approver signs to classify a Change Request as Type-2 (1B): ticket_id, title,
    description, session_id and the target door. The impact summary is not part of it: it is given in the same
    `assess` call that the signature unlocks."""
    return _sha256(
        {
            "purpose": "classify",
            "ticket_id": _get(cr, "ticket_id", ""),
            "title": _get(cr, "title", ""),
            "description": _get(cr, "description", ""),
            "session_id": _get(cr, "session_id"),
            "door_type": "type_2",
        }
    )


def session_checkpoint_content_sha256(session: Any, checkpoint: Any) -> str:
    """Hash of a session HITL checkpoint: session_id, checkpoint_id, gate_type and the
    requirement, planning_spec and bezos_door_classification artifacts."""
    artifacts = _get(session, "artifacts") or {}
    return _sha256(
        {
            "session_id": _get(session, "session_id", ""),
            "checkpoint_id": _get(checkpoint, "checkpoint_id", ""),
            "gate_type": _get(checkpoint, "gate_type", ""),
            "requirement": _get(artifacts, "requirement"),
            "planning_spec": _get(artifacts, "planning_spec"),
            "bezos_door_classification": _get(artifacts, "bezos_door_classification"),
        }
    )


def baseline_content_sha256(test_dir: str, suite_hash: str, files_map: Mapping[str, str]) -> str:
    """Hash of a Test_Integrity_Guard baseline: test_dir, suite_hash, files_map."""
    return _sha256(
        {
            "test_dir": str(test_dir),
            "suite_hash": str(suite_hash),
            "files_map": {str(k): str(v) for k, v in files_map.items()},
        }
    )


def is_type1_checkpoint(gate_type: str, door_classification: Any) -> bool:
    """D3: `type1_door`, or `planning_gate`/`dependency_audit` when the plan is Type-1."""
    gate = str(gate_type or "")
    if gate == TYPE1_DOOR_GATE:
        return True
    if gate in PLAN_DEPENDENT_GATES:
        door = _get(door_classification, "door_type") if door_classification is not None else None
        return str(_plain(door)) == TYPE1_PLAN_DOOR
    return False


def is_type1_session_checkpoint(session: Any, checkpoint: Any) -> bool:
    artifacts = _get(session, "artifacts") or {}
    return is_type1_checkpoint(
        str(_get(checkpoint, "gate_type", "")),
        _get(artifacts, "bezos_door_classification"),
    )


def session_door_reasons(session: Any) -> list[str]:
    """Type-1 reasons stored with the plan's door classification (typed model or plain mapping)."""
    artifacts = _get(session, "artifacts") or {}
    door = _get(artifacts, "bezos_door_classification")
    return [str(r) for r in (_get(door, "reasons") or [])] if door is not None else []


__all__ = [
    "CHECKPOINT_GATE_TYPES",
    "baseline_content_sha256",
    "cr_classification_sha256",
    "cr_content_sha256",
    "is_type1_checkpoint",
    "is_type1_session_checkpoint",
    "session_checkpoint_content_sha256",
    "session_door_reasons",
]
