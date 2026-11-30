"""Typed Event Bus & Event definitions for Luna Harness."""

import asyncio
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable, Coroutine, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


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
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    session_id: str
    event_type: EventType
    payload: Dict[str, Any] = Field(default_factory=dict)


class GateEvaluatedEvent(BaseEvent):
    """Event fired whenever a Quality Gate is evaluated."""
    event_type: EventType = EventType.GATE_EVALUATED
    gate_name: str
    passed: bool
    score: float
    threshold: float
    summary: str
    evidence: Dict[str, Any] = Field(default_factory=dict)


class HITLRequestedEvent(BaseEvent):
    """Event fired when human review/approval is required to proceed."""
    event_type: EventType = EventType.HITL_REQUESTED
    checkpoint_id: str
    title: str
    description: str
    options: List[str] = Field(default_factory=lambda: ["Approve", "Revise", "Reject"])
    required_role: str = "Lead"


class EventBus:
    """Async Pub-Sub Event Bus enabling headless ports & adapters."""

    def __init__(self) -> None:
        self._subscribers: List[Callable[[BaseEvent], Coroutine[Any, Any, None]]] = []
        self._history: List[BaseEvent] = []

    def subscribe(self, callback: Callable[[BaseEvent], Coroutine[Any, Any, None]]) -> None:
        """Register an async event listener."""
        self._subscribers.append(callback)

    async def publish(self, event: BaseEvent) -> None:
        """Publish an event to all registered listeners."""
        self._history.append(event)
        tasks = [subscriber(event) for subscriber in self._subscribers]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    @property
    def history(self) -> List[BaseEvent]:
        return list(self._history)
