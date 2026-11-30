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


class BaseEvent(BaseModel):
    """Base class for all typed events in the harness."""
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    session_id: str
    event_type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)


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
    options: list[str] = Field(default_factory=lambda: ["Approve", "Revise", "Reject"])
    required_role: str = "Lead"


class EventBus:
    """Pub-Sub Event Bus supporting both sync and async handlers for headless ports & adapters."""

    def __init__(self) -> None:
        self._subscribers: list[Callable[[BaseEvent], Any]] = []
        self._history: list[BaseEvent] = []

    def subscribe(self, callback: Callable[[BaseEvent], Any]) -> None:
        """Register a sync or async event listener."""
        self._subscribers.append(callback)

    def publish_sync(self, event: BaseEvent) -> None:
        """Publish an event synchronously to listeners."""
        self._history.append(event)
        for subscriber in self._subscribers:
            try:
                res = subscriber(event)
                if asyncio.iscoroutine(res):
                    res.close()
            except (RuntimeError, TypeError, ValueError) as err:
                logger.debug("Sync subscriber error: %s", err)

    async def publish(self, event: BaseEvent) -> None:
        """Publish an event to all registered listeners."""
        self._history.append(event)
        tasks = []
        for subscriber in self._subscribers:
            try:
                res = subscriber(event)
                if asyncio.iscoroutine(res):
                    tasks.append(res)
            except (RuntimeError, TypeError, ValueError) as err:
                logger.debug("Async subscriber error: %s", err)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    @property
    def history(self) -> list[BaseEvent]:
        return list(self._history)
