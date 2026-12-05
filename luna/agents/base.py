"""Base Specialized Agent Architecture.

Enforces execution isolation, watchdog wrapping, and typed event emissions.
"""

from abc import ABC, abstractmethod
from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from luna.core.errors import LLMProviderRequiredError
from luna.core.events import BaseEvent, EventBus, EventType
from luna.core.ports.llm import BaseLLMProvider
from luna.core.security.dlp import ZeroTrustDLP, sanitize_model
from luna.core.state import SessionState
from luna.core.watchdog import WatchdogTimer


class BaseAgent(ABC):
    """Abstract base agent providing isolated execution and lifecycle controls."""

    def __init__(
        self,
        name: str,
        role: str,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
        require_llm: bool = True,
    ) -> None:
        self.agent_id: str = f"{name}-{uuid4().hex[:6]}"
        self.name: str = name
        self.role: str = role
        if llm is None and require_llm:
            # No silent GeminiProvider() default (Requirement 18.6, D24): the entry point
            # (CLI, MCP) builds the provider and passes it in.
            raise LLMProviderRequiredError(
                f"{name} needs an LLM provider; build one at the entry point and pass llm=...",
                details={"component": name},
            )
        self.llm: BaseLLMProvider | None = llm
        self.event_bus: EventBus = event_bus or EventBus()
        self.watchdog: WatchdogTimer = watchdog or WatchdogTimer(default_timeout_seconds=300.0)

    @abstractmethod
    async def execute(self, payload: Any, session_id: str) -> Any:
        """Core specialized agent logic to be implemented by subclasses."""

    async def run_isolated(
        self,
        payload: Any,
        session_id: str,
        timeout_seconds: float | None = None,
    ) -> Any:
        """Executes the agent in an isolated async task context with hard watchdog supervision.

        Guarantees:
        - No prompt or memory contamination between agents.
        - Strict timeout barrier via WatchdogTimer (Infrastructure > Prompt).
        - Typed event stream lifecycle tracking.
        """
        # Publish Task Started
        start_event = BaseEvent(
            session_id=session_id,
            event_type=EventType.TASK_STARTED,
            payload={
                "agent_id": self.agent_id,
                "agent_name": self.name,
                "agent_role": self.role,
            },
        )
        await self.event_bus.publish(start_event)

        async def _isolated_task() -> Any:
            return await self.execute(payload, session_id)

        try:
            # Run in an isolated task under watchdog timeout
            result = await self.watchdog.run_with_timeout(
                _isolated_task(),
                task_name=f"{self.name}:{self.role}",
                timeout_seconds=timeout_seconds,
            )

            # Requirement 8.1 / 8.3 (D14): structured LLM output is DLP-filtered here, at the single
            # point every agent goes through, before any caller can write it into Session_State.
            if isinstance(result, BaseModel) and not isinstance(result, SessionState):
                result = sanitize_model(result)

            # Publish Task Completed
            completed_event = BaseEvent(
                session_id=session_id,
                event_type=EventType.TASK_COMPLETED,
                payload={
                    "agent_id": self.agent_id,
                    "agent_name": self.name,
                    "status": "success",
                },
            )
            await self.event_bus.publish(completed_event)
            return result

        except Exception as err:
            # Publish Task Failed with DLP-sanitized error text (never leak API keys or URL secrets)
            safe_error = ZeroTrustDLP().sanitize(str(err)).clean_text
            failed_event = BaseEvent(
                session_id=session_id,
                event_type=EventType.TASK_FAILED,
                payload={
                    "agent_id": self.agent_id,
                    "agent_name": self.name,
                    "error": safe_error,
                },
            )
            await self.event_bus.publish(failed_event)
            raise
