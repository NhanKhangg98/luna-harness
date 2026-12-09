"""Typed building blocks of Session_State (Requirement 21.1, D27).

Seven fields of `SessionState` used to be `dict[str, Any]` / `list[dict[str, Any]]`. They now carry
the models below. Nothing here imports another `luna` package except modules of `luna.core`, so the
Import_Contract of `luna.core` still holds.

`dependency_registry_audit` uses its core model `RegistryAuditResult` (Owner choice B, 2026-12-05).
`baseline_test_signature` also has a core model (`ApprovalCredential`) but stays JSON: `check_baseline_signature`
must see a malformed signature and answer TAMPERED_BASELINE; typed here, a tampered session file would not
load at all and the caller would only see "session not found". Phase outputs that live in
other packages (`IntakeAnalysisResult`, `PlanningSpec`, `BreakerReport`, `LiveExecutionReport`, reviewer
verdicts) are stored as `JsonObject` (backlog BL-17): `luna.core` may not import those
packages (Requirement 18.2), and the stored form is the JSON the model dumped.

Every model that has optional keys drops a `None` value when it is serialized (`SparseModel`), so a
session file keeps the shape Luna v0.3.0 wrote: an absent key, not `"key": null`.
"""
from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    SerializerFunctionWrapHandler,
    model_serializer,
)

from luna.core.security.registry_audit import RegistryAuditResult

JsonObject = dict[str, JsonValue]


class SparseModel(BaseModel):
    """Strict model that omits `None` fields from its serialized form and validates every assignment.

    NaN and infinity are refused (also inside `JsonObject` values): JSON has no literal for them, so Pydantic
    writes `null` and the value read back differs, or a required float makes the file unreadable
    (Requirement 21.6, measured in task 26.4).
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True, allow_inf_nan=False)

    @model_serializer(mode="wrap")
    def _omit_none(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        return {key: value for key, value in data.items() if value is not None}


class GateResult(SparseModel):
    """Outcome of one quality gate in `SessionState.gate_results`.

    The union of the keys the gates write (Intake, Planning, Readiness 6-dim, Adversarial Breaker,
    Live Execution, Test Integrity). A gate sets the keys it has; the rest stay absent.
    """

    verdict: str | None = None
    score: float | None = None
    threshold: float | None = None
    round: int | None = None
    approved: bool | None = None
    trust_level: str | None = None
    verified: bool | None = None
    target: str | None = None
    passed: bool | None = None
    baseline_status: str | None = None
    denial_reason: str | None = None
    expected_hash: str | None = None
    actual_hash: str | None = None
    tampered_files: list[str] | None = None
    key_fingerprint: str | None = None
    unhandled_500_errors: int | None = None
    network_errors: int | None = None


class ModelDiversity(SparseModel):
    """Producer vs Reviewer model independence of one pipeline pair (Q-05)."""

    producer: str
    reviewer: str
    diversity_level: str
    is_same_model: bool
    warning: str = ""


class DoorClassification(SparseModel):
    """Bezos door classification of a plan (`door_type` is the enum value, e.g. `type_1_one_way`)."""

    door_type: str
    reasons: list[str] = Field(default_factory=list)


class KBPreflightSummary(SparseModel):
    """Counts of what the KB pre-flight handed to Intake."""

    active_principles_count: int = 0
    system_reality_count: int = 0
    revisit_alerts_count: int = 0
    estimated_tokens: int = 0


class SessionArtifacts(SparseModel):
    """Every artifact a session can hold; an absent artifact is `None`."""

    requirement: str | None = None
    synthetic: bool | None = None
    intake_analysis: JsonObject | None = None
    kb_preflight_context: KBPreflightSummary | None = None
    independent_review: JsonObject | None = None
    planning_spec: JsonObject | None = None
    planning_review: JsonObject | None = None
    model_diversity: dict[str, ModelDiversity] | None = None
    bezos_door_classification: DoorClassification | None = None
    dependency_registry_audit: RegistryAuditResult | None = None
    type1_door_approved: bool | None = None
    breaker_report: JsonObject | None = None
    live_execution_report: JsonObject | None = None
    baseline_test_dir: str | None = None
    baseline_test_suite_hash: str | None = None
    baseline_test_files_map: dict[str, str] | None = None
    baseline_test_signature: JsonObject | None = None  # stays JSON on purpose, see module docstring


class AuditLogEntry(SparseModel):
    """One line of `SessionState.audit_log`."""

    timestamp: str
    actor: str
    action: str
    details: JsonObject = Field(default_factory=dict)


class HumanFeedbackEntry(SparseModel):
    """One human decision in `SessionState.human_feedback_history`.

    `reason`, `feedback` and `claimed_name` come from the v0.3.0 shape; the remaining optional keys
    are the approval audit fields of D8 (`ApprovalAuditRecord`).
    """

    checkpoint_id: str = ""
    phase: str = ""
    action: str
    actor: str
    timestamp: str | None = None
    reason: str | None = None
    feedback: str | None = None
    claimed_name: str | None = None
    decided_at: str | None = None
    entry_point: str | None = None
    outcome: str | None = None
    identity: str | None = None
    identity_verification: str | None = None
    channel: str | None = None
    claimed_signoff: str | None = None
    credential_ref: str | None = None
    key_fingerprint: str | None = None
    denial_reason: str | None = None


class TaskStatus(str, Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    BLOCKED = "BLOCKED"
    DONE = "DONE"


class TaskExecutionRecord(BaseModel):
    """Execution tracking record for a single PlanningSpec PlanTask (`luna.core.tasks` re-exports it)."""

    task_id: str
    title: str
    layer: str = "core"
    dependencies: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    status: TaskStatus = TaskStatus.PENDING
    owner: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    blocked_reason: str = ""
    linked_ticket_ids: list[str] = Field(default_factory=list)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


__all__ = [
    "AuditLogEntry",
    "DoorClassification",
    "GateResult",
    "HumanFeedbackEntry",
    "JsonObject",
    "KBPreflightSummary",
    "ModelDiversity",
    "SessionArtifacts",
    "SparseModel",
    "TaskExecutionRecord",
    "TaskStatus",
]
