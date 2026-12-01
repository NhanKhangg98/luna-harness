"""Deterministic Change Request (CR) and Bug Ticket Lifecycle for Luna Harness.

Addresses Pain Points:
- R-03: Scope creep / doing unapproved work outside the signed-off spec.
- R-05: Goal drift across long sessions.
- L-04: Corrective actions closed without verification evidence.
- M-03: Concurrent multi-agent write collisions on shared state files.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from filelock import FileLock
from pydantic import BaseModel, Field, ValidationError

from luna.core.events import BaseEvent, EventBus, EventType, HITLRequestedEvent
from luna.core.persistence import SessionStorage, atomic_write_text, validate_session_id
from luna.core.security.dlp import ZeroTrustDLP

CR_ID_PATTERN = re.compile(r"^CR-\d{3,6}$")
BUG_ID_PATTERN = re.compile(r"^BUG-\d{3,6}$")
TICKET_ID_PATTERN = re.compile(r"^(?:CR|BUG)-\d{3,6}$")


def validate_ticket_id(ticket_id: str) -> str:
    """Strictly validates CR-xxx / BUG-xxx identifiers to block path traversal."""
    if not ticket_id or not TICKET_ID_PATTERN.match(ticket_id):
        raise ValueError(
            f"Invalid ticket_id '{ticket_id}'. Expected format CR-001 or BUG-001."
        )
    return ticket_id


class TicketType(str, Enum):
    CR = "cr"
    BUG = "bug"


class DoorType(str, Enum):
    TYPE_1 = "type_1"
    TYPE_2 = "type_2"


class CRStatus(str, Enum):
    OPEN = "OPEN"
    IMPACT_ASSESSED = "IMPACT_ASSESSED"
    HITL_PENDING = "HITL_PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    APPLIED = "APPLIED"


class BugStatus(str, Enum):
    OPEN = "OPEN"
    TRIAGED = "TRIAGED"
    IN_PROGRESS = "IN_PROGRESS"
    VERIFIED = "VERIFIED"
    CLOSED = "CLOSED"


class BugSeverity(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


CR_ALLOWED_TRANSITIONS: dict[CRStatus, set[CRStatus]] = {
    CRStatus.OPEN: {CRStatus.IMPACT_ASSESSED, CRStatus.REJECTED},
    CRStatus.IMPACT_ASSESSED: {CRStatus.HITL_PENDING, CRStatus.APPROVED, CRStatus.REJECTED},
    CRStatus.HITL_PENDING: {CRStatus.APPROVED, CRStatus.REJECTED},
    CRStatus.APPROVED: {CRStatus.APPLIED},
    CRStatus.REJECTED: set(),
    CRStatus.APPLIED: set(),
}

BUG_ALLOWED_TRANSITIONS: dict[BugStatus, set[BugStatus]] = {
    BugStatus.OPEN: {BugStatus.TRIAGED},
    BugStatus.TRIAGED: {BugStatus.IN_PROGRESS},
    BugStatus.IN_PROGRESS: {BugStatus.VERIFIED},
    BugStatus.VERIFIED: {BugStatus.CLOSED},
    BugStatus.CLOSED: set(),
}

CR_OPEN_STATUSES: set[CRStatus] = {
    CRStatus.OPEN,
    CRStatus.IMPACT_ASSESSED,
    CRStatus.HITL_PENDING,
    CRStatus.APPROVED,
}

BUG_OPEN_STATUSES: set[BugStatus] = {
    BugStatus.OPEN,
    BugStatus.TRIAGED,
    BugStatus.IN_PROGRESS,
    BugStatus.VERIFIED,
}


class ChangeRequest(BaseModel):
    """Structured Change Request (CR-xxx) for mid-flight scope or architecture changes."""

    ticket_id: str
    ticket_type: TicketType = TicketType.CR
    title: str
    description: str
    status: CRStatus = CRStatus.OPEN
    door_type: DoorType = DoorType.TYPE_1
    session_id: str | None = None
    affected_task_ids: list[str] = Field(default_factory=list)
    impact_summary: str = ""
    spec_version: str | None = None
    decision_actor: str = ""
    decision_reason: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    history: list[dict[str, Any]] = Field(default_factory=list)

    def record_history(self, actor: str, action: str, details: dict[str, Any] | None = None) -> None:
        self.history.append({
            "timestamp": datetime.now(UTC).isoformat(),
            "actor": actor,
            "action": action,
            "details": details or {},
        })
        self.updated_at = datetime.now(UTC)


class BugTicket(BaseModel):
    """Structured Bug Ticket (BUG-xxx) for post-merge or out-of-scope defects."""

    ticket_id: str
    ticket_type: TicketType = TicketType.BUG
    title: str
    description: str
    severity: BugSeverity = BugSeverity.MEDIUM
    status: BugStatus = BugStatus.OPEN
    session_id: str | None = None
    repro_steps: str = ""
    root_cause: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    resolution: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    history: list[dict[str, Any]] = Field(default_factory=list)

    def record_history(self, actor: str, action: str, details: dict[str, Any] | None = None) -> None:
        self.history.append({
            "timestamp": datetime.now(UTC).isoformat(),
            "actor": actor,
            "action": action,
            "details": details or {},
        })
        self.updated_at = datetime.now(UTC)


def _bump_minor_version(version: str) -> str:
    """Increments minor component of a semantic-like version string (e.g. 1.0 -> 1.1)."""
    parts = (version or "1.0").strip().split(".")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return f"{parts[0]}.{int(parts[1]) + 1}"
    return "1.1"


class TicketStorage:
    """Persists CR-xxx and BUG-xxx tickets atomically under .luna/tickets/."""

    def __init__(self, tickets_dir: Path | None = None) -> None:
        if tickets_dir is not None:
            self.tickets_dir = Path(tickets_dir)
        else:
            env_dir = os.getenv("LUNA_TICKETS_DIR", ".luna/tickets")
            self.tickets_dir = Path(env_dir)

        self.tickets_dir.mkdir(parents=True, exist_ok=True)
        self._resolved_root = self.tickets_dir.resolve()

    def _safe_path(self, ticket_id: str) -> Path:
        clean_id = validate_ticket_id(ticket_id)
        target = (self.tickets_dir / f"{clean_id}.json").resolve()
        if not target.is_relative_to(self._resolved_root):
            raise ValueError(f"Path traversal detected for ticket_id '{ticket_id}'.")
        return target

    def allocate_and_save(
        self,
        prefix: Literal["CR", "BUG"],
        builder: Any,
    ) -> ChangeRequest | BugTicket:
        """Atomically allocates the next sequential ticket ID and persists the new ticket."""
        lock_path = self.tickets_dir / ".counter.lock"
        with FileLock(str(lock_path), timeout=10.0):
            max_num = 0
            pattern = re.compile(rf"^{prefix}-(\d{{3,6}})$")
            for file in self.tickets_dir.glob(f"{prefix}-*.json"):
                match = pattern.match(file.stem)
                if match:
                    max_num = max(max_num, int(match.group(1)))
            next_id = f"{prefix}-{max_num + 1:03d}"
            ticket = builder(next_id)
            self.save(ticket)
            return ticket

    def save(self, ticket: ChangeRequest | BugTicket) -> Path:
        target = self._safe_path(ticket.ticket_id)
        atomic_write_text(target, ticket.model_dump_json(indent=2))
        return target

    def get(self, ticket_id: str) -> ChangeRequest | BugTicket | None:
        target = self._safe_path(ticket_id)
        if not target.is_file():
            return None
        try:
            raw = target.read_text(encoding="utf-8")
            data = json.loads(raw)
            ttype = data.get("ticket_type")
            if ttype == TicketType.CR.value or ticket_id.startswith("CR-"):
                return ChangeRequest.model_validate(data)
            return BugTicket.model_validate(data)
        except (ValidationError, json.JSONDecodeError, OSError):
            return None

    def get_cr(self, ticket_id: str) -> ChangeRequest | None:
        if not CR_ID_PATTERN.match(ticket_id):
            raise ValueError(f"Invalid CR ticket_id '{ticket_id}'. Expected format CR-001.")
        ticket = self.get(ticket_id)
        return ticket if isinstance(ticket, ChangeRequest) else None

    def get_bug(self, ticket_id: str) -> BugTicket | None:
        if not BUG_ID_PATTERN.match(ticket_id):
            raise ValueError(f"Invalid Bug ticket_id '{ticket_id}'. Expected format BUG-001.")
        ticket = self.get(ticket_id)
        return ticket if isinstance(ticket, BugTicket) else None

    def list_tickets(
        self,
        *,
        ticket_type: TicketType | None = None,
        session_id: str | None = None,
        status: str | None = None,
        severity: BugSeverity | None = None,
    ) -> list[ChangeRequest | BugTicket]:
        if session_id:
            validate_session_id(session_id)

        results: list[ChangeRequest | BugTicket] = []
        for file in sorted(self.tickets_dir.glob("*.json")):
            if not TICKET_ID_PATTERN.match(file.stem):
                continue
            ticket = self.get(file.stem)
            if ticket is None:
                continue
            if ticket_type is not None and ticket.ticket_type != ticket_type:
                continue
            if session_id is not None and ticket.session_id != session_id:
                continue
            if status is not None and ticket.status.value.upper() != status.strip().upper():
                continue
            if severity is not None and (not isinstance(ticket, BugTicket) or ticket.severity != severity):
                continue
            results.append(ticket)

        results.sort(key=lambda t: t.updated_at, reverse=True)
        return results

    def list_open_for_session(self, session_id: str) -> list[ChangeRequest | BugTicket]:
        """Returns all non-terminal CR and BUG tickets linked to a session."""
        all_for_session = self.list_tickets(session_id=session_id)
        open_items: list[ChangeRequest | BugTicket] = []
        for item in all_for_session:
            if (isinstance(item, ChangeRequest) and item.status in CR_OPEN_STATUSES) or (
                isinstance(item, BugTicket) and item.status in BUG_OPEN_STATUSES
            ):
                open_items.append(item)
        return open_items


class TicketManager:
    """Headless deterministic state-machine controller for CR and Bug tickets."""

    def __init__(
        self,
        storage: TicketStorage | None = None,
        event_bus: EventBus | None = None,
        session_storage: SessionStorage | None = None,
        dlp: ZeroTrustDLP | None = None,
    ) -> None:
        self.storage = storage or TicketStorage()
        self.event_bus = event_bus or EventBus()
        self.session_storage = session_storage
        self.dlp = dlp or ZeroTrustDLP()

    def _clean(self, value: str) -> str:
        return self.dlp.sanitize(value).clean_text.strip()

    def _emit(
        self,
        event_type: EventType,
        ticket: ChangeRequest | BugTicket,
        payload: dict[str, Any],
    ) -> None:
        sid = ticket.session_id or "global-tickets"
        event = BaseEvent(
            session_id=sid,
            event_type=event_type,
            payload={"ticket_id": ticket.ticket_id, "ticket_type": ticket.ticket_type.value, **payload},
        )
        self.event_bus.publish_sync(event)
        if self.session_storage and ticket.session_id:
            session = self.session_storage.get(ticket.session_id)
            if session is not None:
                self.session_storage.append_event(ticket.session_id, event)

    def _validate_optional_session(self, session_id: str | None) -> str | None:
        if not session_id:
            return None
        clean_sid = validate_session_id(session_id)
        if self.session_storage is not None and self.session_storage.get(clean_sid) is None:
            raise ValueError(f"Fail-Closed: Session '{clean_sid}' does not exist.")
        return clean_sid

    # --- Change Request (CR-xxx) Lifecycle ---

    def create_cr(
        self,
        title: str,
        description: str,
        *,
        session_id: str | None = None,
        door_type: DoorType = DoorType.TYPE_1,
        affected_task_ids: list[str] | None = None,
        actor: str = "User",
    ) -> ChangeRequest:
        clean_title = self._clean(title)
        clean_desc = self._clean(description)
        if not clean_title:
            raise ValueError("CR title cannot be empty.")
        if not clean_desc:
            raise ValueError("CR description cannot be empty.")

        clean_sid = self._validate_optional_session(session_id)
        clean_tasks = [t.strip() for t in (affected_task_ids or []) if t.strip()]

        def _build(tid: str) -> ChangeRequest:
            cr = ChangeRequest(
                ticket_id=tid,
                title=clean_title,
                description=clean_desc,
                door_type=door_type,
                session_id=clean_sid,
                affected_task_ids=clean_tasks,
            )
            cr.record_history(actor, "CR_CREATED", {"door_type": door_type.value})
            return cr

        created = self.storage.allocate_and_save("CR", _build)
        assert isinstance(created, ChangeRequest)
        self._emit(EventType.TICKET_CREATED, created, {"status": created.status.value, "door_type": created.door_type.value})
        return created

    def assess_cr(
        self,
        ticket_id: str,
        impact_summary: str,
        *,
        door_type: DoorType | None = None,
        affected_task_ids: list[str] | None = None,
        actor: str = "Lead",
    ) -> ChangeRequest:
        cr = self.storage.get_cr(ticket_id)
        if cr is None:
            raise ValueError(f"Change Request '{ticket_id}' not found.")

        clean_impact = self._clean(impact_summary)
        if not clean_impact:
            raise ValueError("Impact summary cannot be empty when assessing a CR.")

        if CRStatus.IMPACT_ASSESSED not in CR_ALLOWED_TRANSITIONS[cr.status]:
            raise ValueError(
                f"Cannot assess CR '{ticket_id}' from status '{cr.status.value}'."
            )

        if door_type is not None:
            cr.door_type = door_type
        if affected_task_ids is not None:
            cr.affected_task_ids = [t.strip() for t in affected_task_ids if t.strip()]

        prev_status = cr.status
        cr.impact_summary = clean_impact
        cr.status = CRStatus.IMPACT_ASSESSED
        cr.record_history(actor, "CR_IMPACT_ASSESSED", {"door_type": cr.door_type.value})

        if cr.door_type == DoorType.TYPE_1:
            cr.status = CRStatus.HITL_PENDING
            cr.record_history(actor, "CR_HITL_REQUESTED", {"reason": "Type-1 One-Way Door requires human sign-off."})
            hitl_ev = HITLRequestedEvent(
                session_id=cr.session_id or "global-tickets",
                checkpoint_id=f"cr-{cr.ticket_id.lower()}",
                title=f"Type-1 CR Approval Required: {cr.ticket_id} — {cr.title}",
                description=clean_impact,
            )
            self.event_bus.publish_sync(hitl_ev)

        self.storage.save(cr)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            cr,
            {"from_status": prev_status.value, "to_status": cr.status.value, "door_type": cr.door_type.value},
        )
        return cr

    def approve_cr(
        self,
        ticket_id: str,
        reason: str,
        *,
        actor: str = "Lead",
        allow_type1_approval: bool = True,
    ) -> ChangeRequest:
        cr = self.storage.get_cr(ticket_id)
        if cr is None:
            raise ValueError(f"Change Request '{ticket_id}' not found.")

        clean_reason = self._clean(reason)
        if not clean_reason:
            raise ValueError("Approval reason cannot be empty.")

        if cr.door_type == DoorType.TYPE_1:
            if not allow_type1_approval:
                raise PermissionError(
                    f"HUMAN_APPROVAL_REQUIRED: Type-1 CR '{ticket_id}' cannot be approved via automated/MCP channel. "
                    f"Run `luna cr approve {ticket_id} --reason \"...\"` manually."
                )
            if cr.status != CRStatus.HITL_PENDING:
                raise ValueError(
                    f"Type-1 CR '{ticket_id}' must be in HITL_PENDING (run assess first), current status: '{cr.status.value}'."
                )
        elif CRStatus.APPROVED not in CR_ALLOWED_TRANSITIONS[cr.status]:
            raise ValueError(
                f"Cannot approve CR '{ticket_id}' from status '{cr.status.value}'. Run assess first."
            )

        prev_status = cr.status
        cr.status = CRStatus.APPROVED
        cr.decision_actor = self._clean(actor) or "Lead"
        cr.decision_reason = clean_reason
        cr.record_history(cr.decision_actor, "CR_APPROVED", {"reason": clean_reason})
        self.storage.save(cr)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            cr,
            {"from_status": prev_status.value, "to_status": cr.status.value, "actor": cr.decision_actor},
        )
        return cr

    def reject_cr(
        self,
        ticket_id: str,
        reason: str,
        *,
        actor: str = "Lead",
    ) -> ChangeRequest:
        cr = self.storage.get_cr(ticket_id)
        if cr is None:
            raise ValueError(f"Change Request '{ticket_id}' not found.")

        clean_reason = self._clean(reason)
        if not clean_reason:
            raise ValueError("Rejection reason cannot be empty.")

        if CRStatus.REJECTED not in CR_ALLOWED_TRANSITIONS[cr.status]:
            raise ValueError(
                f"Cannot reject CR '{ticket_id}' from terminal status '{cr.status.value}'."
            )

        prev_status = cr.status
        cr.status = CRStatus.REJECTED
        cr.decision_actor = self._clean(actor) or "Lead"
        cr.decision_reason = clean_reason
        cr.record_history(cr.decision_actor, "CR_REJECTED", {"reason": clean_reason})
        self.storage.save(cr)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            cr,
            {"from_status": prev_status.value, "to_status": cr.status.value, "actor": cr.decision_actor},
        )
        return cr

    def apply_cr(
        self,
        ticket_id: str,
        *,
        spec_version: str | None = None,
        actor: str = "Lead",
    ) -> ChangeRequest:
        cr = self.storage.get_cr(ticket_id)
        if cr is None:
            raise ValueError(f"Change Request '{ticket_id}' not found.")

        if CRStatus.APPLIED not in CR_ALLOWED_TRANSITIONS[cr.status]:
            raise ValueError(
                f"Cannot apply CR '{ticket_id}' from status '{cr.status.value}'. CR must be APPROVED first."
            )

        prev_status = cr.status
        resolved_version = spec_version.strip() if spec_version else None

        if self.session_storage and cr.session_id:
            session = self.session_storage.get(cr.session_id)
            if session is not None:
                new_ver = resolved_version or _bump_minor_version(session.spec_version)
                session.spec_version = new_ver
                session.log_action(
                    actor,
                    "CR_APPLIED",
                    {"ticket_id": cr.ticket_id, "spec_version": new_ver, "affected_task_ids": cr.affected_task_ids},
                )
                self.session_storage.save(session)
                resolved_version = new_ver

        cr.spec_version = resolved_version or "1.1"
        cr.status = CRStatus.APPLIED
        cr.record_history(actor, "CR_APPLIED", {"spec_version": cr.spec_version})
        self.storage.save(cr)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            cr,
            {"from_status": prev_status.value, "to_status": cr.status.value, "spec_version": cr.spec_version},
        )
        return cr

    # --- Bug Ticket (BUG-xxx) Lifecycle ---

    def create_bug(
        self,
        title: str,
        description: str,
        *,
        severity: BugSeverity = BugSeverity.MEDIUM,
        session_id: str | None = None,
        repro_steps: str = "",
        actor: str = "User",
    ) -> BugTicket:
        clean_title = self._clean(title)
        clean_desc = self._clean(description)
        if not clean_title:
            raise ValueError("Bug title cannot be empty.")
        if not clean_desc:
            raise ValueError("Bug description cannot be empty.")

        clean_sid = self._validate_optional_session(session_id)
        clean_repro = self._clean(repro_steps) if repro_steps else ""

        def _build(tid: str) -> BugTicket:
            bug = BugTicket(
                ticket_id=tid,
                title=clean_title,
                description=clean_desc,
                severity=severity,
                session_id=clean_sid,
                repro_steps=clean_repro,
            )
            bug.record_history(actor, "BUG_CREATED", {"severity": severity.value})
            return bug

        created = self.storage.allocate_and_save("BUG", _build)
        assert isinstance(created, BugTicket)
        self._emit(EventType.TICKET_CREATED, created, {"status": created.status.value, "severity": created.severity.value})
        return created

    def triage_bug(
        self,
        ticket_id: str,
        *,
        severity: BugSeverity | None = None,
        root_cause: str = "",
        actor: str = "Lead",
    ) -> BugTicket:
        bug = self.storage.get_bug(ticket_id)
        if bug is None:
            raise ValueError(f"Bug Ticket '{ticket_id}' not found.")

        if BugStatus.TRIAGED not in BUG_ALLOWED_TRANSITIONS[bug.status]:
            raise ValueError(
                f"Cannot triage BUG '{ticket_id}' from status '{bug.status.value}'."
            )

        prev_status = bug.status
        if severity is not None:
            bug.severity = severity
        if root_cause.strip():
            bug.root_cause = self._clean(root_cause)
        bug.status = BugStatus.TRIAGED
        bug.record_history(actor, "BUG_TRIAGED", {"severity": bug.severity.value})
        self.storage.save(bug)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            bug,
            {"from_status": prev_status.value, "to_status": bug.status.value, "severity": bug.severity.value},
        )
        return bug

    def start_bug(self, ticket_id: str, *, actor: str = "Dev") -> BugTicket:
        bug = self.storage.get_bug(ticket_id)
        if bug is None:
            raise ValueError(f"Bug Ticket '{ticket_id}' not found.")

        if BugStatus.IN_PROGRESS not in BUG_ALLOWED_TRANSITIONS[bug.status]:
            raise ValueError(
                f"Cannot start BUG '{ticket_id}' from status '{bug.status.value}'. Triage first."
            )

        prev_status = bug.status
        bug.status = BugStatus.IN_PROGRESS
        bug.record_history(actor, "BUG_STARTED")
        self.storage.save(bug)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            bug,
            {"from_status": prev_status.value, "to_status": bug.status.value},
        )
        return bug

    def verify_bug(
        self,
        ticket_id: str,
        evidence: str,
        *,
        resolution: str = "",
        actor: str = "QA",
    ) -> BugTicket:
        bug = self.storage.get_bug(ticket_id)
        if bug is None:
            raise ValueError(f"Bug Ticket '{ticket_id}' not found.")

        clean_evidence = self._clean(evidence)
        if not clean_evidence:
            raise ValueError("Verification evidence cannot be empty (L-04 anti-fake-close gate).")

        if BugStatus.VERIFIED not in BUG_ALLOWED_TRANSITIONS[bug.status]:
            raise ValueError(
                f"Cannot verify BUG '{ticket_id}' from status '{bug.status.value}'. Bug must be IN_PROGRESS."
            )

        prev_status = bug.status
        bug.evidence_refs.append(clean_evidence)
        if resolution.strip():
            bug.resolution = self._clean(resolution)
        bug.status = BugStatus.VERIFIED
        bug.record_history(actor, "BUG_VERIFIED", {"evidence": clean_evidence})
        self.storage.save(bug)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            bug,
            {"from_status": prev_status.value, "to_status": bug.status.value},
        )
        return bug

    def close_bug(self, ticket_id: str, *, actor: str = "Lead") -> BugTicket:
        bug = self.storage.get_bug(ticket_id)
        if bug is None:
            raise ValueError(f"Bug Ticket '{ticket_id}' not found.")

        if BugStatus.CLOSED not in BUG_ALLOWED_TRANSITIONS[bug.status]:
            raise ValueError(
                f"Cannot close BUG '{ticket_id}' from status '{bug.status.value}'. Bug must be VERIFIED first."
            )

        if not [e for e in bug.evidence_refs if e.strip()]:
            raise ValueError(
                f"Fail-Closed (L-04): Cannot close BUG '{ticket_id}' without verification evidence."
            )

        prev_status = bug.status
        bug.status = BugStatus.CLOSED
        bug.record_history(actor, "BUG_CLOSED")
        self.storage.save(bug)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            bug,
            {"from_status": prev_status.value, "to_status": bug.status.value},
        )
        return bug
