"""D3: content hash of approvable objects and Type-1 checkpoint classification."""
from __future__ import annotations

import copy
from typing import Any

import pytest

from luna.core.security.content_hash import (
    CHECKPOINT_GATE_TYPES,
    baseline_content_sha256,
    cr_content_sha256,
    is_type1_checkpoint,
    is_type1_session_checkpoint,
    session_checkpoint_content_sha256,
)
from luna.core.session_models import GateResult, HumanFeedbackEntry
from luna.core.state import PipelineStatus, SessionState
from luna.core.tickets import ChangeRequest, CRStatus, DoorType


def _cr(**overrides: Any) -> ChangeRequest:
    data: dict[str, Any] = {
        "ticket_id": "CR-001",
        "title": "Đổi schema",
        "description": "Thêm cột",
        "door_type": DoorType.TYPE_1,
        "impact_summary": "Ảnh hưởng DB",
        "affected_task_ids": ["T-2", "T-1"],
        "session_id": "s-1",
    }
    data.update(overrides)
    return ChangeRequest(**data)


def _session(**artifact_overrides: Any) -> SessionState:
    artifacts: dict[str, Any] = {
        "requirement": "Xây cổng VietQR",
        "planning_spec": {"tasks_breakdown": [{"task_id": "T-1"}]},
        "bezos_door_classification": {"door_type": "type_1_one_way", "reasons": ["DB"]},
        "synthetic": True,
    }
    artifacts.update(artifact_overrides)
    return SessionState(session_id="s-1", title="t", artifacts=artifacts)


CHECKPOINT = {"checkpoint_id": "hitl-type1-approval-s-1", "gate_type": "type1_door", "title": "x"}


def test_hash_ignores_status_history_and_decision_fields() -> None:
    cr = _cr()
    base = cr_content_sha256(cr)
    cr.status = CRStatus.HITL_PENDING
    cr.record_history("x", "CR_HITL_REQUESTED", {})
    cr.decision_actor = "someone"
    cr.decision_reason = "r"
    cr.approval_channel = "c"
    cr.human_signoff_ref = "h"
    cr.spec_version = "1.1"
    assert cr_content_sha256(cr) == base

    sess = _session()
    s_base = session_checkpoint_content_sha256(sess, CHECKPOINT)
    sess.status = PipelineStatus.HITL_PENDING
    sess.log_action("a", "b")
    sess.human_feedback_history.append(HumanFeedbackEntry(action="x", actor="y"))
    sess.artifacts.type1_door_approved = True
    sess.gate_results["g"] = GateResult(verdict="PASS")
    cp = dict(CHECKPOINT, title="other", resolved_by="Lead", pending=False)
    assert session_checkpoint_content_sha256(sess, cp) == s_base


def _cr_case(field: str, value: Any) -> tuple[str, str]:
    return cr_content_sha256(_cr()), cr_content_sha256(_cr(**{field: value}))


def _session_case(field: str, value: Any) -> tuple[str, str]:
    sess = _session()
    cp = dict(CHECKPOINT)
    base = session_checkpoint_content_sha256(sess, cp)
    if field == "session_id":
        sess.session_id = "s-2"
    elif field in ("checkpoint_id", "gate_type"):
        cp[field] = "changed"
    else:
        setattr(sess.artifacts, field, value)
    return base, session_checkpoint_content_sha256(sess, cp)


BASELINE = ("tests", "f" * 64, {"tests/test_a.py": "1" * 64, "tests/test_b.py": "2" * 64})


def _baseline_case(field: str, _value: Any) -> tuple[str, str]:
    test_dir, suite, fmap = BASELINE
    base = baseline_content_sha256(test_dir, suite, fmap)
    fmap2 = copy.deepcopy(fmap)
    if field == "test_dir":
        test_dir = "tests/unit"
    elif field == "suite_hash":
        suite = "e" * 64
    elif field == "files_map_value":
        fmap2["tests/test_a.py"] = "3" * 64
    else:
        fmap2["tests/test_c.py"] = fmap2.pop("tests/test_b.py")
    return base, baseline_content_sha256(test_dir, suite, fmap2)


COVERED_FIELD_CASES = [
    ("cr", "ticket_id", "CR-002"),
    ("cr", "title", "Khác"),
    ("cr", "description", "Khác"),
    ("cr", "door_type", DoorType.TYPE_2),
    ("cr", "impact_summary", "Khác"),
    ("cr", "affected_task_ids", ["T-1", "T-3"]),
    ("cr", "session_id", "s-2"),
    ("session_checkpoint", "session_id", None),
    ("session_checkpoint", "checkpoint_id", None),
    ("session_checkpoint", "gate_type", None),
    ("session_checkpoint", "requirement", "Khác"),
    ("session_checkpoint", "planning_spec", {"tasks_breakdown": []}),
    ("session_checkpoint", "bezos_door_classification", {"door_type": "type_2_two_way"}),
    ("test_baseline", "test_dir", None),
    ("test_baseline", "suite_hash", None),
    ("test_baseline", "files_map_value", None),
    ("test_baseline", "files_map_key", None),
]
_CASE_BUILDERS = {"cr": _cr_case, "session_checkpoint": _session_case, "test_baseline": _baseline_case}


@pytest.mark.parametrize(("object_type", "field", "value"), COVERED_FIELD_CASES)
def test_hash_changes_when_any_covered_field_changes(object_type: str, field: str, value: Any) -> None:
    before, after = _CASE_BUILDERS[object_type](field, value)
    assert before != after


def test_affected_task_ids_order_does_not_matter() -> None:
    assert cr_content_sha256(_cr(affected_task_ids=["T-1", "T-2"])) == cr_content_sha256(
        _cr(affected_task_ids=["T-2", "T-1"])
    )


EXPECTED_TYPE1 = {
    ("intake_gate", "type_1_one_way"): False,
    ("intake_gate", "type_2_two_way"): False,
    ("intake_self_evaluated", "type_1_one_way"): False,
    ("intake_self_evaluated", "type_2_two_way"): False,
    ("planning_gate", "type_1_one_way"): True,
    ("planning_gate", "type_2_two_way"): False,
    ("dependency_audit", "type_1_one_way"): True,
    ("dependency_audit", "type_2_two_way"): False,
    ("type1_door", "type_1_one_way"): True,
    ("type1_door", "type_2_two_way"): True,
}


@pytest.mark.parametrize(("gate", "door"), sorted(EXPECTED_TYPE1))
def test_type1_checkpoint_classification_matrix(gate: str, door: str) -> None:
    assert gate in CHECKPOINT_GATE_TYPES
    expected = EXPECTED_TYPE1[(gate, door)]
    assert is_type1_checkpoint(gate, {"door_type": door}) is expected
    sess = _session(bezos_door_classification={"door_type": door})
    assert is_type1_session_checkpoint(sess, {"checkpoint_id": "c", "gate_type": gate}) is expected
