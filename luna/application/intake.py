"""IntakeService: deterministic B0 Intake scoring of an extracted payload (`luna evaluate`, MCP `luna_evaluate_intake`).

Requirement 20.1. No model is called: the score comes from `IntakeAnalyzer.evaluate_verdict_sync`, so the
service runs offline (Owner decision for task 23.3, option A). A PASS stops at an unverified
`intake_self_evaluated` checkpoint; the session is labelled SELF_EVALUATED in both channels.

Stored text is Vietnamese for both channels, as in the core pipeline (Owner decision 1A, 2026-12-05);
the actor is the channel label (2A).

Addresses Pain Points: Q-05 (self-evaluation is labelled, never equal to a Blind Review), O-05.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from luna.application.sessions import find_session
from luna.core.events import BaseEvent
from luna.core.persistence import SessionStorage, create_session_event_bus
from luna.core.rework import HITLCheckpoint
from luna.core.security.dlp import ZeroTrustDLP, sanitize_data
from luna.core.session_models import GateResult
from luna.core.state import PhaseName, PipelineStatus, SessionState, SessionTrustLevel
from luna.core.tickets import TicketManager, TicketStorage
from luna.phases.b0_intake.analyzer import IntakeAnalyzer
from luna.phases.b0_intake.models import IntakeAnalysisResult

SELF_EVALUATED_CHECKPOINT_TITLE = "B0 Intake Self-Evaluated (Unverified) — Chờ Owner Xác Nhận"


def self_evaluated_checkpoint_description(session_id: str, score: float, threshold: float) -> str:
    return (
        f"Phiên '{session_id}' đạt {score:.2f}/{threshold:.2f} qua tự chấm điểm (`luna evaluate` hoặc MCP "
        "`luna_evaluate_intake`), chưa qua Blind Reviewer độc lập. Dừng tại HITL_PENDING — chỉ mở khóa Gate 2 "
        "sau khi Owner xác nhận (`luna approve`) hoặc chạy `luna run` qua Blind Reviewer."
    )


@dataclass(frozen=True)
class IntakeEvaluation:
    session: SessionState
    result: IntakeAnalysisResult
    saved_path: Path

    @property
    def verdict(self) -> str:
        return self.result.verdict.value


class IntakeService:
    """Scores an extracted 6-dimension payload, labels it SELF_EVALUATED and persists the session."""

    def __init__(
        self,
        *,
        session_storage: SessionStorage,
        ticket_storage: TicketStorage | None = None,
        dlp: ZeroTrustDLP | None = None,
        actor: str = "NativeScaffold",
    ) -> None:
        self.session_storage = session_storage
        self.ticket_storage = ticket_storage
        self.dlp = dlp or ZeroTrustDLP()
        self.actor = actor

    def evaluate(
        self,
        extracted: IntakeAnalysisResult,
        *,
        session_id: str | None = None,
        threshold: float = 3.5,
        ticket_id: str | None = None,
        supersede_session_id: str | None = None,
        supersede_reason: str = "",
        listeners: tuple[Callable[[BaseEvent], object], ...] = (),
    ) -> IntakeEvaluation:
        """`ticket_id` binds the session to a CR (session lineage); a refused binding raises ValueError.

        Every event, including the Readiness gate event, goes to the session Event_Log (Requirement 11).
        """
        session = SessionState(title=self.dlp.sanitize(extracted.topic).clean_text or "Untitled Intake")
        if session_id:
            session.session_id = session_id
        find_session(self.session_storage, session.session_id)  # validates the id before anything is written

        if ticket_id:
            self._bind_ticket(session, ticket_id, supersede_session_id, supersede_reason)

        # Deliberate overwrite of an existing session: carry its current revision, read after the
        # binding (which may itself save the session) (task 7.4).
        existing = self.session_storage.get(session.session_id)
        if existing is not None:
            session.revision = existing.revision

        event_bus = create_session_event_bus(self.session_storage, lambda: session.session_id)
        for listener in listeners:
            event_bus.subscribe(listener)
        result = IntakeAnalyzer(event_bus=event_bus, threshold=threshold).evaluate_verdict_sync(
            extracted, session_id=session.session_id
        )

        session.trust_level = SessionTrustLevel.SELF_EVALUATED
        session.artifacts.intake_analysis = sanitize_data(result.model_dump(mode="json"), self.dlp)  # 8.1: DLP before storing
        session.gate_results["Readiness_Gate_6Dim"] = GateResult(
            score=result.weighted_score,
            verdict=result.verdict.value,
            threshold=threshold,
            trust_level=SessionTrustLevel.SELF_EVALUATED.value,
            verified=False,
        )
        self._apply_outcome(session, result, threshold)
        session.log_action(
            self.actor,
            "B0_EVALUATED_DETERMINISTICALLY",
            {
                "verdict": result.verdict.value,
                "score": result.weighted_score,
                "trust_level": session.trust_level.value,
                "verified": False,
            },
        )
        saved_path = self.session_storage.save(session)
        return IntakeEvaluation(session=session, result=result, saved_path=saved_path)

    def _bind_ticket(
        self, session: SessionState, ticket_id: str, supersede_session_id: str | None, reason: str
    ) -> None:
        manager = TicketManager(storage=self.ticket_storage, session_storage=self.session_storage, dlp=self.dlp)
        bound = manager.bind_session(
            ticket_id, session.session_id, supersede_session_id=supersede_session_id, reason=reason, actor=self.actor
        )
        session.ticket_id = bound.ticket_id
        if supersede_session_id:
            session.parent_session_id = supersede_session_id.strip()

    @staticmethod
    def _apply_outcome(session: SessionState, result: IntakeAnalysisResult, threshold: float) -> None:
        """PASS stops at the unverified self-evaluated checkpoint; FAIL fails the session; WARN keeps running."""
        if result.verdict.value == "PASS":
            checkpoint = HITLCheckpoint(
                checkpoint_id=f"intake-self-eval-{session.session_id}",
                phase=PhaseName.INTAKE.value,
                gate_type="intake_self_evaluated",
                title=SELF_EVALUATED_CHECKPOINT_TITLE,
                description=self_evaluated_checkpoint_description(session.session_id, result.weighted_score, threshold),
            )
            session.status = PipelineStatus.HITL_PENDING
            session.pending_checkpoint = checkpoint
        elif result.verdict.value == "FAIL":
            session.status = PipelineStatus.FAILED
            session.pending_checkpoint = None
        else:
            session.status = PipelineStatus.RUNNING
            session.pending_checkpoint = None


__all__ = ["IntakeEvaluation", "IntakeService"]
