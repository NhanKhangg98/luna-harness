"""Session state and pipeline lifecycle models."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class PipelineStatus(str, Enum):
    INITIALIZED = "initialized"
    RUNNING = "running"
    HITL_PENDING = "hitl_pending"
    COMPLETED = "completed"
    FAILED = "failed"


class PhaseName(str, Enum):
    INTAKE = "b0_intake"
    PLANNING = "b0_planning"
    DESIGN = "b3_design"
    BUILD = "b5_build"
    ADVERSARIAL_QA = "b5_breaker"
    VERIFY = "b6_verify"
    RELEASE = "b7_release"


class SessionState(BaseModel):
    """Tracks full execution state, artifacts, and audit history of a task."""
    session_id: str = Field(default_factory=lambda: f"luna-{uuid4().hex[:8]}")
    title: str
    status: PipelineStatus = PipelineStatus.INITIALIZED
    current_phase: PhaseName = PhaseName.INTAKE
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    artifacts: Dict[str, Any] = Field(default_factory=dict)
    gate_results: Dict[str, Any] = Field(default_factory=dict)
    audit_log: List[Dict[str, Any]] = Field(default_factory=list)

    def log_action(self, actor: str, action: str, details: Optional[Dict[str, Any]] = None) -> None:
        self.audit_log.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "actor": actor,
            "action": action,
            "details": details or {},
        })
        self.updated_at = datetime.now(timezone.utc)
