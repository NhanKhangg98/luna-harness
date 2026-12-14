"""Replay-protection nonce stores for Approval_Guard (BL-26 M3).

Consumes each approval credential's `nonce` once so a captured Presigned_Approval_Token cannot be
replayed before its expiry. Expired entries are pruned automatically on every write.
"""
from __future__ import annotations

import json
import threading
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from filelock import FileLock

from luna.core.errors import InternalStateError
from luna.core.persistence import _lock_path, _write_atomic_unlocked
from luna.core.ports.approver import parse_utc


def _as_utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _format_precise_utc(moment: datetime) -> str:
    """Preserves microsecond precision in UTC so sub-second expires_at cannot open a replay window."""
    return _as_utc(moment).astimezone(UTC).isoformat().replace("+00:00", "Z")


class NonceStore(ABC):
    """Port for single-use approval nonces."""

    @abstractmethod
    def consume(self, nonce: str, expires_at: datetime, *, now: datetime) -> bool:
        """Records `nonce` until `expires_at` and returns True; returns False if already used."""

    @abstractmethod
    def release(self, nonce: str) -> None:
        """Removes a previously consumed `nonce` when the state write failed before persisting."""


class InMemoryNonceStore(NonceStore):
    """Process-local thread-safe NonceStore (default for unit tests and in-memory guards)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: dict[str, datetime] = {}

    def consume(self, nonce: str, expires_at: datetime, *, now: datetime) -> bool:
        if not nonce or not nonce.strip():
            return False
        moment = _as_utc(now)
        expiry = _as_utc(expires_at)
        with self._lock:
            self._seen = {k: exp for k, exp in self._seen.items() if exp >= moment}
            if nonce in self._seen:
                return False
            self._seen[nonce] = expiry
            return True

    def release(self, nonce: str) -> None:
        if not nonce:
            return
        with self._lock:
            self._seen.pop(nonce, None)


class FileNonceStore(NonceStore):
    """Cross-process durable NonceStore backed by a locked JSON file (`.luna/used-nonces.json`).

    Fail-closed: a corrupt or unreadable existing nonce store raises InternalStateError instead of
    wiping the replay ledger.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _load_entries(self, moment: datetime) -> dict[str, datetime]:
        if self.path.is_symlink() and not self.path.exists():
            raise InternalStateError(
                "Approval nonce store is a broken symlink.",
                details={"path": str(self.path)},
            )
        try:
            raw_text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except (UnicodeDecodeError, OSError) as err:
            raise InternalStateError(
                f"Approval nonce store is unreadable ({type(err).__name__}).",
                details={"path": str(self.path)},
            ) from None
        try:
            data: Any = json.loads(raw_text)
        except json.JSONDecodeError as err:
            raise InternalStateError(
                f"Approval nonce store is not valid JSON (line {err.lineno}).",
                details={"path": str(self.path)},
            ) from None
        if not isinstance(data, dict) or not isinstance(data.get("nonces"), dict):
            raise InternalStateError(
                "Approval nonce store has an unexpected structure.",
                details={"path": str(self.path)},
            )
        active: dict[str, datetime] = {}
        for key, raw_exp in data["nonces"].items():
            if not isinstance(key, str) or not isinstance(raw_exp, str):
                raise InternalStateError(
                    "Approval nonce store contains an invalid entry.",
                    details={"path": str(self.path)},
                )
            try:
                exp = parse_utc(raw_exp)
            except ValueError as err:
                raise InternalStateError(
                    "Approval nonce store contains an invalid expiry timestamp.",
                    details={"path": str(self.path)},
                ) from err
            if exp >= moment:
                active[key] = exp
        return active

    def consume(self, nonce: str, expires_at: datetime, *, now: datetime) -> bool:
        if not nonce or not nonce.strip():
            return False
        moment = _as_utc(now)
        expiry = _as_utc(expires_at)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(_lock_path(self.path)), timeout=10.0):
            active = self._load_entries(moment)
            if nonce in active:
                return False
            active[nonce] = expiry
            payload = json.dumps(
                {"version": 1, "nonces": {k: _format_precise_utc(v) for k, v in sorted(active.items())}},
                indent=2,
            )
            _write_atomic_unlocked(self.path, payload)
            return True

    def release(self, nonce: str) -> None:
        if not nonce or not self.path.exists():
            return
        with FileLock(str(_lock_path(self.path)), timeout=10.0):
            active = self._load_entries(datetime.min.replace(tzinfo=UTC))
            if nonce not in active:
                return
            active.pop(nonce, None)
            payload = json.dumps(
                {"version": 1, "nonces": {k: _format_precise_utc(v) for k, v in sorted(active.items())}},
                indent=2,
            )
            _write_atomic_unlocked(self.path, payload)


__all__ = ["FileNonceStore", "InMemoryNonceStore", "NonceStore"]
