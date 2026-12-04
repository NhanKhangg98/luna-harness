"""Console secret reader: console device only, timeout, one attempt (2.14, 2.15)."""
from __future__ import annotations

import sys
import time

import pytest

from luna.adapters.approval.console_secret import ConsoleSecretReader
from luna.core.ports.approver import ApproverUnavailableError


class _ExplodingStdin:
    def __getattr__(self, name: str):
        raise AssertionError(f"sys.stdin.{name} must never be used")


class _FakeDevice:
    def __init__(self, line: str | None, *, delay: float = 0.0) -> None:
        self.line = line
        self.delay = delay
        self.written: list[str] = []
        self.reads = 0
        self.closed = False

    def write(self, text: str) -> None:
        self.written.append(text)

    def read_line(self, timeout: float) -> str | None:
        self.reads += 1
        if self.line is None:
            time.sleep(min(timeout, 0.2))
            return None
        return self.line

    def close(self) -> None:
        self.closed = True


def test_never_reads_sys_stdin(monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", _ExplodingStdin())
    device = _FakeDevice("correct horse battery staple")
    reader = ConsoleSecretReader(timeout_seconds=5, open_device=lambda: device)
    assert reader.read_secret("Passphrase: ") == "correct horse battery staple"
    assert device.written == ["Passphrase: "]
    assert device.reads == 1
    assert device.closed


def test_no_console_device_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", _ExplodingStdin())

    def _no_console():
        raise OSError("no console")

    reader = ConsoleSecretReader(timeout_seconds=5, open_device=_no_console)
    with pytest.raises(ApproverUnavailableError) as exc:
        reader.read_secret("Passphrase: ")
    assert exc.value.code == "APPROVER_UNAVAILABLE"


def test_prompt_times_out_and_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(sys, "stdin", _ExplodingStdin())
    device = _FakeDevice(None)
    reader = ConsoleSecretReader(timeout_seconds=0.1, open_device=lambda: device)
    start = time.monotonic()
    with pytest.raises(ApproverUnavailableError):
        reader.read_secret("Passphrase: ")
    assert time.monotonic() - start < 2
    assert device.reads == 1  # one attempt per call
    assert device.closed


def test_default_timeout_is_120_seconds_and_must_be_positive() -> None:
    assert ConsoleSecretReader().timeout_seconds == 120.0
    with pytest.raises(ValueError):
        ConsoleSecretReader(timeout_seconds=0)


def test_timeout_message_reports_keys_received_and_interrupt_is_distinct() -> None:
    timed_out = _FakeDevice(None)
    timed_out.last_outcome, timed_out.chars_received = "timeout", 7
    with pytest.raises(ApproverUnavailableError, match=r"timed out after 0\.1s \(7 key\(s\) received, no Enter\)"):
        ConsoleSecretReader(timeout_seconds=0.1, open_device=lambda: timed_out).read_secret("P: ")
    interrupted = _FakeDevice(None)
    interrupted.last_outcome = "interrupted"
    with pytest.raises(ApproverUnavailableError, match="interrupted"):
        ConsoleSecretReader(timeout_seconds=0.1, open_device=lambda: interrupted).read_secret("P: ")
