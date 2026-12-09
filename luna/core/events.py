"""Typed Event Bus & Event definitions for Luna Harness."""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

#: What an event says about a person or role nobody named (BL-04). Same text as `approval_audit.UNKNOWN_IDENTITY`
#: (a test keeps them equal); defined here because the audit module imports this one.
UNKNOWN_ACTOR = "unknown"

#: The role the HITL request events of a session checkpoint and of a Type-1 CR have always named. BL-04 only moved
#: it from a model default to the two places that emit it; whether it should read "Owner or Lead", as the MCP
#: denial does, is a separate question.
HITL_REQUIRED_ROLE = "Lead"


class EventType(str, Enum):
    TASK_STARTED = "task_started"
    PHASE_STARTED = "phase_started"
    PHASE_COMPLETED = "phase_completed"
    GATE_EVALUATED = "gate_evaluated"
    HITL_REQUESTED = "hitl_requested"
    HITL_RESOLVED = "hitl_resolved"
    TASK_COMPLETED = "task_completed"
    TASK_FAILED = "task_failed"
    TELEMETRY_RECORDED = "telemetry_recorded"
    TASK_TRACKER_UPDATED = "task_tracker_updated"
    TICKET_CREATED = "ticket_created"
    TICKET_TRANSITIONED = "ticket_transitioned"
    MCP_TOOL_INVOKED = "mcp_tool_invoked"
    KB_UNIT_UPSERTED = "kb_unit_upserted"
    KB_PROPOSAL_CREATED = "kb_proposal_created"
    KB_DRIFT_DETECTED = "kb_drift_detected"
    APPROVAL_DENIED = "approval_denied"
    SESSION_STATE_CHANGED = "session_state_changed"
    KB_QUERY_FAILED = "kb_query_failed"


class BaseEvent(BaseModel):
    """Base class for all typed events in the harness."""
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    session_id: str
    event_type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
    # `cli` or `mcp`; stamped by SessionStorage.append_event (Requirement 11.4). Legacy lines: absent.
    entry_point: str = ""


class GateEvaluatedEvent(BaseEvent):
    """Event fired whenever a Quality Gate is evaluated."""
    event_type: EventType = EventType.GATE_EVALUATED
    gate_name: str
    passed: bool
    score: float
    threshold: float
    summary: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class HITLRequestedEvent(BaseEvent):
    """Event fired when human review/approval is required to proceed."""
    event_type: EventType = EventType.HITL_REQUESTED
    checkpoint_id: str
    title: str
    description: str
    options: list[str] = Field(default_factory=lambda: ["approve", "edit", "feedback", "reject"])
    # BL-04: no default role. A caller that forgets to say who must decide shows up as "unknown" in the log.
    required_role: str = UNKNOWN_ACTOR


class HITLResolvedEvent(BaseEvent):
    """Event fired when a human operator resolves a pending HITL checkpoint."""
    event_type: EventType = EventType.HITL_RESOLVED
    checkpoint_id: str
    action: str  # approve | edit | feedback | reject
    # BL-04: no default name. Who decided is what the approval audit proved, or "unknown".
    actor: str = UNKNOWN_ACTOR
    reason: str = ""
    feedback_text: str = ""


class TelemetryRecordedEvent(BaseEvent):
    """Event fired whenever an LLM provider reports token usage and latency telemetry (M-04)."""
    event_type: EventType = EventType.TELEMETRY_RECORDED
    provider: str
    model: str
    prompt_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0


class EventBus:
    """Pub-Sub Event Bus supporting both sync and async handlers for headless ports & adapters."""

    def __init__(self, max_history: int = 1000) -> None:
        self._subscribers: list[Callable[[BaseEvent], Any]] = []
        self._sinks: list[Callable[[BaseEvent], None]] = []
        self._history: list[BaseEvent] = []
        self._max_history = max_history
        # Strong references to scheduled async subscribers: the event loop only keeps weak ones,
        # so an unreferenced task can be garbage-collected before it runs (RUF006, D21).
        self._pending_tasks: set[asyncio.Task[Any]] = set()

    def subscribe(self, callback: Callable[[BaseEvent], Any]) -> None:
        """Register a sync or async event listener."""
        self._subscribers.append(callback)

    def add_sink(self, sink: Callable[[BaseEvent], None]) -> None:
        """Register a mandatory synchronous sink (e.g. the Event_Log writer, D17).

        Unlike subscribers, a sink's exception is not swallowed: it propagates to the publisher.
        Sinks run before subscribers.
        """
        self._sinks.append(sink)

    def _run_sinks(self, event: BaseEvent) -> None:
        for sink in self._sinks:
            sink(event)

    def _record(self, event: BaseEvent) -> None:
        self._history.append(event)
        if self._max_history > 0 and len(self._history) > self._max_history:
            del self._history[: len(self._history) - self._max_history]

    @staticmethod
    def _subscriber_name(subscriber: Callable[[BaseEvent], Any]) -> str:
        return getattr(subscriber, "__qualname__", None) or getattr(subscriber, "__name__", None) or repr(subscriber)

    def _track_task(self, task: asyncio.Task[Any], event: BaseEvent, subscriber_name: str) -> None:
        """Keeps `task` referenced until it finishes, and logs its failure with the event type and subscriber."""
        self._pending_tasks.add(task)

        def _done(finished: asyncio.Task[Any]) -> None:
            self._pending_tasks.discard(finished)
            if finished.cancelled():
                return
            error = finished.exception()
            if error is not None:
                logger.warning(
                    "Async subscriber %s failed on event %s: %r", subscriber_name, event.event_type.value, error
                )

        task.add_done_callback(_done)

    def publish_sync(self, event: BaseEvent) -> None:
        """Publish an event synchronously to listeners."""
        self._record(event)
        self._run_sinks(event)
        for subscriber in self._subscribers:
            try:
                res = subscriber(event)
                if asyncio.iscoroutine(res):
                    try:
                        loop = asyncio.get_running_loop()
                        self._track_task(loop.create_task(res), event, self._subscriber_name(subscriber))
                    except RuntimeError:
                        res.close()
                        logger.warning(
                            "EventBus.publish_sync skipped async subscriber %s (no running event loop)",
                            getattr(subscriber, "__name__", repr(subscriber)),
                        )
            except Exception as err:  # noqa: BLE001 — isolate faulty subscribers from crashing pipeline
                logger.warning("Sync subscriber error: %s", err)

    async def publish(self, event: BaseEvent) -> None:
        """Publish an event to all registered listeners."""
        self._record(event)
        self._run_sinks(event)
        pending: list[tuple[str, Any]] = []
        for subscriber in self._subscribers:
            try:
                res = subscriber(event)
                if asyncio.iscoroutine(res):
                    pending.append((self._subscriber_name(subscriber), res))
            except Exception as err:  # noqa: BLE001 — isolate faulty subscribers from crashing pipeline
                logger.warning("Async subscriber error: %s", err)
        if pending:
            outcomes = await asyncio.gather(*(coro for _, coro in pending), return_exceptions=True)
            for (name, _), outcome in zip(pending, outcomes, strict=True):
                if isinstance(outcome, Exception):
                    logger.warning(
                        "Async subscriber %s failed on event %s: %r", name, event.event_type.value, outcome
                    )

    @property
    def history(self) -> list[BaseEvent]:
        return list(self._history)
