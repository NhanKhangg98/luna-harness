"""Session state and pipeline lifecycle models."""

from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from luna.core.rework import HITLCheckpoint, ReworkRoundRecord
from luna.core.session_migrations import CURRENT_SCHEMA_VERSION
from luna.core.session_models import (
    AuditLogEntry,
    GateResult,
    HumanFeedbackEntry,
    JsonObject,
    SessionArtifacts,
    TaskExecutionRecord,
)

_ANY_ADAPTER: TypeAdapter[Any] = TypeAdapter(Any)


class PipelineStatus(str, Enum):
    INITIALIZED = "initialized"
    RUNNING = "running"
    HITL_PENDING = "hitl_pending"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


class SessionTrustLevel(str, Enum):
    """Distinguishes unverified AI self-evaluation from CLI-confirmed, signed human, or blind-reviewed gates (CR-002, N1)."""
    UNVERIFIED = "unverified"
    SELF_EVALUATED = "self_evaluated"
    CLI_APPROVED_UNVERIFIED = "cli_approved_unverified"
    HUMAN_VERIFIED = "human_verified"
    BLIND_REVIEWED = "blind_reviewed"


class PhaseName(str, Enum):
    INTAKE = "b0_intake"
    PLANNING = "b0_planning"
    DESIGN = "b3_design"
    BUILD = "b5_build"
    ADVERSARIAL_QA = "b5_breaker"
    VERIFY = "b6_verify"
    RELEASE = "b7_release"


class SessionState(BaseModel):
    """Tracks full execution state, artifacts, rework debate history, and HITL checkpoints."""

    model_config = ConfigDict(validate_assignment=True)

    session_id: str = Field(default_factory=lambda: f"luna-{uuid4().hex[:8]}")
    title: str
    status: PipelineStatus = PipelineStatus.INITIALIZED
    current_phase: PhaseName = PhaseName.INTAKE
    trust_level: SessionTrustLevel = SessionTrustLevel.UNVERIFIED
    ticket_id: str | None = None
    parent_session_id: str | None = None
    superseded_by: str | None = None
    supersede_reason: str = ""
    is_synthetic: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_phases: list[str] = Field(default_factory=list)
    artifacts: SessionArtifacts = Field(default_factory=SessionArtifacts)
    gate_results: dict[str, GateResult] = Field(default_factory=dict)
    rework_history: list[ReworkRoundRecord] = Field(default_factory=list)
    pending_checkpoint: HITLCheckpoint | None = None
    human_feedback_history: list[HumanFeedbackEntry] = Field(default_factory=list)
    spec_version: str = "1.0"
    task_executions: dict[str, TaskExecutionRecord] = Field(default_factory=dict)
    audit_log: list[AuditLogEntry] = Field(default_factory=list)
    # Optimistic concurrency (Requirement 6, D13). Files without the field read as 0.
    revision: int = 0
    # Schema version of the file (Requirement 21.2). `SessionStorage.get` migrates older files to the current
    # version before validation (luna/core/session_migrations.py); a file without the key is version 0.
    schema_version: int = Field(default=CURRENT_SCHEMA_VERSION, ge=0)

    def mark_phase_completed(self, phase: PhaseName | str) -> None:
        phase_val = phase.value if isinstance(phase, PhaseName) else str(phase)
        if phase_val not in self.completed_phases:
            self.completed_phases.append(phase_val)
        self.updated_at = datetime.now(UTC)

    def log_action(self, actor: str, action: str, details: dict[str, Any] | None = None) -> None:
        # `details` is whatever the caller has at hand (enums, paths, sets); store its JSON form.
        json_details: JsonObject = _ANY_ADAPTER.dump_python(details or {}, mode="json")
        self.audit_log.append(
            AuditLogEntry(
                timestamp=datetime.now(UTC).isoformat(),
                actor=actor,
                action=action,
                details=json_details,
            )
        )
        self.updated_at = datetime.now(UTC)
