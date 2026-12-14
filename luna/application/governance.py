"""GovernanceService: ticket, task and approval operations, implemented once (Requirement 20.1, D26).

Luna_CLI and Luna_MCP_Server call these methods; they only parse their own input format and render
the result. The domain state machines stay in `luna.core` (`TicketManager`, `TaskTracker`); this
service adds what both adapters used to repeat: enum parsing, "not found" handling, and the actor
recorded for the channel.

Session checkpoint approval (`resolve_session_checkpoint`) moved here from
`DeliveryManager.resolve_hitl` with its behaviour unchanged: the Approval_Guard decides a Type-1
approval before anything on the session changes (Requirement 1.4), a denial changes nothing but the
audit trail (3.6). `DeliveryManager.resolve_hitl` now delegates to it and only adds the resume.

Addresses Pain Points: A-01 (no approval path around the guard), O-05 (one behaviour per channel).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar, NoReturn

from luna.application.parsing import parse_enum, parse_optional_enum
from luna.core.errors import (
    HumanApprovalRequiredError,
    InvalidInputError,
    LinkedSessionNotFoundError,
    NotFoundError,
)
from luna.core.events import UNKNOWN_ACTOR, BaseEvent, EventBus, EventType, HITLResolvedEvent
from luna.core.persistence import SessionStorage
from luna.core.ports.approver import ApprovalCredential, credential_ref
from luna.core.rework import HITLAction, HITLCheckpoint
from luna.core.security.approval_audit import (
    VERIFIED_CHANNELS,
    ApprovalAuditRecord,
    CredentialSource,
    EntryPoint,
    build_audit_record,
    write_session_audit,
)
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import session_approval_request
from luna.core.security.content_hash import is_type1_session_checkpoint
from luna.core.security.dlp import ZeroTrustDLP
from luna.core.session_models import HumanFeedbackEntry
from luna.core.state import PhaseName, PipelineStatus, SessionState, SessionTrustLevel
from luna.core.tasks import TaskExecutionRecord, TaskStatus, TaskTracker
from luna.core.tickets import (
    BugSeverity,
    BugStatus,
    BugTicket,
    ChangeRequest,
    CRStatus,
    DoorType,
    TicketManager,
    TicketStorage,
    TicketType,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResolvedCheckpoint:
    """A resolved session checkpoint and the action that resolved it."""

    session: SessionState
    action: HITLAction

    @property
    def resumable(self) -> bool:
        """Approve / feedback / edit put the session back to RUNNING; reject cancels it."""
        return self.action != HITLAction.REJECT


@dataclass(frozen=True)
class TaskListing:
    summary: dict[str, Any]
    tasks: list[TaskExecutionRecord]


class GovernanceService:
    """Ticket (CR, Bug), PlanTask and session-approval operations shared by Luna_CLI and Luna_MCP_Server."""

    # Every ticket action the service offers; tests/test_application_governance_service.py checks that
    # each one has a service-level test (Requirement 23.2, task 28.2).
    TICKET_ACTIONS: ClassVar[tuple[tuple[str, str], ...]] = (
        ("cr", "create"),
        ("cr", "assess"),
        ("cr", "approve"),
        ("cr", "reject"),
        ("cr", "apply"),
        ("cr", "list"),
        ("cr", "show"),
        ("bug", "create"),
        ("bug", "triage"),
        ("bug", "start"),
        ("bug", "verify"),
        ("bug", "close"),
        ("bug", "list"),
        ("bug", "show"),
    )
    TASK_ACTIONS: ClassVar[tuple[str, ...]] = ("init", "add", "list", "start", "done", "block")

    def __init__(
        self,
        *,
        session_storage: SessionStorage | None = None,
        ticket_storage: TicketStorage | None = None,
        approval_guard: ApprovalGuard | None = None,
        event_bus: EventBus | None = None,
        dlp: ZeroTrustDLP | None = None,
        actor: str | None = None,
    ) -> None:
        """`actor` is the name recorded for this channel (MCP: "MCPAdapter"); `None` keeps each core default."""
        self.event_bus = event_bus or EventBus()
        self.dlp = dlp or ZeroTrustDLP()
        # Without a guard every Type-1 approval is denied (fail-closed).
        self.approval_guard = approval_guard
        self.actor = actor
        self.ticket_manager = TicketManager(
            storage=ticket_storage,
            event_bus=self.event_bus,
            session_storage=session_storage,
            dlp=self.dlp,
            approval_guard=approval_guard,
        )
        self.task_tracker = TaskTracker(session_storage=session_storage, event_bus=self.event_bus, dlp=self.dlp)

    @property
    def session_storage(self) -> SessionStorage:
        return self.task_tracker.session_storage

    @property
    def ticket_storage(self) -> TicketStorage:
        return self.ticket_manager.storage

    def _actor(self, override: str | None) -> dict[str, str]:
        actor = override if override is not None else self.actor
        return {"actor": actor} if actor is not None else {}

    # ------------------------------------------------------------------ Change Requests
    def create_cr(
        self,
        title: str,
        description: str,
        *,
        session_id: str | None = None,
        door_type: DoorType | str = DoorType.TYPE_1,
        affected_task_ids: list[str] | None = None,
        actor: str | None = None,
        entry_point: EntryPoint = "cli",
    ) -> ChangeRequest:
        """A CR is created Type-1; Type-2 is refused here (it needs a signature, given later at `assess`)."""
        return self.ticket_manager.create_cr(
            title=title,
            description=description,
            session_id=session_id,
            door_type=parse_enum(DoorType, door_type, "door_type"),
            affected_task_ids=affected_task_ids,
            entry_point=entry_point,
            **self._actor(actor),
        )

    def assess_cr(
        self,
        ticket_id: str,
        impact_summary: str,
        *,
        door_type: DoorType | str | None = None,
        affected_task_ids: list[str] | None = None,
        actor: str | None = None,
        claimed_name: str = "",
        credential: ApprovalCredential | None = None,
        entry_point: EntryPoint = "cli",
        claimed_signoff: str = "",
        credential_source: CredentialSource = "signed_key",
        approver_unavailable: bool = False,
        now: datetime | None = None,
    ) -> ChangeRequest:
        """`door_type=None` (or blank) keeps the CR's current door type. Lowering a Type-1 CR to Type-2 needs the
        approver's credential (1B) and is refused for a CR linked to a Type-1 session (1D)."""
        return self.ticket_manager.assess_cr(
            ticket_id,
            impact_summary=impact_summary,
            door_type=parse_optional_enum(DoorType, door_type, "door_type"),
            affected_task_ids=affected_task_ids,
            claimed_name=claimed_name,
            credential=credential,
            entry_point=entry_point,
            claimed_signoff=claimed_signoff,
            credential_source=credential_source,
            approver_unavailable=approver_unavailable,
            now=now,
            **self._actor(actor),
        )

    def check_door_floor(self, ticket_id: str) -> None:
        """Raises when the CR is linked to a Type-1 session and so cannot be lowered to Type-2 (1D)."""
        self.ticket_manager.check_door_floor(ticket_id)

    def approve_cr(
        self,
        ticket_id: str,
        reason: str,
        *,
        credential: ApprovalCredential | None = None,
        entry_point: EntryPoint = "cli",
        claimed_name: str = "",
        claimed_signoff: str = "",
        credential_source: CredentialSource = "signed_key",
        approver_unavailable: bool = False,
        now: datetime | None = None,
    ) -> ChangeRequest:
        """A Type-1 CR goes through the Approval_Guard inside `TicketManager.approve_cr` (Requirement 1)."""
        return self.ticket_manager.approve_cr(
            ticket_id,
            reason=reason,
            credential=credential,
            entry_point=entry_point,
            claimed_name=claimed_name,
            claimed_signoff=claimed_signoff,
            credential_source=credential_source,
            approver_unavailable=approver_unavailable,
            now=now,
        )

    def reject_cr(
        self,
        ticket_id: str,
        reason: str,
        *,
        entry_point: EntryPoint = "cli",
        claimed_name: str = "",
        now: datetime | None = None,
    ) -> ChangeRequest:
        return self.ticket_manager.reject_cr(
            ticket_id, reason=reason, entry_point=entry_point, claimed_name=claimed_name, now=now
        )

    def apply_cr(self, ticket_id: str, *, spec_version: str | None = None, actor: str | None = None) -> ChangeRequest:
        return self.ticket_manager.apply_cr(ticket_id, spec_version=spec_version, **self._actor(actor))

    def list_crs(
        self, *, session_id: str | None = None, status: CRStatus | str | None = None
    ) -> list[ChangeRequest]:
        wanted = parse_optional_enum(CRStatus, status, "status")
        tickets = self.ticket_storage.list_tickets(
            ticket_type=TicketType.CR, session_id=session_id, status=wanted.value if wanted else None
        )
        return [t for t in tickets if isinstance(t, ChangeRequest)]  # the type filter already holds; narrows the type

    def show_cr(self, ticket_id: str) -> ChangeRequest:
        cr = self.ticket_storage.get_cr(ticket_id)
        if cr is None:
            raise NotFoundError(f"Change Request '{ticket_id}' not found.", details={"ticket_id": ticket_id})
        return cr

    # ------------------------------------------------------------------ Bug tickets
    def create_bug(
        self,
        title: str,
        description: str,
        *,
        severity: BugSeverity | str | None = None,
        session_id: str | None = None,
        repro_steps: str = "",
        actor: str | None = None,
    ) -> BugTicket:
        """`severity=None` (or blank) is MEDIUM, the default of both adapters."""
        return self.ticket_manager.create_bug(
            title=title,
            description=description,
            severity=parse_optional_enum(BugSeverity, severity, "severity") or BugSeverity.MEDIUM,
            session_id=session_id,
            repro_steps=repro_steps,
            **self._actor(actor),
        )

    def triage_bug(
        self,
        ticket_id: str,
        *,
        severity: BugSeverity | str | None = None,
        root_cause: str = "",
        actor: str | None = None,
    ) -> BugTicket:
        return self.ticket_manager.triage_bug(
            ticket_id,
            severity=parse_optional_enum(BugSeverity, severity, "severity"),
            root_cause=root_cause,
            **self._actor(actor),
        )

    def start_bug(self, ticket_id: str, *, actor: str | None = None) -> BugTicket:
        return self.ticket_manager.start_bug(ticket_id, **self._actor(actor))

    def verify_bug(self, ticket_id: str, evidence: str, *, resolution: str = "", actor: str | None = None) -> BugTicket:
        return self.ticket_manager.verify_bug(ticket_id, evidence=evidence, resolution=resolution, **self._actor(actor))

    def close_bug(self, ticket_id: str, *, actor: str | None = None) -> BugTicket:
        return self.ticket_manager.close_bug(ticket_id, **self._actor(actor))

    def list_bugs(
        self,
        *,
        session_id: str | None = None,
        status: BugStatus | str | None = None,
        severity: BugSeverity | str | None = None,
    ) -> list[BugTicket]:
        wanted = parse_optional_enum(BugStatus, status, "status")
        tickets = self.ticket_storage.list_tickets(
            ticket_type=TicketType.BUG,
            session_id=session_id,
            status=wanted.value if wanted else None,
            severity=parse_optional_enum(BugSeverity, severity, "severity"),
        )
        return [t for t in tickets if isinstance(t, BugTicket)]  # the type filter already holds; narrows the type

    def show_bug(self, ticket_id: str) -> BugTicket:
        bug = self.ticket_storage.get_bug(ticket_id)
        if bug is None:
            raise NotFoundError(f"Bug Ticket '{ticket_id}' not found.", details={"ticket_id": ticket_id})
        return bug

    # ------------------------------------------------------------------ PlanTask tracker
    def init_tasks(self, session_id: str, *, overwrite: bool = False, actor: str | None = None) -> list[TaskExecutionRecord]:
        return self.task_tracker.init_from_plan(session_id, overwrite=overwrite, **self._actor(actor))

    def add_task(
        self,
        session_id: str,
        *,
        task_id: str,
        title: str,
        layer: str = "core",
        dependencies: list[str] | None = None,
        acceptance_criteria: list[str] | None = None,
        actor: str | None = None,
    ) -> TaskExecutionRecord:
        return self.task_tracker.add_task(
            session_id,
            task_id=task_id,
            title=title,
            layer=layer,
            dependencies=dependencies,
            acceptance_criteria=acceptance_criteria,
            **self._actor(actor),
        )

    def list_tasks(self, session_id: str, *, status: TaskStatus | str | None = None) -> TaskListing:
        wanted = parse_optional_enum(TaskStatus, status, "status")
        return TaskListing(
            summary=self.task_tracker.summary(session_id),
            tasks=self.task_tracker.list_tasks(session_id, status=wanted),
        )

    def start_task(self, session_id: str, task_id: str, *, owner: str = "", actor: str | None = None) -> TaskExecutionRecord:
        return self.task_tracker.start_task(session_id, task_id, owner=owner, **self._actor(actor))

    def complete_task(self, session_id: str, task_id: str, *, evidence: str, actor: str | None = None) -> TaskExecutionRecord:
        return self.task_tracker.complete_task(session_id, task_id, evidence=evidence, **self._actor(actor))

    def block_task(
        self,
        session_id: str,
        task_id: str,
        *,
        reason: str,
        ticket_id: str | None = None,
        actor: str | None = None,
    ) -> TaskExecutionRecord:
        return self.task_tracker.block_task(session_id, task_id, reason=reason, ticket_id=ticket_id, **self._actor(actor))

    # ------------------------------------------------------------------ Session checkpoints (HITL)
    async def resolve_session_checkpoint(
        self,
        session_id: str,
        action: HITLAction | str,
        reason: str = "",
        feedback: str = "",
        *,
        credential: ApprovalCredential | None = None,
        entry_point: EntryPoint = "cli",
        claimed_name: str = "",
        claimed_signoff: str = "",
        credential_source: CredentialSource = "signed_key",
        approver_unavailable: bool = False,
        now: datetime | None = None,
    ) -> ResolvedCheckpoint:
        """Resolves a pending HITL checkpoint with one of the four standard actions. Does not resume.

        Approving a Type-1 checkpoint (D3) calls the Approval_Guard before any change. A denial
        keeps HITL_PENDING, records a `denied` entry in `audit_log`, emits APPROVAL_DENIED and
        raises HumanApprovalRequiredError. `claimed_name` is self-declared and only audited.
        """
        session, checkpoint_data = self._load_pending_session(session_id)
        resolved_action = action if isinstance(action, HITLAction) else HITLAction(str(action).lower())
        checkpoint = HITLCheckpoint.model_validate(checkpoint_data)
        clean_reason = self.dlp.sanitize(reason).clean_text if reason else ""

        # The guard decides here, before anything on the session changes (Requirement 1.4).
        record = await self._decision_record(
            session,
            checkpoint,
            checkpoint_data,
            resolved_action,
            clean_reason,
            session_id=session_id,
            credential=credential,
            entry_point=entry_point,
            claimed_name=claimed_name,
            claimed_signoff=claimed_signoff,
            credential_source=credential_source,
            approver_unavailable=approver_unavailable,
            now=now,
        )

        decided_by = record.identity if record is not None else UNKNOWN_ACTOR
        checkpoint.pending = False
        checkpoint.resolved_action = resolved_action
        checkpoint.resolved_by = decided_by
        checkpoint.resolved_reason = clean_reason
        checkpoint.human_feedback = self.dlp.sanitize(feedback).clean_text if feedback else ""
        checkpoint.resolved_at = datetime.now(UTC).isoformat()

        self._record_resolution(
            session,
            checkpoint,
            checkpoint_data,
            resolved_action,
            record,
            decided_by=decided_by,
            clean_reason=clean_reason,
            claimed_name=claimed_name,
            entry_point=entry_point,
        )

        if resolved_action == HITLAction.REJECT:
            session.status = PipelineStatus.CANCELLED
            session.pending_checkpoint = checkpoint
            self.session_storage.save(session)
        elif resolved_action == HITLAction.APPROVE:
            rev_before = session.revision
            try:
                self._apply_approval(session, checkpoint, record)
            except Exception:
                # Only release the consumed nonce if the session file write itself did not commit.
                if (
                    session.revision == rev_before
                    and record is not None
                    and record.channel in VERIFIED_CHANNELS
                ):
                    self._safe_release_nonce(credential)
                raise
        else:  # FEEDBACK, EDIT
            self._apply_feedback(session, checkpoint, claimed_name)

        await self.event_bus.publish(
            HITLResolvedEvent(
                session_id=session_id,
                checkpoint_id=checkpoint.checkpoint_id,
                action=resolved_action.value,
                actor=decided_by,
                reason=clean_reason,
                feedback_text=checkpoint.human_feedback,
            )
        )
        return ResolvedCheckpoint(session=session, action=resolved_action)

    def _safe_release_nonce(self, credential: ApprovalCredential | None) -> None:
        if credential is None or self.approval_guard is None:
            return
        try:
            self.approval_guard.nonce_store.release(credential.payload.nonce)
        except Exception as release_err:  # noqa: BLE001 — rollback must never mask the primary save error
            logger.warning(
                "Could not release consumed approval nonce after failed session save (%s).",
                type(release_err).__name__,
            )

    def _load_pending_session(self, session_id: str) -> tuple[SessionState, dict[str, Any]]:
        """The session and a copy of its pending checkpoint; refuses a session that is not HITL_PENDING."""
        session = self.session_storage.get(session_id)
        if not session:
            raise LinkedSessionNotFoundError(
                f"Session '{session_id}' was not found.", details={"session_id": session_id, "kind": "session"}
            )
        if session.status != PipelineStatus.HITL_PENDING or not session.pending_checkpoint:
            raise InvalidInputError(
                f"Session '{session_id}' is not in HITL_PENDING (current: {session.status.value})."
            )
        return session, session.pending_checkpoint.model_dump(mode="json")

    async def _decision_record(
        self,
        session: SessionState,
        checkpoint: HITLCheckpoint,
        checkpoint_data: dict[str, Any],
        resolved_action: HITLAction,
        clean_reason: str,
        *,
        session_id: str,
        credential: ApprovalCredential | None,
        entry_point: EntryPoint,
        claimed_name: str,
        claimed_signoff: str,
        credential_source: CredentialSource,
        approver_unavailable: bool,
        now: datetime | None,
    ) -> ApprovalAuditRecord | None:
        """Audit record of the decision. Any MCP or non-CLI entry point is refused fail-closed before
        any checkpoint mutation (BL-26 M1). A Type-1 approval goes through Approval_Guard and a denial
        is recorded, then raised. CLI FEEDBACK and EDIT decide nothing, so they return None."""
        if entry_point == "mcp":
            cred_ref = credential_ref(credential.signature) if credential is not None else ""
            denied = build_audit_record(
                outcome="denied",
                entry_point="mcp",
                credential_ref=cred_ref,
                claimed_name=claimed_name,
                claimed_signoff=claimed_signoff,
                reason=clean_reason,
                denial_reason="ENTRY_POINT_FORBIDDEN",
                now=now,
            )
            await self._deny_session_approval(
                session,
                checkpoint,
                checkpoint_data,
                denied,
                "ENTRY_POINT_FORBIDDEN",
                message=(
                    f"Session checkpoint '{checkpoint.checkpoint_id}' action '{resolved_action.value}' "
                    "denied: ENTRY_POINT_FORBIDDEN."
                ),
            )
        if entry_point != "cli":
            raise InvalidInputError(
                f"Unsupported entry_point '{entry_point}' for session checkpoint resolution.",
                details={"entry_point": str(entry_point), "checkpoint_id": checkpoint.checkpoint_id},
            )
        if resolved_action == HITLAction.REJECT:
            return build_audit_record(
                outcome="rejected", entry_point=entry_point, claimed_name=claimed_name, reason=clean_reason, now=now
            )
        if resolved_action != HITLAction.APPROVE:
            return None
        if not is_type1_session_checkpoint(session, checkpoint_data):
            return build_audit_record(
                outcome="approved",
                entry_point=entry_point,
                claimed_name=claimed_name,
                claimed_signoff=claimed_signoff,
                reason=clean_reason,
                now=now,
            )
        guard = self.approval_guard or ApprovalGuard(None)
        decision = guard.authorize(
            session_approval_request(session, checkpoint_data),
            credential,
            entry_point=entry_point,
            claimed_name=claimed_name,
            claimed_signoff=claimed_signoff,
            reason=clean_reason,
            now=now,
            credential_source=credential_source,
            approver_unavailable=approver_unavailable,
        )
        if not decision.accepted:
            denial_code = decision.denial_reason or ""
            await self._deny_session_approval(
                session,
                checkpoint,
                checkpoint_data,
                decision.audit,
                denial_code,
                message=(
                    f"Type-1 checkpoint '{checkpoint.checkpoint_id}' approval denied by Approval_Guard: "
                    f"{decision.denial_reason}."
                ),
            )
        return decision.audit

    async def _deny_session_approval(
        self,
        session: SessionState,
        checkpoint: HITLCheckpoint,
        checkpoint_data: dict[str, Any],
        audit: ApprovalAuditRecord,
        denial_reason: str,
        *,
        message: str,
    ) -> NoReturn:
        await self._record_denied_session_approval(session, checkpoint_data, audit, denial_reason)
        raise HumanApprovalRequiredError(
            message,
            details={
                "session_id": session.session_id,
                "checkpoint_id": checkpoint.checkpoint_id,
                "denial_reason": denial_reason,
                "status": PipelineStatus.HITL_PENDING.value,
            },
        )

    async def _record_denied_session_approval(
        self,
        session: SessionState,
        checkpoint: dict[str, Any],
        audit: ApprovalAuditRecord,
        denial_reason: str,
    ) -> None:
        """A denied Type-1 approval changes nothing but the audit trail (3.6)."""
        write_session_audit(
            session,
            audit,
            action="HITL_APPROVAL_DENIED",
            checkpoint=checkpoint,
            include_feedback_history=False,
        )
        self.session_storage.save(session)
        await self.event_bus.publish(
            BaseEvent(
                session_id=session.session_id,
                event_type=EventType.APPROVAL_DENIED,
                payload={
                    "checkpoint_id": checkpoint.get("checkpoint_id", ""),
                    "gate_type": checkpoint.get("gate_type", ""),
                    "entry_point": audit.entry_point,
                    "denial_reason": denial_reason,
                    "status": PipelineStatus.HITL_PENDING.value,
                },
            )
        )

    def _record_resolution(
        self,
        session: SessionState,
        checkpoint: HITLCheckpoint,
        checkpoint_data: dict[str, Any],
        resolved_action: HITLAction,
        record: ApprovalAuditRecord | None,
        *,
        decided_by: str,
        clean_reason: str,
        claimed_name: str,
        entry_point: EntryPoint,
    ) -> None:
        """Writes the resolution: the shared audit entry for a decision, the feedback history otherwise."""
        if record is not None:
            write_session_audit(
                session,
                record,
                action=f"HITL_{resolved_action.value.upper()}",
                checkpoint=checkpoint_data,
                feedback=checkpoint.human_feedback,
            )
            return
        clean_claimed = self.dlp.sanitize(claimed_name).clean_text.strip() if claimed_name else ""
        session.human_feedback_history.append(
            HumanFeedbackEntry(
                checkpoint_id=checkpoint.checkpoint_id,
                phase=checkpoint.phase,
                action=resolved_action.value,
                actor=decided_by,
                entry_point=entry_point,
                claimed_name=clean_claimed,
                reason=clean_reason,
                feedback=checkpoint.human_feedback,
                timestamp=checkpoint.resolved_at,
            )
        )
        session.log_action(
            decided_by,
            f"HITL_{resolved_action.value.upper()}",
            {
                "checkpoint_id": checkpoint.checkpoint_id,
                "gate_type": checkpoint.gate_type,
                "entry_point": entry_point,
                "reason": clean_reason,
                "claimed_name": clean_claimed,
            },
        )

    def _apply_approval(
        self, session: SessionState, checkpoint: HITLCheckpoint, record: ApprovalAuditRecord | None = None
    ) -> None:
        """An approved checkpoint closes its phase and the session runs again.

        N1 (Owner 3A): only a signature-verified approval (`VERIFIED_CHANNELS` + verified outcome)
        elevates a session to `HUMAN_VERIFIED`; intake checkpoints are non-Type-1 CLI confirmations
        so they record `CLI_APPROVED_UNVERIFIED` and never flip `Readiness_Gate_6Dim.verified` to True.
        """
        approver_verified = (
            record is not None
            and record.outcome == "approved"
            and record.identity_verification == "verified"
            and record.channel in VERIFIED_CHANNELS
        )
        already_verified = session.trust_level in (
            SessionTrustLevel.BLIND_REVIEWED,
            SessionTrustLevel.HUMAN_VERIFIED,
        )
        if checkpoint.gate_type in ("intake_gate", "intake_self_evaluated"):
            if not already_verified:
                session.trust_level = SessionTrustLevel.CLI_APPROVED_UNVERIFIED
            readiness = session.gate_results.get("Readiness_Gate_6Dim")
            if readiness is not None and not readiness.verified:
                readiness.trust_level = SessionTrustLevel.CLI_APPROVED_UNVERIFIED.value
                readiness.verified = False
            session.mark_phase_completed(PhaseName.INTAKE)
        elif checkpoint.gate_type in ("type1_door", "dependency_audit", "planning_gate"):
            session.artifacts.type1_door_approved = True
            if approver_verified and not already_verified:
                session.trust_level = SessionTrustLevel.HUMAN_VERIFIED
            session.mark_phase_completed(PhaseName.PLANNING)
        session.pending_checkpoint = None
        session.status = PipelineStatus.RUNNING
        self.session_storage.save(session)

    def _apply_feedback(self, session: SessionState, checkpoint: HITLCheckpoint, claimed_name: str) -> None:
        """FEEDBACK / EDIT appends the human text to the requirement and the session runs again."""
        clean_label = self.dlp.sanitize(claimed_name).clean_text.strip() if claimed_name else ""
        feedback_label = clean_label.upper() if clean_label else "NGƯỜI DÙNG"
        if checkpoint.human_feedback:
            prev_req = session.artifacts.requirement or ""
            session.artifacts.requirement = (
                f"{prev_req}\n\n[BỔ SUNG TỪ {feedback_label}]: {checkpoint.human_feedback}"
                if prev_req
                else checkpoint.human_feedback
            )
        session.pending_checkpoint = None
        session.status = PipelineStatus.RUNNING
        self.session_storage.save(session)


__all__ = ["GovernanceService", "ResolvedCheckpoint", "TaskListing"]
