"""Infrastructure Watchdog Timer to eliminate Orchestration Deadlock (H9 / A-02)."""

import asyncio
import concurrent.futures
import logging
import multiprocessing
import pickle
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

T = TypeVar("T")
logger = logging.getLogger(__name__)


class WatchdogTimeoutError(TimeoutError):
    """Raised when an operation exceeds the hard Watchdog timeout."""

    def __init__(self, message: str, timeout_seconds: float) -> None:
        super().__init__(f"[Watchdog Timeout ({timeout_seconds}s)] {message}")
        self.timeout_seconds = timeout_seconds


def _subprocess_target_worker(
    result_queue: Any,
    func: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> None:
    """Top-level worker for Windows-safe `spawn` multiprocessing execution."""
    try:
        value = func(*args, **kwargs)
        result_queue.put(("ok", value))
    except BaseException as exc:  # noqa: BLE001 — propagate error metadata cleanly across IPC
        result_queue.put(("err", type(exc).__name__, str(exc)))


class WatchdogTimer:
    """Guarantees that no subagent, tool, or blocking sync callable can freeze the harness.

    Fail-Closed Contract (H9):
    - Rejects `timeout <= 0` with `ValueError` unless `allow_disable=True` is explicitly
      opted into (for isolated unit tests only).
    - Supports both async coroutines (`run_with_timeout`) and blocking/CPU-bound sync
      callables (`run_sync_in_subprocess`) with hard OS `process.kill()` on timeout.
    """

    def __init__(
        self,
        default_timeout_seconds: float = 300.0,
        allow_disable: bool = False,
    ) -> None:
        if default_timeout_seconds <= 0 and not allow_disable:
            raise ValueError(
                f"WatchdogTimer fail-closed: timeout must be > 0 (got {default_timeout_seconds}). "
                "It can only be disabled with allow_disable=True in a unit test."
            )
        self.default_timeout_seconds = default_timeout_seconds
        self.allow_disable = allow_disable

    def _resolve_timeout(self, timeout_seconds: float | None) -> float:
        timeout = timeout_seconds if timeout_seconds is not None else self.default_timeout_seconds
        if timeout <= 0 and not self.allow_disable:
            raise ValueError(
                f"WatchdogTimer fail-closed: timeout must be > 0 (got {timeout}). "
                "The Watchdog protection must not be silently disabled in production."
            )
        return timeout

    async def run_with_timeout(
        self,
        coro: Coroutine[Any, Any, T],
        task_name: str = "Unknown Task",
        timeout_seconds: float | None = None,
    ) -> T:
        """Executes a coroutine wrapped in a hard timeout barrier."""
        timeout = self._resolve_timeout(timeout_seconds)
        if timeout <= 0 and self.allow_disable:
            return await coro
        try:
            return await asyncio.wait_for(coro, timeout=timeout)
        except TimeoutError as err:
            raise WatchdogTimeoutError(
                f"Task '{task_name}' hung and was terminated by Watchdog infrastructure barrier.",
                timeout_seconds=timeout,
            ) from err

    def run_sync_in_subprocess(
        self,
        func: Callable[..., T],
        *args: Any,
        task_name: str = "Sync Task",
        timeout_seconds: float | None = None,
        kwargs: dict[str, Any] | None = None,
    ) -> T:
        """Executes a blocking/CPU-bound callable in an isolated subprocess with hard OS kill.

        On Windows (`spawn`), top-level/module-level functions execute in an isolated OS process
        and are forcibly terminated via `process.kill()` if they hang (e.g. `while True: pass`).
        If `func` is a non-pickleable local closure/lambda, logs a clear warning and enforces a
        bounded thread timeout fallback.
        """
        timeout = self._resolve_timeout(timeout_seconds)
        call_kwargs = kwargs or {}

        if timeout <= 0 and self.allow_disable:
            return func(*args, **call_kwargs)

        can_pickle = True
        try:
            pickle.dumps((func, args, call_kwargs))
        except (pickle.PicklingError, TypeError, AttributeError):
            can_pickle = False

        if can_pickle:
            ctx = multiprocessing.get_context("spawn")
            result_queue = ctx.Queue(maxsize=1)
            proc = ctx.Process(
                target=_subprocess_target_worker,
                args=(result_queue, func, args, call_kwargs),
                daemon=True,
            )
            proc.start()
            proc.join(timeout=timeout)

            if proc.is_alive():
                proc.kill()
                proc.join(timeout=2.0)
                result_queue.close()
                raise WatchdogTimeoutError(
                    f"Sync task '{task_name}' hung and subprocess PID {proc.pid} was killed by Watchdog.",
                    timeout_seconds=timeout,
                )

            try:
                outcome = result_queue.get_nowait()
            except Exception as err:
                raise RuntimeError(
                    f"Sync task '{task_name}' exited unexpectedly (exitcode={proc.exitcode}) without result."
                ) from err
            finally:
                result_queue.close()

            if outcome[0] == "ok":
                return outcome[1]

            exc_name, exc_msg = outcome[1], outcome[2]
            known_exc_map: dict[str, type[Exception]] = {
                "ValueError": ValueError,
                "TypeError": TypeError,
                "KeyError": KeyError,
                "IndexError": IndexError,
                "AttributeError": AttributeError,
                "ZeroDivisionError": ZeroDivisionError,
                "AssertionError": AssertionError,
                "RuntimeError": RuntimeError,
            }
            exc_cls = known_exc_map.get(exc_name, RuntimeError)
            raise exc_cls(exc_msg if exc_cls is not RuntimeError else f"{exc_name}: {exc_msg}")

        # Fallback for unpickleable local closures/lambdas (cannot be spawned on Windows)
        logger.warning(
            "WatchdogTimer: callable '%s' is not pickleable on spawn; using bounded thread timeout fallback (%.2fs).",
            task_name,
            timeout,
        )
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = executor.submit(func, *args, **call_kwargs)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as err:
            executor.shutdown(wait=False, cancel_futures=True)
            raise WatchdogTimeoutError(
                f"Sync closure '{task_name}' exceeded Watchdog timeout ({timeout}s).",
                timeout_seconds=timeout,
            ) from err
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
