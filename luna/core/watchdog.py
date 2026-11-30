"""Infrastructure Watchdog Timer to eliminate Orchestration Deadlock."""

import asyncio
from typing import Any, Coroutine, Optional, TypeVar

T = TypeVar("T")


class WatchdogTimeoutError(TimeoutError):
    """Raised when an operation exceeds the hard Watchdog timeout."""
    def __init__(self, message: str, timeout_seconds: float) -> None:
        super().__init__(f"[Watchdog Timeout ({timeout_seconds}s)] {message}")
        self.timeout_seconds = timeout_seconds


class WatchdogTimer:
    """Guarantees that no subagent, tool, or subprocess can freeze the harness indefinitely."""

    def __init__(self, default_timeout_seconds: float = 300.0) -> None:
        self.default_timeout_seconds = default_timeout_seconds

    async def run_with_timeout(
        self,
        coro: Coroutine[Any, Any, T],
        task_name: str = "Unknown Task",
        timeout_seconds: Optional[float] = None,
    ) -> T:
        """Executes a coroutine wrapped in a hard timeout barrier."""
        timeout = timeout_seconds or self.default_timeout_seconds
        try:
            return await asyncio.wait_for(coro, timeout=timeout)
        except asyncio.TimeoutError as err:
            raise WatchdogTimeoutError(
                f"Task '{task_name}' hung and was terminated by Watchdog infrastructure barrier.",
                timeout_seconds=timeout,
            ) from err
