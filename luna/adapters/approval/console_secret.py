"""Reads a secret from the console device, never from `sys.stdin` (Requirement 2.15, D6).

Windows: `CONIN$` / `CONOUT$`. POSIX: `/dev/tty` with echo off.
One attempt per call, bounded by a timeout passed through the constructor
(AGENTS.md principle 2). No console or timeout raises ApproverUnavailableError.

Reading from the console is a hygiene rule (the passphrase never sits in a
script, the environment or shell history). It is not proof a human is present:
another process attached to the same console can inject keys (design V1).
"""
from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Protocol

from luna.core.ports.approver import ApproverUnavailableError

DEFAULT_TIMEOUT_SECONDS = 120.0


class ConsoleDevice(Protocol):
    def write(self, text: str) -> None: ...

    def read_line(self, timeout: float) -> str | None:
        """Return the typed line, or None on timeout / interrupt."""
        ...

    def close(self) -> None: ...


class _WindowsConsole:
    def __init__(self) -> None:
        fd = os.open("CONIN$", os.O_RDWR)  # raises OSError when there is no console
        os.close(fd)
        try:
            self._out = open("CONOUT$", "w", encoding="utf-8")  # noqa: SIM115
        except OSError:
            self._out = None

    def write(self, text: str) -> None:
        if self._out is not None:
            self._out.write(text)
            self._out.flush()

    def read_line(self, timeout: float) -> str | None:
        import msvcrt

        chars: list[str] = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\r", "\n"):
                    return "".join(chars)
                if ch == "\x03":
                    return None
                if ch == "\x08":
                    if chars:
                        chars.pop()
                    continue
                chars.append(ch)
            else:
                time.sleep(0.05)
        return None

    def close(self) -> None:
        if self._out is not None:
            self._out.close()


class _PosixTty:
    def __init__(self) -> None:
        self._fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)

    def write(self, text: str) -> None:
        os.write(self._fd, text.encode("utf-8"))

    def read_line(self, timeout: float) -> str | None:
        import select
        import termios

        old = termios.tcgetattr(self._fd)
        new = termios.tcgetattr(self._fd)
        new[3] &= ~termios.ECHO
        termios.tcsetattr(self._fd, termios.TCSAFLUSH, new)
        try:
            buf = b""
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                ready, _, _ = select.select([self._fd], [], [], remaining)
                if not ready:
                    return None
                chunk = os.read(self._fd, 1024)
                if not chunk:
                    return None
                buf += chunk
                if b"\n" in buf or b"\r" in buf:
                    line = buf.replace(b"\r", b"\n").split(b"\n", 1)[0]
                    return line.decode("utf-8", "replace")
        finally:
            termios.tcsetattr(self._fd, termios.TCSAFLUSH, old)
            os.write(self._fd, b"\n")

    def close(self) -> None:
        os.close(self._fd)


def open_console_device() -> ConsoleDevice:
    if os.name == "nt":
        return _WindowsConsole()
    return _PosixTty()


class ConsoleSecretReader:
    """Reads one secret line from the console device with a timeout."""

    def __init__(
        self,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        open_device: Callable[[], ConsoleDevice] = open_console_device,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0 (fail-closed).")
        self.timeout_seconds = float(timeout_seconds)
        self._open_device = open_device

    def read_secret(self, prompt: str) -> str:
        try:
            device = self._open_device()
        except OSError as exc:
            raise ApproverUnavailableError(
                "No console device available to read the passphrase (stdin is never used)."
            ) from exc
        try:
            device.write(prompt)
            secret = device.read_line(self.timeout_seconds)
        finally:
            device.close()
        if secret is None:
            raise ApproverUnavailableError(
                f"Passphrase prompt timed out after {self.timeout_seconds:g}s or was interrupted."
            )
        return secret


__all__ = ["DEFAULT_TIMEOUT_SECONDS", "ConsoleDevice", "ConsoleSecretReader", "open_console_device"]
