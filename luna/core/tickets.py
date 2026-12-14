"""Deterministic Change Request (CR) and Bug Ticket Lifecycle for Luna Harness.

Addresses Pain Points:
- R-03: Scope creep / doing unapproved work outside the signed-off spec.
- R-05: Goal drift across long sessions.
- L-04: Corrective actions closed without verification evidence.
- M-03: Concurrent multi-agent write collisions on shared state files.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from filelock import FileLock
from pydantic import BaseModel, Field, ValidationError

from luna.core.errors import (
    REASON_CR_DOOR_BELOW_SESSION,
    REASON_CR_NOT_ASSESSED,
    REASON_CR_NOT_HITL_PENDING,
    REASON_IMPACT_REQUIRED,
    ConcurrentModificationError,
    CRBlockedByCriticalBugError,
    CRSessionBlockedError,
    HumanApprovalRequiredError,
    InternalStateError,
    InvalidInputError,
    LinkedSessionNotFoundError,
    SessionLineageViolationError,
    TicketNotFoundError,
    require_dependency,
)
from luna.core.events import (
    HITL_REQUIRED_ROLE,
    UNKNOWN_ACTOR,
    BaseEvent,
    EventBus,
    EventType,
    HITLRequestedEvent,
)
from luna.core.persistence import (
    SessionStorage,
    _lock_path,
    _write_atomic_unlocked,
    validate_session_id,
)
from luna.core.ports.approver import ApprovalCredential
from luna.core.security.approval_audit import (
    ApprovalAuditRecord,
    CredentialSource,
    EntryPoint,
    build_audit_record,
    write_cr_audit,
    write_cr_history,
)
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_approval_request, cr_classification_request
from luna.core.security.dlp import ZeroTrustDLP
from luna.core.state import PipelineStatus, SessionTrustLevel

CR_ID_PATTERN = re.compile(r"^CR-\d{3,6}$")
BUG_ID_PATTERN = re.compile(r"^BUG-\d{3,6}$")
TICKET_ID_PATTERN = re.compile(r"^(?:CR|BUG)-\d{3,6}$")

logger = logging.getLogger(__name__)


def validate_ticket_id(ticket_id: str) -> str:
    """Strictly validates CR-xxx / BUG-xxx identifiers to block path traversal."""
    if not ticket_id or not TICKET_ID_PATTERN.match(ticket_id):
        raise InvalidInputError(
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
    revision: int = 0
    title: str
    description: str
    status: CRStatus = CRStatus.OPEN
    door_type: DoorType = DoorType.TYPE_1
    session_id: str | None = None
    session_history: list[str] = Field(default_factory=list)
    affected_task_ids: list[str] = Field(default_factory=list)
    impact_summary: str = ""
    spec_version: str | None = None
    decision_actor: str = ""
    decision_claimed_name: str = ""
    decision_reason: str = ""
    approval_channel: str = ""
    human_signoff_ref: str = ""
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
    revision: int = 0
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


DEFAULT_TICKETS_DIR = Path(".luna/tickets")


def _read_ticket_disk_snapshot(path: Path, ticket_id: str) -> dict[str, Any] | None:
    """Raw JSON dict of an existing ticket file, or `None` when absent (BL-26 M2).

    A corrupt or unreadable existing ticket file raises InternalStateError instead of returning `{}`
    so a brand-new revision-0 ticket can never silently overwrite a corrupt file on disk.
    """
    if path.is_symlink() and not path.exists():
        raise InternalStateError(
            f"Ticket file for '{ticket_id}' is a broken symlink.",
            details={"ticket_id": ticket_id, "field": "$"},
        )
    try:
        raw_text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (UnicodeDecodeError, OSError) as err:
        raise InternalStateError(
            f"Ticket file for '{ticket_id}' is unreadable ({type(err).__name__}).",
            details={"ticket_id": ticket_id, "field": "$"},
        ) from None
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as err:
        raise InternalStateError(
            f"Ticket file for '{ticket_id}' is not valid JSON (line {err.lineno}).",
            details={"ticket_id": ticket_id, "field": "$"},
        ) from None
    if not isinstance(data, dict):
        raise InternalStateError(
            f"Ticket file for '{ticket_id}' must hold a JSON object, got {type(data).__name__}.",
            details={"ticket_id": ticket_id, "field": "$"},
        )
    stored_id = data.get("ticket_id")
    if not isinstance(stored_id, str) or not stored_id.strip():
        raise InternalStateError(
            f"Ticket file for '{ticket_id}' is missing a valid ticket_id.",
            details={"ticket_id": ticket_id, "field": "ticket_id"},
        )
    if stored_id != ticket_id:
        raise InternalStateError(
            f"Ticket file for '{ticket_id}' holds mismatched ticket_id '{stored_id}'.",
            details={"ticket_id": ticket_id, "stored_ticket_id": stored_id, "field": "ticket_id"},
        )
    if "revision" in data:
        rev = data["revision"]
        if isinstance(rev, bool) or not isinstance(rev, int) or rev < 0:
            raise InternalStateError(
                f"Ticket file for '{ticket_id}' has invalid revision {repr(rev)[:40]}.",
                details={"ticket_id": ticket_id, "field": "revision"},
            )
    return data


def _ticket_revision_of(snapshot: dict[str, Any]) -> int:
    """`revision` of a ticket snapshot; 0 when missing (legacy files before BL-26 M2)."""
    value = snapshot.get("revision", 0)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


class TicketStorage:
    """Persists CR-xxx and BUG-xxx tickets atomically under .luna/tickets/.

    The directory comes from the caller (`LunaSettings.luna_tickets_dir` at the entry point); this
    class does not read the environment (Requirement 19.2).
    """

    def __init__(self, tickets_dir: Path | None = None) -> None:
        if tickets_dir is not None:
            self.tickets_dir = Path(tickets_dir)
        else:
            self.tickets_dir = DEFAULT_TICKETS_DIR

        self.tickets_dir.mkdir(parents=True, exist_ok=True)
        self._resolved_root = self.tickets_dir.resolve()

    def _safe_path(self, ticket_id: str) -> Path:
        clean_id = validate_ticket_id(ticket_id)
        target = (self.tickets_dir / f"{clean_id}.json").resolve()
        if not target.is_relative_to(self._resolved_root):
            raise InvalidInputError(f"Path traversal detected for ticket_id '{ticket_id}'.")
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
        """Compare-and-write under one file lock (BL-26 M2).

        Refuses stale writes with ConcurrentModificationError when the on-disk `revision`
        differs from `ticket.revision`, preventing lost updates between CLI and MCP writers.
        """
        target = self._safe_path(ticket.ticket_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(_lock_path(target)), timeout=10.0):
            snapshot = _read_ticket_disk_snapshot(target, ticket.ticket_id) or {}
            on_disk = _ticket_revision_of(snapshot)
            if on_disk != ticket.revision:
                raise ConcurrentModificationError(
                    f"CONCURRENT_MODIFICATION: ticket '{ticket.ticket_id}' was modified by another writer "
                    f"(on disk revision {on_disk}, this copy {ticket.revision}). Reload and retry.",
                    details={
                        "ticket_id": ticket.ticket_id,
                        "expected_revision": ticket.revision,
                        "disk_revision": on_disk,
                    },
                )
            new_revision = ticket.revision + 1
            payload = ticket.model_copy(update={"revision": new_revision}).model_dump_json(indent=2)
            _write_atomic_unlocked(target, payload)
            ticket.revision = new_revision
        return target

    def get(self, ticket_id: str) -> ChangeRequest | BugTicket | None:
        target = self._safe_path(ticket_id)
        if not target.is_file():
            return None
        try:
            raw = target.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError, OSError) as err:
            logger.warning("Skipping unreadable ticket file '%s': %s", target.name, type(err).__name__)
            return None
        if not isinstance(data, dict):
            logger.warning(
                "Skipping invalid ticket file '%s': expected JSON object, got %s",
                target.name,
                type(data).__name__,
            )
            return None
        try:
            ttype = data.get("ticket_type")
            if ttype == TicketType.CR.value or ticket_id.startswith("CR-"):
                return ChangeRequest.model_validate(data)
            return BugTicket.model_validate(data)
        except ValidationError as err:
            logger.warning("Skipping schema-invalid ticket file '%s': %s", target.name, type(err).__name__)
            return None

    def get_cr(self, ticket_id: str) -> ChangeRequest | None:
        if not CR_ID_PATTERN.match(ticket_id):
            raise InvalidInputError(f"Invalid CR ticket_id '{ticket_id}'. Expected format CR-001.")
        ticket = self.get(ticket_id)
        return ticket if isinstance(ticket, ChangeRequest) else None

    def get_bug(self, ticket_id: str) -> BugTicket | None:
        if not BUG_ID_PATTERN.match(ticket_id):
            raise InvalidInputError(f"Invalid Bug ticket_id '{ticket_id}'. Expected format BUG-001.")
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
        approval_guard: ApprovalGuard | None = None,
    ) -> None:
        self._storage = storage
        self.event_bus = event_bus or EventBus()
        self.session_storage = session_storage
        self.dlp = dlp or ZeroTrustDLP()
        # Without a guard every Type-1 approval is denied (fail-closed).
        self.approval_guard = approval_guard

    @property
    def storage(self) -> TicketStorage:
        return require_dependency(self._storage, component="TicketManager", name="storage")

    @storage.setter
    def storage(self, value: TicketStorage | None) -> None:
        self._storage = value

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
            raise LinkedSessionNotFoundError(
                f"Fail-Closed: Session '{clean_sid}' does not exist.", details={"session_id": clean_sid, "kind": "session"}
            )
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
        entry_point: EntryPoint = "cli",
    ) -> ChangeRequest:
        if door_type == DoorType.TYPE_2:
            # 1B: the approver's signature that makes a CR Type-2 is bound to its id, which does not exist yet.
            raise HumanApprovalRequiredError(
                "A Change Request cannot be created as Type-2: the approver's signature that classifies it is "
                "bound to the CR id, which does not exist yet. Create it as Type-1, then classify it with "
                "`assess` and a credential.",
                details={
                    "denial_reason": "CREDENTIAL_MISSING",
                    "purpose": "classify",
                    "door_type": DoorType.TYPE_2.value,
                    "entry_point": entry_point,
                    "status": "NOT_CREATED",
                },
            )
        clean_title = self._clean(title)
        clean_desc = self._clean(description)
        if not clean_title:
            raise InvalidInputError("CR title cannot be empty.")
        if not clean_desc:
            raise InvalidInputError("CR description cannot be empty.")

        clean_sid = self._validate_optional_session(session_id)
        clean_tasks = [t.strip() for t in (affected_task_ids or []) if t.strip()]

        def _build(tid: str) -> ChangeRequest:
            cr = ChangeRequest(
                ticket_id=tid,
                title=clean_title,
                description=clean_desc,
                door_type=door_type,
                session_id=clean_sid,
                session_history=[clean_sid] if clean_sid else [],
                affected_task_ids=clean_tasks,
            )
            cr.record_history(actor, "CR_CREATED", {"door_type": door_type.value, "entry_point": entry_point})
            return cr

        created = self.storage.allocate_and_save("CR", _build)
        if not isinstance(created, ChangeRequest):
            raise InternalStateError(
                "Ticket storage returned a different ticket type than the one requested",
                details={"requested": "CR", "returned": type(created).__name__},
            )
        if clean_sid and self.session_storage is not None:
            linked_sess = self.session_storage.get(clean_sid)
            if linked_sess is not None and linked_sess.ticket_id != created.ticket_id:
                linked_sess.ticket_id = created.ticket_id
                self.session_storage.save(linked_sess)
        self._emit(EventType.TICKET_CREATED, created, {"status": created.status.value, "door_type": created.door_type.value})
        return created

    def bind_session(  # noqa: PLR0912  # listed in complexity-baseline.json
        self,
        ticket_id: str,
        session_id: str,
        *,
        supersede_session_id: str | None = None,
        reason: str = "",
        actor: str = "User",
    ) -> ChangeRequest:
        """Enforces per-ticket session binding & lineage (CR-002).

        - Independent tickets may run parallel sessions freely.
        - A ticket already bound to a session CANNOT switch to a floating new session
          unless `supersede_session_id` matches the current bound session AND a non-empty
          `reason` is provided. The old session is preserved as SUPERSEDED (never wiped).
        """
        cr = self.storage.get_cr(ticket_id)
        if cr is None:
            raise TicketNotFoundError(
                f"Change Request '{ticket_id}' not found.", details={"ticket_id": ticket_id}
            )

        clean_sid = self._bind_target(cr, session_id)
        if cr.session_id and cr.session_id not in cr.session_history:
            cr.session_history.append(cr.session_id)

        # Case 1: Idempotent resume of the already-bound session
        if cr.session_id == clean_sid:
            if self.session_storage is not None:
                sess = self.session_storage.get(clean_sid)
                if sess is not None and sess.ticket_id != cr.ticket_id:
                    sess.ticket_id = cr.ticket_id
                    self.session_storage.save(sess)
            self.storage.save(cr)
            return cr

        # Case 2: First session binding for this ticket
        if cr.session_id is None:
            cr.session_id = clean_sid
            if clean_sid not in cr.session_history:
                cr.session_history.append(clean_sid)
            cr.record_history(actor, "CR_SESSION_BOUND", {"session_id": clean_sid})
            self.storage.save(cr)
            if self.session_storage is not None:
                sess = self.session_storage.get(clean_sid)
                if sess is not None:
                    sess.ticket_id = cr.ticket_id
                    self.session_storage.save(sess)
            self._emit(EventType.TICKET_TRANSITIONED, cr, {"action": "CR_SESSION_BOUND", "session_id": clean_sid})
            return cr

        # Case 3: Ticket already bound to a DIFFERENT session -> require explicit supersede + reason
        old_sid = cr.session_id
        clean_reason = self._clean(reason)
        if not supersede_session_id or supersede_session_id.strip() != old_sid or not clean_reason:
            raise SessionLineageViolationError(
                f"SESSION_LINEAGE_VIOLATION: CR '{ticket_id}' is already bound to session '{old_sid}'. "
                f"Resume '{old_sid}' or pass --supersede {old_sid} --supersede-reason \"<reason>\" "
                "to create a linked replacement without erasing history."
            )

        if self.session_storage is not None:
            old_sess = self.session_storage.get(old_sid)
            if old_sess is not None:
                old_sess.status = PipelineStatus.SUPERSEDED
                old_sess.superseded_by = clean_sid
                old_sess.supersede_reason = clean_reason
                old_sess.log_action(
                    actor,
                    "SESSION_SUPERSEDED",
                    {"ticket_id": cr.ticket_id, "superseded_by": clean_sid, "reason": clean_reason},
                )
                self.session_storage.save(old_sess)

            new_sess = self.session_storage.get(clean_sid)
            if new_sess is not None:
                new_sess.ticket_id = cr.ticket_id
                new_sess.parent_session_id = old_sid
                new_sess.log_action(
                    actor,
                    "SESSION_SUPERSEDED_FROM",
                    {"ticket_id": cr.ticket_id, "parent_session_id": old_sid, "reason": clean_reason},
                )
                self.session_storage.save(new_sess)

        cr.session_id = clean_sid
        if clean_sid not in cr.session_history:
            cr.session_history.append(clean_sid)
        cr.record_history(
            actor,
            "CR_SESSION_SUPERSEDED",
            {"from_session_id": old_sid, "to_session_id": clean_sid, "reason": clean_reason},
        )
        self.storage.save(cr)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            cr,
            {"action": "CR_SESSION_SUPERSEDED", "from_session_id": old_sid, "to_session_id": clean_sid},
        )
        return cr

    def _enforce_cr_cross_locks(self, cr: ChangeRequest, *, action: str) -> None:
        """Cross-checks linked DeliveryManager Session health and open CRITICAL BUGs (CR-002)."""
        if cr.session_id and self.session_storage is not None:
            sess = self.session_storage.get(cr.session_id)
            if sess is None:
                raise CRSessionBlockedError(
                    f"CR_SESSION_BLOCKED: Linked session '{cr.session_id}' for CR '{cr.ticket_id}' does not exist."
                )
            if sess.status in (PipelineStatus.FAILED, PipelineStatus.CANCELLED, PipelineStatus.SUPERSEDED):
                raise CRSessionBlockedError(
                    f"CR_SESSION_BLOCKED: Cannot {action} CR '{cr.ticket_id}' while linked session "
                    f"'{cr.session_id}' is in status '{sess.status.value}'."
                )
            if sess.trust_level == SessionTrustLevel.SELF_EVALUATED:
                raise CRSessionBlockedError(
                    f"CR_SESSION_BLOCKED: Cannot {action} CR '{cr.ticket_id}' while linked session "
                    f"'{cr.session_id}' is SELF_EVALUATED (unverified). Confirm via `luna approve` "
                    "or run independent Blind Reviewer first."
                )

        related_sids = set(cr.session_history)
        if cr.session_id:
            related_sids.add(cr.session_id)

        blocking_bugs: list[str] = []
        for sid in sorted(related_sids):
            for item in self.storage.list_open_for_session(sid):
                if isinstance(item, BugTicket) and item.severity == BugSeverity.CRITICAL:
                    if item.ticket_id not in blocking_bugs:
                        blocking_bugs.append(item.ticket_id)

        if blocking_bugs:
            raise CRBlockedByCriticalBugError(
                f"CR_BLOCKED_BY_CRITICAL_BUG: Cannot {action} CR '{cr.ticket_id}' while open "
                f"CRITICAL bug(s) exist: {', '.join(blocking_bugs)}."
            )

    def assess_cr(
        self,
        ticket_id: str,
        impact_summary: str = "",
        *,
        door_type: DoorType | None = None,
        affected_task_ids: list[str] | None = None,
        actor: str = UNKNOWN_ACTOR,
        claimed_name: str = "",
        credential: ApprovalCredential | None = None,
        entry_point: EntryPoint = "cli",
        claimed_signoff: str = "",
        credential_source: CredentialSource = "signed_key",
        approver_unavailable: bool = False,
        now: datetime | None = None,
    ) -> ChangeRequest:
        """`claimed_name` is a self-declared name (CLI `--actor`), stored only as such."""
        cr = self.storage.get_cr(ticket_id)
        if cr is None:
            raise TicketNotFoundError(
                f"Change Request '{ticket_id}' not found.", details={"ticket_id": ticket_id}
            )
        clean_claimed = self._clean(claimed_name) if claimed_name else ""

        clean_impact = self._clean(impact_summary)
        effective_door = door_type if door_type is not None else cr.door_type
        if not clean_impact and effective_door == DoorType.TYPE_1:
            raise InvalidInputError(
                "Impact summary cannot be empty when assessing a Type-1 CR (--impact is required).",
                details={"reason": REASON_IMPACT_REQUIRED, "ticket_id": ticket_id, "option": "--impact"},
            )

        if CRStatus.IMPACT_ASSESSED not in CR_ALLOWED_TRANSITIONS[cr.status]:
            raise InvalidInputError(
                f"Cannot assess CR '{ticket_id}' from status '{cr.status.value}'."
            )

        # 1B + 1D: going from Type-1 to Type-2 is the one change an agent must not make alone.
        classified: ApprovalAuditRecord | None = None
        if door_type == DoorType.TYPE_2 and cr.door_type == DoorType.TYPE_1:
            classified = self._authorize_classification(
                cr,
                credential=credential,
                entry_point=entry_point,
                claimed_name=clean_claimed,
                claimed_signoff=claimed_signoff,
                now=now,
                credential_source=credential_source,
                approver_unavailable=approver_unavailable,
            )

        if door_type is not None:
            cr.door_type = door_type
        if affected_task_ids is not None:
            cr.affected_task_ids = [t.strip() for t in affected_task_ids if t.strip()]

        prev_status = cr.status
        cr.impact_summary = clean_impact
        cr.status = CRStatus.IMPACT_ASSESSED
        assessed_details: dict[str, Any] = {"door_type": cr.door_type.value, "entry_point": entry_point}
        if clean_claimed:
            assessed_details["claimed_name"] = clean_claimed
        cr.record_history(actor, "CR_IMPACT_ASSESSED", assessed_details)
        if classified is not None:
            write_cr_history(cr, classified, action="CR_DOOR_CLASSIFIED")

        if cr.door_type == DoorType.TYPE_1:
            cr.status = CRStatus.HITL_PENDING
            cr.record_history(actor, "CR_HITL_REQUESTED", {"reason": "Type-1 One-Way Door requires human sign-off."})
            hitl_ev = HITLRequestedEvent(
                session_id=cr.session_id or "global-tickets",
                checkpoint_id=f"cr-{cr.ticket_id.lower()}",
                title=f"Type-1 CR Approval Required: {cr.ticket_id} — {cr.title}",
                description=clean_impact,
                required_role=HITL_REQUIRED_ROLE,
            )
            self.event_bus.publish_sync(hitl_ev)

        self._save_or_release_nonce(cr, credential, consumed=classified is not None)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            cr,
            {"from_status": prev_status.value, "to_status": cr.status.value, "door_type": cr.door_type.value},
        )
        return cr

    def _save_or_release_nonce(
        self, cr: ChangeRequest, credential: ApprovalCredential | None, *, consumed: bool
    ) -> None:
        """Persists `cr`; releases a consumed approval nonce if the write fails (e.g. concurrent edit)."""
        try:
            self.storage.save(cr)
        except Exception:
            if consumed and credential is not None and self.approval_guard is not None:
                try:
                    self.approval_guard.nonce_store.release(credential.payload.nonce)
                except Exception as release_err:  # noqa: BLE001 — rollback must never mask the primary save error
                    logger.warning(
                        "Could not release consumed approval nonce after failed ticket save (%s).",
                        type(release_err).__name__,
                    )
            raise

    def check_door_floor(self, ticket_id: str) -> None:
        """1D, asked up front by the CLI so nobody types a passphrase (or signs a token) for a classification
        that the session floor will refuse whatever the signature."""
        cr = self.storage.get_cr(ticket_id)
        if cr is None:
            raise TicketNotFoundError(f"Change Request '{ticket_id}' not found.", details={"ticket_id": ticket_id})
        self._enforce_session_door_floor(cr)

    def _bind_target(self, cr: ChangeRequest, session_id: str) -> str:
        """The validated id of the session `bind_session` links the CR to. A Type-2 CR cannot join a session whose
        plan is Type-1 (1D): the floor holds on binding, not only on classification."""
        clean_sid = validate_session_id(session_id)
        if cr.door_type == DoorType.TYPE_2:
            self._enforce_session_door_floor(cr, session_id=clean_sid)
        return clean_sid

    def _enforce_session_door_floor(self, cr: ChangeRequest, session_id: str | None = None) -> None:
        """1D: a CR linked to a session whose plan was classified Type-1 cannot be lowered to Type-2, signature
        or not. Change the plan's classification or unlink the CR instead.

        `session_id` overrides the CR's own link: `bind_session` checks the session the CR is about to join. The
        floor is also checked when a Type-2 CR is approved and when it is bound, not only when it is classified,
        because the session's door can change after the classification."""
        target_sid = session_id or cr.session_id
        if not target_sid or self.session_storage is None:
            return
        session = self.session_storage.get(target_sid)
        door = session.artifacts.bezos_door_classification if session is not None else None
        if door is not None and door.door_type == "type_1_one_way":
            raise InvalidInputError(
                f"CR '{cr.ticket_id}' is linked to session '{target_sid}', whose plan is Type-1: "
                "it cannot be lowered to Type-2.",
                details={
                    "reason": REASON_CR_DOOR_BELOW_SESSION,
                    "ticket_id": cr.ticket_id,
                    "session_id": target_sid,
                    "session_door": door.door_type,
                },
            )

    def _refuse_unsigned_type2_from_mcp(
        self, cr: ChangeRequest, *, entry_point: EntryPoint, claimed_name: str, now: datetime | None
    ) -> None:
        """MCP cannot approve a Type-2 CR whose history has no `CR_DOOR_CLASSIFIED` (no approver signature
        classified it). The CLI can still approve it: a human is at the console."""
        if entry_point != "mcp" or any(h.get("action") == "CR_DOOR_CLASSIFIED" for h in cr.history):
            return
        audit = build_audit_record(
            outcome="denied",
            entry_point=entry_point,
            claimed_name=claimed_name,
            reason="Type-2 without a classification signature",
            denial_reason="ENTRY_POINT_FORBIDDEN",
            now=now,
        )
        write_cr_history(cr, audit, action="CR_APPROVAL_DENIED")
        self.storage.save(cr)
        checkpoint_id = f"cr-{cr.ticket_id.lower()}"
        self._emit(
            EventType.APPROVAL_DENIED,
            cr,
            {
                "checkpoint_id": checkpoint_id,
                "entry_point": entry_point,
                "denial_reason": "ENTRY_POINT_FORBIDDEN",
                "status": cr.status.value,
                "purpose": "classify",
            },
        )
        raise HumanApprovalRequiredError(
            f"CR '{cr.ticket_id}' is Type-2 but no approver signature classified it: it cannot be approved over "
            "MCP. The Owner classifies it with their signing key, or approves it on the CLI.",
            details={
                "ticket_id": cr.ticket_id,
                "checkpoint_id": checkpoint_id,
                "denial_reason": "ENTRY_POINT_FORBIDDEN",
                "status": cr.status.value,
                "purpose": "classify",
            },
        )

    def _authorize_classification(
        self,
        cr: ChangeRequest,
        *,
        credential: ApprovalCredential | None,
        entry_point: EntryPoint,
        claimed_name: str,
        claimed_signoff: str,
        now: datetime | None,
        credential_source: CredentialSource,
        approver_unavailable: bool,
    ) -> ApprovalAuditRecord:
        """Single call site of the Approval_Guard for Type-1 to Type-2 classification. Returns the accepted audit
        record, or records the denial (history, save, APPROVAL_DENIED event) and raises. MCP never has a
        credential, so the guard always denies it."""
        self._enforce_session_door_floor(cr)
        guard = self.approval_guard or ApprovalGuard(None)
        decision = guard.authorize(
            cr_classification_request(cr),
            credential,
            entry_point=entry_point,
            claimed_name=claimed_name,
            claimed_signoff=claimed_signoff,
            reason="Classify as Type-2",
            now=now,
            credential_source=credential_source,
            approver_unavailable=approver_unavailable,
        )
        if decision.accepted:
            return decision.audit
        write_cr_history(cr, decision.audit, action="CR_CLASSIFICATION_DENIED")
        self.storage.save(cr)
        checkpoint_id = f"cr-{cr.ticket_id.lower()}"
        self._emit(
            EventType.APPROVAL_DENIED,
            cr,
            {
                "checkpoint_id": checkpoint_id,
                "entry_point": entry_point,
                "denial_reason": decision.denial_reason,
                "status": cr.status.value,
                "purpose": "classify",
            },
        )
        raise HumanApprovalRequiredError(
            f"Classifying CR '{cr.ticket_id}' as Type-2 was denied by Approval_Guard: {decision.denial_reason}.",
            details={
                "ticket_id": cr.ticket_id,
                "checkpoint_id": checkpoint_id,
                "denial_reason": decision.denial_reason,
                "status": cr.status.value,
                "purpose": "classify",
            },
        )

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
        """Approves a CR. Type-1 CRs go through the Approval_Guard after the existing
        preconditions (existence, reason, HITL_PENDING, cross-locks); a denial is recorded
        in `history`, emitted as APPROVAL_DENIED and raised as HumanApprovalRequiredError.

        Exception (Owner decision 2026-12-04, option A): a Type-1 CR arriving from MCP goes
        to the guard right after loading, before any other check, so MCP always answers
        HUMAN_APPROVAL_REQUIRED (1.5) even when a precondition would also fail."""
        cr = self.storage.get_cr(ticket_id)
        if cr is None:
            raise TicketNotFoundError(
                f"Change Request '{ticket_id}' not found.", details={"ticket_id": ticket_id}
            )

        clean_reason = self._clean(reason)
        guard_kwargs: dict[str, Any] = {
            "credential": credential,
            "entry_point": entry_point,
            "claimed_name": claimed_name,
            "claimed_signoff": claimed_signoff,
            "reason": clean_reason,
            "now": now,
            "credential_source": credential_source,
            "approver_unavailable": approver_unavailable,
        }
        early_record: ApprovalAuditRecord | None = None
        if cr.door_type == DoorType.TYPE_1 and entry_point == "mcp":
            # The real guard always denies MCP; the guard is still asked exactly once.
            early_record = self._authorize_type1_cr(cr, **guard_kwargs)
        if cr.door_type == DoorType.TYPE_2:
            # A Type-2 CR without a recorded classification signature (written by v0.3.0 / v0.4.0, when an agent
            # could declare Type-2) is not approvable over MCP; and the session floor holds at approval time.
            self._refuse_unsigned_type2_from_mcp(cr, entry_point=entry_point, claimed_name=claimed_name, now=now)
            self._enforce_session_door_floor(cr)

        if not clean_reason:
            raise InvalidInputError("Approval reason cannot be empty.")

        if cr.door_type == DoorType.TYPE_1:
            if cr.status != CRStatus.HITL_PENDING:
                raise InvalidInputError(
                    f"Type-1 CR '{ticket_id}' must be in HITL_PENDING (run assess first), current status: '{cr.status.value}'.",
                    details={
                        "reason": REASON_CR_NOT_ASSESSED if cr.status == CRStatus.OPEN else REASON_CR_NOT_HITL_PENDING,
                        "ticket_id": ticket_id,
                        "status": cr.status.value,
                        "door_type": cr.door_type.value,
                    },
                )
        elif CRStatus.APPROVED not in CR_ALLOWED_TRANSITIONS[cr.status]:
            raise InvalidInputError(
                f"Cannot approve CR '{ticket_id}' from status '{cr.status.value}'. Run assess first.",
                details={
                    "reason": REASON_CR_NOT_ASSESSED if cr.status == CRStatus.OPEN else "CR_BAD_STATUS",
                    "ticket_id": ticket_id,
                    "status": cr.status.value,
                    "door_type": cr.door_type.value,
                },
            )

        self._enforce_cr_cross_locks(cr, action="approve")

        if cr.door_type == DoorType.TYPE_1:
            record = early_record or self._authorize_type1_cr(cr, **guard_kwargs)
        else:
            record = build_audit_record(
                outcome="approved",
                entry_point=entry_point,
                claimed_name=claimed_name,
                claimed_signoff=claimed_signoff,
                reason=clean_reason,
                now=now,
            )

        prev_status = cr.status
        cr.status = CRStatus.APPROVED
        cr.decision_reason = clean_reason
        write_cr_audit(cr, record, action="CR_APPROVED")
        self._save_or_release_nonce(cr, credential, consumed=cr.door_type == DoorType.TYPE_1)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            cr,
            {
                "from_status": prev_status.value,
                "to_status": cr.status.value,
                "actor": cr.decision_actor,
                "approval_channel": cr.approval_channel,
            },
        )
        return cr

    def _authorize_type1_cr(
        self,
        cr: ChangeRequest,
        *,
        credential: ApprovalCredential | None,
        entry_point: EntryPoint,
        claimed_name: str,
        claimed_signoff: str,
        reason: str,
        now: datetime | None,
        credential_source: CredentialSource,
        approver_unavailable: bool,
    ) -> ApprovalAuditRecord:
        """Single call site of the Approval_Guard for CRs. Returns the accepted audit record,
        or records the denial (history, save, APPROVAL_DENIED event) and raises."""
        guard = self.approval_guard or ApprovalGuard(None)
        decision = guard.authorize(
            cr_approval_request(cr),
            credential,
            entry_point=entry_point,
            claimed_name=claimed_name,
            claimed_signoff=claimed_signoff,
            reason=reason,
            now=now,
            credential_source=credential_source,
            approver_unavailable=approver_unavailable,
        )
        if decision.accepted:
            return decision.audit
        write_cr_audit(cr, decision.audit, action="CR_APPROVAL_DENIED")
        self.storage.save(cr)
        checkpoint_id = f"cr-{cr.ticket_id.lower()}"
        self._emit(
            EventType.APPROVAL_DENIED,
            cr,
            {
                "checkpoint_id": checkpoint_id,
                "entry_point": entry_point,
                "denial_reason": decision.denial_reason,
                "status": cr.status.value,
            },
        )
        raise HumanApprovalRequiredError(
            f"Type-1 CR '{cr.ticket_id}' approval denied by Approval_Guard: {decision.denial_reason}.",
            details={
                "ticket_id": cr.ticket_id,
                "checkpoint_id": checkpoint_id,
                "denial_reason": decision.denial_reason,
                "status": cr.status.value,
            },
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
        """Rejects a CR. No credential is needed; the audit record is `rejected`,
        identity `unknown` (no default actor)."""
        cr = self.storage.get_cr(ticket_id)
        if cr is None:
            raise TicketNotFoundError(
                f"Change Request '{ticket_id}' not found.", details={"ticket_id": ticket_id}
            )

        clean_reason = self._clean(reason)
        if not clean_reason:
            raise InvalidInputError("Rejection reason cannot be empty.")

        if CRStatus.REJECTED not in CR_ALLOWED_TRANSITIONS[cr.status]:
            raise InvalidInputError(
                f"Cannot reject CR '{ticket_id}' from terminal status '{cr.status.value}'."
            )

        prev_status = cr.status
        cr.status = CRStatus.REJECTED
        cr.decision_reason = clean_reason
        record = build_audit_record(
            outcome="rejected", entry_point=entry_point, claimed_name=claimed_name, reason=clean_reason, now=now
        )
        write_cr_audit(cr, record, action="CR_REJECTED")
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
        actor: str = UNKNOWN_ACTOR,
    ) -> ChangeRequest:
        cr = self.storage.get_cr(ticket_id)
        if cr is None:
            raise TicketNotFoundError(
                f"Change Request '{ticket_id}' not found.", details={"ticket_id": ticket_id}
            )

        if CRStatus.APPLIED not in CR_ALLOWED_TRANSITIONS[cr.status]:
            raise InvalidInputError(
                f"Cannot apply CR '{ticket_id}' from status '{cr.status.value}'. CR must be APPROVED first."
            )

        self._enforce_cr_cross_locks(cr, action="apply")

        prev_status = cr.status
        resolved_version = spec_version.strip() if spec_version else None
        linked_session = (
            self.session_storage.get(cr.session_id) if (self.session_storage and cr.session_id) else None
        )
        if linked_session is not None:
            resolved_version = resolved_version or _bump_minor_version(linked_session.spec_version)

        cr.spec_version = resolved_version or "1.1"
        cr.status = CRStatus.APPLIED
        cr.record_history(actor, "CR_APPLIED", {"spec_version": cr.spec_version})
        # Save CR first so a CONCURRENT_MODIFICATION on the ticket never leaves the session mutated.
        self.storage.save(cr)

        self._sync_applied_cr_to_session(cr, linked_session, actor=actor)
        self._emit(
            EventType.TICKET_TRANSITIONED,
            cr,
            {
                "from_status": prev_status.value,
                "to_status": cr.status.value,
                "spec_version": cr.spec_version,
                "approval_channel": cr.approval_channel,
            },
        )
        return cr

    def _sync_applied_cr_to_session(
        self,
        cr: ChangeRequest,
        linked_session: Any,
        *,
        actor: str,
        max_retries: int = 2,
    ) -> None:
        """Updates the linked session's `spec_version` after CR persistence, retrying on revision conflict."""
        if linked_session is None or self.session_storage is None or not cr.session_id:
            return
        current = linked_session
        for attempt in range(max_retries + 1):
            current.spec_version = cr.spec_version
            current.log_action(
                actor,
                "CR_APPLIED",
                {"ticket_id": cr.ticket_id, "spec_version": cr.spec_version, "affected_task_ids": cr.affected_task_ids},
            )
            try:
                self.session_storage.save(current)
                return
            except ConcurrentModificationError:
                if attempt >= max_retries:
                    raise
                reloaded = self.session_storage.get(cr.session_id)
                if reloaded is None:
                    return
                current = reloaded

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
            raise InvalidInputError("Bug title cannot be empty.")
        if not clean_desc:
            raise InvalidInputError("Bug description cannot be empty.")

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
        if not isinstance(created, BugTicket):
            raise InternalStateError(
                "Ticket storage returned a different ticket type than the one requested",
                details={"requested": "BUG", "returned": type(created).__name__},
            )
        self._emit(EventType.TICKET_CREATED, created, {"status": created.status.value, "severity": created.severity.value})
        return created

    def triage_bug(
        self,
        ticket_id: str,
        *,
        severity: BugSeverity | None = None,
        root_cause: str = "",
        actor: str = UNKNOWN_ACTOR,
    ) -> BugTicket:
        bug = self.storage.get_bug(ticket_id)
        if bug is None:
            raise TicketNotFoundError(
                f"Bug Ticket '{ticket_id}' not found.", details={"ticket_id": ticket_id}
            )

        if BugStatus.TRIAGED not in BUG_ALLOWED_TRANSITIONS[bug.status]:
            raise InvalidInputError(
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
            raise TicketNotFoundError(
                f"Bug Ticket '{ticket_id}' not found.", details={"ticket_id": ticket_id}
            )

        if BugStatus.IN_PROGRESS not in BUG_ALLOWED_TRANSITIONS[bug.status]:
            raise InvalidInputError(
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
            raise TicketNotFoundError(
                f"Bug Ticket '{ticket_id}' not found.", details={"ticket_id": ticket_id}
            )

        clean_evidence = self._clean(evidence)
        if not clean_evidence:
            raise InvalidInputError("Verification evidence cannot be empty (L-04 anti-fake-close gate).")

        if BugStatus.VERIFIED not in BUG_ALLOWED_TRANSITIONS[bug.status]:
            raise InvalidInputError(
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

    def close_bug(self, ticket_id: str, *, actor: str = UNKNOWN_ACTOR) -> BugTicket:
        bug = self.storage.get_bug(ticket_id)
        if bug is None:
            raise TicketNotFoundError(
                f"Bug Ticket '{ticket_id}' not found.", details={"ticket_id": ticket_id}
            )

        if BugStatus.CLOSED not in BUG_ALLOWED_TRANSITIONS[bug.status]:
            raise InvalidInputError(
                f"Cannot close BUG '{ticket_id}' from status '{bug.status.value}'. Bug must be VERIFIED first."
            )

        if not [e for e in bug.evidence_refs if e.strip()]:
            raise InvalidInputError(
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
