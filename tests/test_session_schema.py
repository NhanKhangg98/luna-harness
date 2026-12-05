"""Session_State schema: typed fields, version, migration, error codes (Requirement 21)."""

from __future__ import annotations

import json
import types
import typing
from enum import Enum
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from luna.core.rework import HITLCheckpoint, ReworkRoundRecord
from luna.core.security.approval_requests import session_approval_request, session_is_type1_pending
from luna.core.security.content_hash import session_checkpoint_content_sha256
from luna.core.session_models import (
    AuditLogEntry,
    DoorClassification,
    GateResult,
    HumanFeedbackEntry,
    SessionArtifacts,
    TaskExecutionRecord,
)
from luna.core.state import SessionState

SEVEN_FIELDS = (
    "artifacts",
    "gate_results",
    "rework_history",
    "pending_checkpoint",
    "human_feedback_history",
    "task_executions",
    "audit_log",
)


def _leaf_types(annotation: Any) -> list[Any]:
    """Every type an annotation is made of, with `list`, `dict` and `|` taken apart."""
    origin = typing.get_origin(annotation)
    if origin in (list, dict, typing.Union, types.UnionType):
        leaves: list[Any] = []
        for arg in typing.get_args(annotation):
            leaves.extend(_leaf_types(arg))
        return leaves
    return [annotation]


def test_seven_fields_have_concrete_types() -> None:
    """Requirement 21.1: no field is `dict[str, Any]` or `list[dict[str, Any]]` any more."""
    for name in SEVEN_FIELDS:
        annotation = SessionState.model_fields[name].annotation
        leaves = _leaf_types(annotation)
        assert typing.Any not in leaves, f"{name}: {annotation}"
        concrete = [leaf for leaf in leaves if leaf is not type(None) and leaf is not str]
        assert concrete, f"{name}: {annotation}"
        for leaf in concrete:
            assert isinstance(leaf, type) and issubclass(leaf, BaseModel), f"{name}: {leaf} is not a model"


def test_seven_fields_hold_the_expected_models() -> None:
    session = SessionState(session_id="typed-1", title="t")
    assert isinstance(session.artifacts, SessionArtifacts)
    session.gate_results["g"] = GateResult(verdict="PASS", score=4.0)
    session.log_action("a", "ACT", {"step": 1})
    assert isinstance(session.audit_log[0], AuditLogEntry)
    assert session.rework_history == [] and session.pending_checkpoint is None
    assert session.human_feedback_history == [] and session.task_executions == {}


def test_models_in_the_seven_fields_reject_unknown_keys_and_wrong_types() -> None:
    session = SessionState(session_id="typed-2", title="t")
    with pytest.raises(ValidationError):
        session.artifacts.not_an_artifact = 1  # type: ignore[attr-defined]
    with pytest.raises(ValidationError):
        session.artifacts.requirement = 5  # type: ignore[assignment]
    # A value that could not be written back to JSON must fail where it is written, not on the next read.
    with pytest.raises(ValidationError):
        session.artifacts.intake_analysis = {"x": object()}  # type: ignore[dict-item]
    with pytest.raises(ValidationError):
        GateResult(not_a_gate_key=1)  # type: ignore[call-arg]


def test_none_fields_are_left_out_of_the_session_file(tmp_path: Path) -> None:
    """The file keeps the Luna v0.3.0 shape: an artifact that is not set is absent, not `null`."""
    session = SessionState(session_id="sparse-1", title="t")
    session.artifacts.requirement = "Xây API thanh toán"
    session.gate_results["Readiness_Gate_6Dim"] = GateResult(score=4.0, verdict="PASS", threshold=3.5)
    session.human_feedback_history.append(HumanFeedbackEntry(action="approve", actor="Lead", reason="ok"))
    data = json.loads(session.model_dump_json())
    assert data["artifacts"] == {"requirement": "Xây API thanh toán"}
    assert data["gate_results"]["Readiness_Gate_6Dim"] == {"verdict": "PASS", "score": 4.0, "threshold": 3.5}
    assert "claimed_name" not in data["human_feedback_history"][0]
    assert data["pending_checkpoint"] is None  # a top-level field keeps its null, as v0.3.0 wrote it


def test_log_action_stores_the_json_form_of_its_details() -> None:
    class Level(str, Enum):
        HIGH = "high"

    session = SessionState(session_id="log-1", title="t")
    session.log_action("a", "ACT", {"level": Level.HIGH, "path": Path("x/y"), "ids": {"b"}})
    details = session.audit_log[-1].details
    assert details == {"level": "high", "path": str(Path("x/y")), "ids": ["b"]}


def test_every_field_survives_a_json_round_trip() -> None:
    session = SessionState(session_id="rt-1", title="t")
    session.artifacts.requirement = "r"
    session.artifacts.bezos_door_classification = DoorClassification(door_type="type_1_one_way", reasons=["DB"])
    session.gate_results["Intake_Readiness_Gate"] = GateResult(score=4.2, verdict="PASS", threshold=3.5, round=1)
    session.rework_history.append(ReworkRoundRecord(phase="b0_intake", round_number=1, approved=True))
    session.pending_checkpoint = HITLCheckpoint(
        checkpoint_id="c-1", phase="b0_intake", gate_type="intake_gate", title="t", description="d"
    )
    session.human_feedback_history.append(HumanFeedbackEntry(action="feedback", actor="Lead", feedback="more"))
    session.task_executions["TASK-01"] = TaskExecutionRecord(task_id="TASK-01", title="T")
    session.log_action("a", "ACT", {"n": 1})
    again = SessionState.model_validate_json(session.model_dump_json())
    assert again == session


# ---- Type-1 detection must not depend on how the checkpoint is stored (design D27) ---------


def _type1_session() -> SessionState:
    session = SessionState(session_id="t1-1", title="t")
    session.artifacts.requirement = "Đổi schema bảng orders"
    session.artifacts.planning_spec = {"tasks_breakdown": [{"task_id": "T-1"}]}
    session.artifacts.bezos_door_classification = DoorClassification(door_type="type_1_one_way", reasons=["DB schema"])
    session.pending_checkpoint = HITLCheckpoint(
        checkpoint_id="hitl-planning-t1-1", phase="b0_planning", gate_type="planning_gate", title="Plan", description="d"
    )
    return session


def test_typed_pending_checkpoint_is_still_seen_as_type1() -> None:
    """A Type-1 plan behind a typed `HITLCheckpoint` must still need a credential (fail-closed)."""
    session = _type1_session()
    assert session_is_type1_pending(session) is True
    request = session_approval_request(session)
    assert request.object_type == "session_checkpoint"
    assert request.object_id == "hitl-planning-t1-1"
    assert "DB schema" in request.summary


def test_type2_plan_behind_typed_checkpoint_is_not_type1() -> None:
    session = _type1_session()
    session.artifacts.bezos_door_classification = DoorClassification(door_type="type_2_two_way", reasons=[])
    assert session_is_type1_pending(session) is False


def test_checkpoint_content_hash_is_the_same_for_typed_and_plain_session() -> None:
    """The hash a presigned token was bound to before 21.1 still verifies after it."""
    session = _type1_session()
    assert session.pending_checkpoint is not None
    plain = types.SimpleNamespace(
        session_id="t1-1",
        artifacts={
            "requirement": "Đổi schema bảng orders",
            "planning_spec": {"tasks_breakdown": [{"task_id": "T-1"}]},
            "bezos_door_classification": {"door_type": "type_1_one_way", "reasons": ["DB schema"]},
        },
    )
    checkpoint = session.pending_checkpoint.model_dump(mode="json")
    assert session_checkpoint_content_sha256(session, checkpoint) == session_checkpoint_content_sha256(plain, checkpoint)
    assert session_checkpoint_content_sha256(session, session.pending_checkpoint) == session_checkpoint_content_sha256(
        plain, checkpoint
    )


# ---- artifacts that have a core model (Owner choice B, 2026-12-05) --------------------------


def test_dependency_registry_audit_artifact_is_the_core_model(tmp_path: Path) -> None:
    from luna.core.persistence import SessionStorage
    from luna.core.security.registry_audit import DependencyRegistryAudit, RegistryAuditResult

    result = DependencyRegistryAudit().audit_packages({"requests", "definitely-not-a-real-package-xyz"})
    session = SessionState(session_id="audit-1", title="t")
    session.artifacts.dependency_registry_audit = result
    storage = SessionStorage(tmp_path)
    storage.save(session)
    loaded = storage.get("audit-1")
    assert loaded is not None
    assert isinstance(loaded.artifacts.dependency_registry_audit, RegistryAuditResult)
    assert loaded.artifacts.dependency_registry_audit == result
    with pytest.raises(ValidationError):
        session.artifacts.dependency_registry_audit = {"passed": "not-a-bool-or-anything"}  # type: ignore[assignment]


def test_malformed_stored_signature_is_tampered_baseline_not_an_unreadable_session(tmp_path: Path) -> None:
    """`baseline_test_signature` stays JSON in the session: typed, a tampered signature would make the
    whole session unreadable and the caller would never see TAMPERED_BASELINE (Owner choice B, task 26.1)."""
    from luna.application.verification import VerificationService
    from luna.core.persistence import SessionStorage
    from luna.core.security.approval_guard import ApprovalGuard
    from luna.core.security.test_integrity import TAMPERED_BASELINE

    storage = SessionStorage(tmp_path)
    storage.save(SessionState(session_id="tamper-1", title="t"))
    path = tmp_path / "tamper-1.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["artifacts"] = {
        "baseline_test_dir": "suite",
        "baseline_test_suite_hash": "a" * 64,
        "baseline_test_files_map": {},
        "baseline_test_signature": {"payload": "garbage"},
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    outcome = VerificationService(session_storage=storage, actor="t").verify_baseline(
        tmp_path, "suite", ApprovalGuard(None), session_id="tamper-1", baseline_file=tmp_path / "unused.json"
    )
    assert outcome.status == TAMPERED_BASELINE
