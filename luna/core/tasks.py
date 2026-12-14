"""Deterministic PlanTask Execution Tracker for Luna Harness.

Addresses Pain Points:
- Q-06: Reporting "done" when a command exits instead of when acceptance criteria are verified.
- Q-09: Self-reporting false verification claims without attached evidence.
- C-02: Losing task progress state across sessions.
- M-01: Multi-agent coordination breakdown on dependent WBS tasks.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from pydantic import JsonValue

from luna.core.errors import (
    REASON_TASK_DEPENDENCIES_NOT_DONE,
    InvalidInputError,
    LinkedSessionNotFoundError,
    TaskNotFoundError,
    require_dependency,
)
from luna.core.events import UNKNOWN_ACTOR, BaseEvent, EventBus, EventType
from luna.core.persistence import SessionStorage
from luna.core.security.dlp import ZeroTrustDLP
from luna.core.session_models import JsonObject, TaskExecutionRecord, TaskStatus
from luna.core.state import PipelineStatus, SessionState, SessionTrustLevel
from luna.core.tickets import validate_ticket_id

TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{2,32}$")


def validate_task_id(task_id: str) -> str:
    """Strictly validates PlanTask identifiers (e.g. TASK-01, TASK-5A-01)."""
    if not task_id or not TASK_ID_PATTERN.match(task_id):
        raise InvalidInputError(
            f"Invalid task_id '{task_id}'. Only alphanumeric, '_', and '-' (2-32 chars) are allowed."
        )
    return task_id


def _as_list(value: JsonValue) -> list[JsonValue]:
    return value if isinstance(value, list) else []


def validate_task_dag(records: dict[str, TaskExecutionRecord]) -> None:
    """Validates that all dependencies exist and form a cycle-free DAG (fail-closed)."""
    for tid, rec in records.items():
        for dep in rec.dependencies:
            if dep == tid:
                raise InvalidInputError(f"Task '{tid}' cannot depend on itself.")
            if dep not in records:
                raise InvalidInputError(f"Task '{tid}' depends on unknown task_id '{dep}'.")

    # 3-color DFS cycle detection (0=unvisited, 1=visiting, 2=visited)
    state: dict[str, int] = {tid: 0 for tid in records}
    stack: list[str] = []

    def _dfs(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for dep in records[node].dependencies:
            if state[dep] == 1:
                cycle_start = stack.index(dep)
                cycle_path = " -> ".join(stack[cycle_start:] + [dep])
                raise InvalidInputError(f"Circular task dependency detected: {cycle_path}")
            if state[dep] == 0:
                _dfs(dep)
        stack.pop()
        state[node] = 2

    for tid in records:
        if state[tid] == 0:
            _dfs(tid)


class TaskTracker:
    """Headless deterministic tracker enforcing DAG order and evidence-gated completion."""

    def __init__(
        self,
        session_storage: SessionStorage | None = None,
        event_bus: EventBus | None = None,
        dlp: ZeroTrustDLP | None = None,
    ) -> None:
        self._session_storage = session_storage
        self.event_bus = event_bus or EventBus()
        self.dlp = dlp or ZeroTrustDLP()

    @property
    def session_storage(self) -> SessionStorage:
        return require_dependency(self._session_storage, component="TaskTracker", name="session_storage")

    @session_storage.setter
    def session_storage(self, value: SessionStorage | None) -> None:
        self._session_storage = value

    def _clean(self, value: str) -> str:
        return self.dlp.sanitize(value).clean_text.strip()

    def _load_session(self, session_id: str) -> SessionState:
        session = self.session_storage.get(session_id)
        if session is None:
            raise LinkedSessionNotFoundError(
                f"Fail-Closed: Session '{session_id}' does not exist.", details={"session_id": session_id, "kind": "session"}
            )
        return session

    @staticmethod
    def _load_records(session: SessionState) -> dict[str, TaskExecutionRecord]:
        records: dict[str, TaskExecutionRecord] = {}
        for tid, stored in session.task_executions.items():
            rec = stored.model_copy(deep=True)  # callers edit the copy; the session changes only in _persist
            records[rec.task_id or tid] = rec
        return records

    def _persist(
        self,
        session: SessionState,
        records: dict[str, TaskExecutionRecord],
        *,
        actor: str,
        action: str,
        details: dict[str, Any],
    ) -> None:
        session.task_executions = dict(records)
        session.log_action(actor, action, details)
        self.session_storage.save(session)

        event = BaseEvent(
            session_id=session.session_id,
            event_type=EventType.TASK_TRACKER_UPDATED,
            payload={"action": action, **details},
        )
        self.event_bus.publish_sync(event)
        self.session_storage.append_event(session.session_id, event)

    def init_from_plan(
        self,
        session_id: str,
        *,
        overwrite: bool = False,
        actor: str = UNKNOWN_ACTOR,
    ) -> list[TaskExecutionRecord]:
        """Initializes tracked tasks from session.artifacts['planning_spec']['tasks_breakdown']."""
        session = self._load_session(session_id)

        # Fail-Closed Gate Guard (CR-002): block task decomposition on unverified/pending/failed sessions
        if session.trust_level == SessionTrustLevel.SELF_EVALUATED:
            raise InvalidInputError(
                f"Fail-Closed (Gate Guard): Session '{session_id}' is SELF_EVALUATED (unverified). "
                "Confirm via `luna approve` or run independent Blind Reviewer before initializing PlanTasks."
            )
        if session.status == PipelineStatus.HITL_PENDING:
            raise InvalidInputError(
                f"Fail-Closed (Gate Guard): Session '{session_id}' is HITL_PENDING. "
                "Wait for Owner approval before decomposing PlanTasks."
            )
        if session.status in (PipelineStatus.FAILED, PipelineStatus.CANCELLED, PipelineStatus.SUPERSEDED):
            raise InvalidInputError(
                f"Fail-Closed (Gate Guard): Cannot initialize PlanTasks for session '{session_id}' "
                f"in terminal status '{session.status.value}'."
            )

        if session.task_executions and not overwrite:
            raise InvalidInputError(
                f"Session '{session_id}' already has {len(session.task_executions)} tracked task(s). "
                "Pass overwrite=True to re-initialize."
            )

        planning_spec = session.artifacts.planning_spec or {}
        raw_breakdown = planning_spec.get("tasks_breakdown") or []
        tasks_breakdown: list[JsonObject] = []
        for raw_item in raw_breakdown if isinstance(raw_breakdown, list) else []:
            if not isinstance(raw_item, dict):
                raise InvalidInputError(f"Fail-Closed: Session '{session_id}' has a malformed planning_spec.tasks_breakdown entry.")
            tasks_breakdown.append(raw_item)
        if not tasks_breakdown:
            raise InvalidInputError(
                f"Fail-Closed: Session '{session_id}' has no planning_spec.tasks_breakdown to initialize."
            )

        records: dict[str, TaskExecutionRecord] = {}
        for item in tasks_breakdown:
            tid = validate_task_id(str(item.get("task_id", "")).strip())
            if tid in records:
                raise InvalidInputError(f"Duplicate task_id '{tid}' in planning_spec.")
            title = self._clean(str(item.get("title", "")))
            if not title:
                raise InvalidInputError(f"Task '{tid}' has an empty title.")
            layer = self._clean(str(item.get("layer", "core"))) or "core"
            deps = [validate_task_id(str(d).strip()) for d in _as_list(item.get("dependencies")) if str(d).strip()]
            acs = [self._clean(str(ac)) for ac in _as_list(item.get("acceptance_criteria")) if str(ac).strip()]
            records[tid] = TaskExecutionRecord(
                task_id=tid,
                title=title,
                layer=layer,
                dependencies=deps,
                acceptance_criteria=acs,
            )

        validate_task_dag(records)
        self._persist(
            session,
            records,
            actor=actor,
            action="TASKS_INITIALIZED_FROM_PLAN",
            details={"count": len(records), "task_ids": list(records.keys())},
        )
        return list(records.values())

    def add_task(
        self,
        session_id: str,
        task_id: str,
        title: str,
        layer: str = "core",
        *,
        dependencies: list[str] | None = None,
        acceptance_criteria: list[str] | None = None,
        actor: str = UNKNOWN_ACTOR,
    ) -> TaskExecutionRecord:
        """Adds a single tracked task to a session and validates the DAG."""
        session = self._load_session(session_id)
        records = self._load_records(session)

        clean_tid = validate_task_id(task_id.strip())
        if clean_tid in records:
            raise InvalidInputError(f"Task '{clean_tid}' already exists in session '{session_id}'.")

        clean_title = self._clean(title)
        if not clean_title:
            raise InvalidInputError("Task title cannot be empty.")

        clean_layer = self._clean(layer) or "core"
        clean_deps = [validate_task_id(d.strip()) for d in (dependencies or []) if d.strip()]
        clean_acs = [self._clean(ac) for ac in (acceptance_criteria or []) if ac.strip()]

        record = TaskExecutionRecord(
            task_id=clean_tid,
            title=clean_title,
            layer=clean_layer,
            dependencies=clean_deps,
            acceptance_criteria=clean_acs,
        )
        records[clean_tid] = record
        validate_task_dag(records)

        self._persist(
            session,
            records,
            actor=actor,
            action="TASK_ADDED",
            details={"task_id": clean_tid, "dependencies": clean_deps},
        )
        return record

    def list_tasks(
        self,
        session_id: str,
        *,
        status: TaskStatus | None = None,
    ) -> list[TaskExecutionRecord]:
        session = self._load_session(session_id)
        records = list(self._load_records(session).values())
        if status is not None:
            records = [r for r in records if r.status == status]
        return records

    def summary(self, session_id: str) -> dict[str, Any]:
        tasks = self.list_tasks(session_id)
        counts = {s.value: 0 for s in TaskStatus}
        for t in tasks:
            counts[t.status.value] += 1
        total = len(tasks)
        done = counts[TaskStatus.DONE.value]
        pct = round((done / total) * 100.0, 1) if total > 0 else 0.0
        return {
            "session_id": session_id,
            "total": total,
            "done": done,
            "in_progress": counts[TaskStatus.IN_PROGRESS.value],
            "blocked": counts[TaskStatus.BLOCKED.value],
            "pending": counts[TaskStatus.PENDING.value],
            "completion_percent": pct,
            "tasks": [t.model_dump(mode="json") for t in tasks],
        }

    @staticmethod
    def _unsatisfied_dependencies(
        record: TaskExecutionRecord,
        records: dict[str, TaskExecutionRecord],
    ) -> list[str]:
        unsatisfied: list[str] = []
        for dep_id in record.dependencies:
            dep = records.get(dep_id)
            if dep is None or dep.status != TaskStatus.DONE:
                unsatisfied.append(dep_id)
        return unsatisfied

    def start_task(
        self,
        session_id: str,
        task_id: str,
        *,
        owner: str = "",
        actor: str = "Dev",
    ) -> TaskExecutionRecord:
        session = self._load_session(session_id)
        records = self._load_records(session)
        clean_tid = validate_task_id(task_id.strip())
        record = records.get(clean_tid)
        if record is None:
            raise TaskNotFoundError(
                f"Task '{clean_tid}' not found in session '{session_id}'.",
                details={"task_id": clean_tid, "session_id": session_id},
            )

        if record.status == TaskStatus.DONE:
            raise InvalidInputError(f"Task '{clean_tid}' is already DONE and cannot be restarted.")

        unsatisfied = self._unsatisfied_dependencies(record, records)
        if unsatisfied:
            raise InvalidInputError(
                f"Cannot start task '{clean_tid}': unfinished dependencies [{', '.join(unsatisfied)}]."
            )

        now = datetime.now(UTC)
        record.status = TaskStatus.IN_PROGRESS
        if record.started_at is None:
            record.started_at = now
        if owner.strip():
            record.owner = self._clean(owner)
        record.blocked_reason = ""
        record.updated_at = now

        self._persist(
            session,
            records,
            actor=actor,
            action="TASK_STARTED",
            details={"task_id": clean_tid, "owner": record.owner},
        )
        return record

    def complete_task(
        self,
        session_id: str,
        task_id: str,
        evidence: str,
        *,
        actor: str = "Dev",
    ) -> TaskExecutionRecord:
        """Marks a task DONE only if dependencies are DONE and non-empty evidence is attached."""
        session = self._load_session(session_id)
        records = self._load_records(session)
        clean_tid = validate_task_id(task_id.strip())
        record = records.get(clean_tid)
        if record is None:
            raise TaskNotFoundError(
                f"Task '{clean_tid}' not found in session '{session_id}'.",
                details={"task_id": clean_tid, "session_id": session_id},
            )

        if record.status == TaskStatus.DONE:
            raise InvalidInputError(f"Task '{clean_tid}' is already DONE.")

        if record.status == TaskStatus.BLOCKED:
            raise InvalidInputError(
                f"Task '{clean_tid}' is currently BLOCKED ({record.blocked_reason or 'no reason'}). "
                "Unblock it via `luna task start` before completing."
            )

        clean_evidence = self._clean(evidence)
        if not clean_evidence:
            raise InvalidInputError(
                "Fail-Closed (Q-06/Q-09): Verification evidence (`--evidence`) is required to mark a task DONE."
            )

        unsatisfied = self._unsatisfied_dependencies(record, records)
        if unsatisfied:
            raise InvalidInputError(
                f"Fail-Closed: Cannot complete task '{clean_tid}' while dependencies "
                f"[{', '.join(unsatisfied)}] are not DONE.",
                details={
                    "reason": REASON_TASK_DEPENDENCIES_NOT_DONE,
                    "task_id": clean_tid,
                    "unsatisfied": list(unsatisfied),
                },
            )

        now = datetime.now(UTC)
        if record.started_at is None:
            record.started_at = now
        record.status = TaskStatus.DONE
        record.evidence_refs.append(clean_evidence)
        record.completed_at = now
        record.updated_at = now

        self._persist(
            session,
            records,
            actor=actor,
            action="TASK_COMPLETED",
            details={"task_id": clean_tid, "evidence": clean_evidence},
        )
        return record

    def block_task(
        self,
        session_id: str,
        task_id: str,
        reason: str,
        *,
        ticket_id: str | None = None,
        actor: str = "Dev",
    ) -> TaskExecutionRecord:
        session = self._load_session(session_id)
        records = self._load_records(session)
        clean_tid = validate_task_id(task_id.strip())
        record = records.get(clean_tid)
        if record is None:
            raise TaskNotFoundError(
                f"Task '{clean_tid}' not found in session '{session_id}'.",
                details={"task_id": clean_tid, "session_id": session_id},
            )

        if record.status == TaskStatus.DONE:
            raise InvalidInputError(f"Task '{clean_tid}' is already DONE and cannot be blocked.")

        clean_reason = self._clean(reason)
        if not clean_reason:
            raise InvalidInputError("Block reason (`--reason`) cannot be empty.")

        clean_ticket: str | None = None
        if ticket_id:
            clean_ticket = validate_ticket_id(ticket_id.strip())
            if clean_ticket not in record.linked_ticket_ids:
                record.linked_ticket_ids.append(clean_ticket)

        record.status = TaskStatus.BLOCKED
        record.blocked_reason = clean_reason
        record.updated_at = datetime.now(UTC)

        self._persist(
            session,
            records,
            actor=actor,
            action="TASK_BLOCKED",
            details={"task_id": clean_tid, "reason": clean_reason, "ticket_id": clean_ticket},
        )
        return record
