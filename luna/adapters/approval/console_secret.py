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
from typing import Protocol, TextIO

from luna.core.ports.approver import ApproverUnavailableError

DEFAULT_TIMEOUT_SECONDS = 120.0


class ConsoleDevice(Protocol):
    def write(self, text: str) -> None: ...

    def read_line(self, timeout: float) -> str | None:
        """Return the typed line, or None on timeout / interrupt.

        Devices may set `last_outcome` ("timeout" or "interrupted") and `chars_received`
        so the refusal message can say whether keystrokes reached the reader."""
        ...

    def close(self) -> None: ...


class _WindowsConsole:
    def __init__(self) -> None:
        self.last_outcome = ""
        self.chars_received = 0
        fd = os.open("CONIN$", os.O_RDWR)  # raises OSError when there is no console
        os.close(fd)
        self._out: TextIO | None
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
            if msvcrt.kbhit():  # type: ignore[attr-defined]  # win32-only: msvcrt
                ch = msvcrt.getwch()  # type: ignore[attr-defined]  # win32-only: msvcrt
                self.chars_received += 1
                if ch in ("\r", "\n"):
                    self.last_outcome = "read"
                    return "".join(chars)
                if ch == "\x03":
                    self.last_outcome = "interrupted"
                    return None
                if ch == "\x08":
                    if chars:
                        chars.pop()
                    continue
                chars.append(ch)
            else:
                time.sleep(0.05)
        self.last_outcome = "timeout"
        return None

    def close(self) -> None:
        if self._out is not None:
            self._out.close()


class _PosixTty:
    def __init__(self) -> None:
        self._fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)  # type: ignore[attr-defined]  # POSIX-only: termios, O_NOCTTY

    def write(self, text: str) -> None:
        os.write(self._fd, text.encode("utf-8"))

    def read_line(self, timeout: float) -> str | None:
        import select
        import termios

        old = termios.tcgetattr(self._fd)  # type: ignore[attr-defined]  # POSIX-only: termios, O_NOCTTY
        new = termios.tcgetattr(self._fd)  # type: ignore[attr-defined]  # POSIX-only: termios, O_NOCTTY
        new[3] &= ~termios.ECHO  # type: ignore[attr-defined]  # POSIX-only: termios, O_NOCTTY
        termios.tcsetattr(self._fd, termios.TCSAFLUSH, new)  # type: ignore[attr-defined]  # POSIX-only: termios, O_NOCTTY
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
            termios.tcsetattr(self._fd, termios.TCSAFLUSH, old)  # type: ignore[attr-defined]  # POSIX-only: termios, O_NOCTTY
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
            if getattr(device, "last_outcome", "") == "interrupted":
                raise ApproverUnavailableError("Passphrase prompt was interrupted (Ctrl+C).")
            received = getattr(device, "chars_received", None)
            detail = f" ({received} key(s) received, no Enter)" if received is not None else ""
            raise ApproverUnavailableError(
                f"Passphrase prompt timed out after {self.timeout_seconds:g}s{detail}."
            )
        return secret


__all__ = ["DEFAULT_TIMEOUT_SECONDS", "ConsoleDevice", "ConsoleSecretReader", "open_console_device"]
