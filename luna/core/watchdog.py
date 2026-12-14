"""Infrastructure Watchdog Timer to eliminate Orchestration Deadlock (H9 / A-02)."""

import asyncio
import concurrent.futures
import logging
import multiprocessing
import pickle
from collections.abc import Callable, Coroutine
from typing import Any, TypeVar

from luna.core.errors import (
    InternalError,
    InvalidInputError,
    LunaError,
    WatchdogSubprocessError,
    WatchdogTimeoutError,
)
from luna.core.ports.approver import ApproverUnavailableError, CredentialInvalidError
from luna.core.security.dlp import ZeroTrustDLP, sanitize_data

T = TypeVar("T")
logger = logging.getLogger(__name__)
_dlp = ZeroTrustDLP()
_EXTRA_LUNA_ERRORS: tuple[type[LunaError], ...] = (
    ApproverUnavailableError,
    CredentialInvalidError,
)

_KNOWN_BUILTIN_EXCS: dict[str, type[Exception]] = {
    "ValueError": ValueError,
    "TypeError": TypeError,
    "KeyError": KeyError,
    "IndexError": IndexError,
    "AttributeError": AttributeError,
    "ZeroDivisionError": ZeroDivisionError,
    "AssertionError": AssertionError,
    "RuntimeError": RuntimeError,
}


def _ipc_safe_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _ipc_safe_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_ipc_safe_value(v) for v in value]
    return str(value)


def _all_luna_error_classes_by_name() -> dict[str, type[LunaError]]:
    found: dict[str, type[LunaError]] = {cls.__name__: cls for cls in _EXTRA_LUNA_ERRORS}
    stack: list[type[LunaError]] = [LunaError]
    while stack:
        for sub in stack.pop().__subclasses__():
            if sub.__name__ not in found:
                found[sub.__name__] = sub
                stack.append(sub)
    return found


def _reconstruct_subprocess_error(outcome: tuple[Any, ...]) -> Exception:
    """Rebuilds a child-process exception with DLP sanitization so IPC never leaks secrets."""
    if outcome[0] == "luna_err":
        exc_name = str(outcome[1])
        safe_msg = _dlp.sanitize(str(outcome[2])).clean_text
        raw_details = outcome[3] if len(outcome) > 3 and isinstance(outcome[3], dict) else {}
        safe_details = sanitize_data(raw_details, _dlp)
        luna_cls = _all_luna_error_classes_by_name().get(exc_name)
        if luna_cls is WatchdogTimeoutError:
            ts = safe_details.get("timeout_seconds")
            timeout_val = float(ts) if isinstance(ts, (int, float)) and not isinstance(ts, bool) else None
            return WatchdogTimeoutError(safe_msg, timeout_seconds=timeout_val, details=safe_details)
        if luna_cls is not None:
            try:
                return luna_cls(safe_msg, details=safe_details)
            except TypeError:
                return InternalError(f"{exc_name}: {safe_msg}", details=safe_details)
        return InternalError(f"{exc_name}: {safe_msg}", details=safe_details)

    exc_name = str(outcome[1])
    safe_exc_msg = _dlp.sanitize(str(outcome[2])).clean_text
    exc_cls = _KNOWN_BUILTIN_EXCS.get(exc_name, RuntimeError)
    return exc_cls(safe_exc_msg if exc_cls is not RuntimeError else f"{exc_name}: {safe_exc_msg}")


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
    except LunaError as exc:
        safe_msg = _dlp.sanitize(exc.message).clean_text
        safe_details = sanitize_data(_ipc_safe_value(exc.details), _dlp)
        result_queue.put(("luna_err", type(exc).__name__, safe_msg, safe_details))
    except BaseException as exc:  # noqa: BLE001 — propagate error metadata cleanly across IPC
        safe_msg = _dlp.sanitize(str(exc)).clean_text
        result_queue.put(("err", type(exc).__name__, safe_msg))


class WatchdogTimer:
    """Guarantees that no subagent, tool, or blocking sync callable can freeze the harness.

    Fail-Closed Contract (H9):
    - Rejects `timeout <= 0` with `InvalidInputError` (a `ValueError`) unless `allow_disable=True` is explicitly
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
            raise InvalidInputError(
                f"WatchdogTimer fail-closed: timeout must be > 0 (got {default_timeout_seconds}). "
                "It can only be disabled with allow_disable=True in a unit test.",
                details={"field": "default_timeout_seconds", "value": default_timeout_seconds},
            )
        self.default_timeout_seconds = default_timeout_seconds
        self.allow_disable = allow_disable

    def _resolve_timeout(self, timeout_seconds: float | None) -> float:
        timeout = timeout_seconds if timeout_seconds is not None else self.default_timeout_seconds
        if timeout <= 0 and not self.allow_disable:
            raise InvalidInputError(
                f"WatchdogTimer fail-closed: timeout must be > 0 (got {timeout}). "
                "The Watchdog protection must not be silently disabled in production.",
                details={"field": "timeout_seconds", "value": timeout},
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
            safe_task = _dlp.sanitize(task_name).clean_text
            raise WatchdogTimeoutError(
                f"Task '{safe_task}' hung and was terminated by Watchdog infrastructure barrier.",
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
                safe_task = _dlp.sanitize(task_name).clean_text
                raise WatchdogTimeoutError(
                    f"Sync task '{safe_task}' hung and subprocess PID {proc.pid} was killed by Watchdog.",
                    timeout_seconds=timeout,
                )

            try:
                outcome = result_queue.get_nowait()
            except Exception as err:
                safe_task = _dlp.sanitize(task_name).clean_text
                raise WatchdogSubprocessError(
                    f"Sync task '{safe_task}' exited unexpectedly (exitcode={proc.exitcode}) without result.",
                    details={"task_name": safe_task, "exitcode": proc.exitcode},
                ) from err
            finally:
                result_queue.close()

            if outcome[0] == "ok":
                return outcome[1]

            raise _reconstruct_subprocess_error(outcome)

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
            safe_task = _dlp.sanitize(task_name).clean_text
            raise WatchdogTimeoutError(
                f"Sync closure '{safe_task}' exceeded Watchdog timeout ({timeout}s).",
                timeout_seconds=timeout,
            ) from err
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
