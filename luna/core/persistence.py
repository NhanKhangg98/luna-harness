"""Session and Audit Trace Persistence for Luna Harness.

Addresses Pain Point:
- C-02: Mất ngữ cảnh giữa các phiên, phải giải thích lại.
Architectural Layer:
- Layer 1: Control Plane State Persistence.
"""

import json
import logging
import os
import re
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from filelock import FileLock
from pydantic import ValidationError

from luna.core.errors import (
    ConcurrentModificationError,
    EventLogWriteError,
    InvalidSessionIdError,
    SessionNotFoundError,
    SessionSchemaInvalidError,
)
from luna.core.events import BaseEvent, EventBus, EventType
from luna.core.security.dlp import sanitize_data
from luna.core.session_migrations import (
    CURRENT_SCHEMA_VERSION,
    SessionMigrationError,
    migrate_session_data,
    schema_version_of,
)
from luna.core.state import SessionState

SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

logger = logging.getLogger(__name__)


def _lock_path(path: Path) -> Path:
    return path.parent / f".{path.name}.lock"


_REPLACE_ATTEMPTS = 50
_REPLACE_BACKOFF_SECONDS = 0.02


def _replace_with_retry(src: Path, dst: Path) -> None:
    """On Windows `os.replace` fails with PermissionError while another process has `dst` open
    for reading (readers do not take the lock). Retry for at most ~1 s, then give up."""
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_BACKOFF_SECONDS)


def _write_atomic_unlocked(path: Path, content: str) -> None:
    """Temp file + fsync + os.replace. The caller holds the lock of `path`."""
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        _replace_with_retry(tmp_path, path)
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def atomic_write_text(path: Path, content: str, *, lock_timeout: float = 10.0) -> None:
    """Atomically writes UTF-8 text to disk under an inter-process file lock (M-03).

    Prevents partial/corrupted JSON files when CLI and MCP or multiple agents write concurrently.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(_lock_path(path)), timeout=lock_timeout):
        _write_atomic_unlocked(path, content)


def _validate_disk_snapshot(session_id: str, data: dict[str, Any]) -> None:
    """Rejects corrupt or incompatible JSON objects on disk before `save()` can overwrite them (BL-26 M5)."""
    stored_id = data.get("session_id")
    if not isinstance(stored_id, str) or not stored_id.strip():
        raise _schema_invalid(
            session_id, "session_id", [{"field": "session_id", "type": "missing_or_invalid"}], "missing session_id"
        )
    if stored_id != session_id:
        raise _schema_invalid(
            session_id,
            "session_id",
            [{"field": "session_id", "type": "id_mismatch"}],
            f"mismatched session_id '{stored_id}'",
        )
    if "revision" in data:
        rev = data["revision"]
        if isinstance(rev, bool) or not isinstance(rev, int) or rev < 0:
            raise _schema_invalid(
                session_id,
                "revision",
                [{"field": "revision", "type": "int_type"}],
                f"invalid revision {repr(rev)[:40]}",
            )
    try:
        version = schema_version_of(data)
    except SessionMigrationError as err:
        field = str(err.details.get("field", "schema_version"))
        raise _schema_invalid(session_id, field, [{"field": field, "type": "migration_failed"}], str(err)) from None
    if version > CURRENT_SCHEMA_VERSION:
        raise _schema_invalid(
            session_id,
            "schema_version",
            [{"field": "schema_version", "type": "version_unsupported"}],
            f"schema_version {version} is newer than this Luna ({CURRENT_SCHEMA_VERSION})",
        )


def _read_disk_snapshot(path: Path, session_id: str) -> dict[str, Any] | None:
    """Raw JSON dict of an existing session file, or `None` when no file exists yet.

    An existing file that cannot be read as a valid session JSON object raises SessionSchemaInvalidError
    (BL-26 M5) so a brand-new revision-0 SessionState never silently overwrites a corrupt/newer file.
    """
    if path.is_symlink() and not path.exists():
        raise _schema_invalid(session_id, "$", [{"field": "$", "type": "broken_symlink"}], "broken symlink")
    try:
        raw_text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        raise _schema_invalid(session_id, "$", [{"field": "$", "type": "utf8_invalid"}], "not UTF-8 text") from None
    except OSError as err:
        raise _schema_invalid(
            session_id, "$", [{"field": "$", "type": "io_error"}], f"unreadable ({type(err).__name__})"
        ) from None
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as err:
        raise _schema_invalid(
            session_id, "$", [{"field": "$", "type": "json_invalid"}], f"not valid JSON (line {err.lineno})"
        ) from None
    if not isinstance(data, dict):
        raise _schema_invalid(
            session_id,
            "$",
            [{"field": "$", "type": "dict_type"}],
            f"expected JSON object, got {type(data).__name__}",
        )
    _validate_disk_snapshot(session_id, data)
    return data


def _revision_of(snapshot: dict[str, Any]) -> int:
    """`revision` of a session snapshot; 0 when the field is missing (6.4)."""
    value = snapshot.get("revision", 0)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _changed_keys(before: Any, after: Any) -> list[str]:
    old = before if isinstance(before, dict) else {}
    new = after if isinstance(after, dict) else {}
    return sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))


_MAX_REPORTED_PROBLEMS = 20


def _schema_invalid(
    session_id: str, field: str, problems: list[dict[str, str]], reason: str
) -> SessionSchemaInvalidError:
    return SessionSchemaInvalidError(
        f"SESSION_SCHEMA_INVALID: session '{session_id}' cannot be read: {reason}; first failing field '{field}'.",
        details={
            "session_id": session_id,
            "field": field,
            "errors": problems[:_MAX_REPORTED_PROBLEMS],
            "error_count": len(problems),
        },
    )


def validate_session_id(session_id: str) -> str:
    """Validates session_id strictly to prevent path traversal attacks (C7)."""
    if not session_id or not SESSION_ID_PATTERN.match(session_id):
        raise InvalidSessionIdError(
            f"Invalid session_id '{session_id}'. Only alphanumeric, '_', and '-' (1-64 chars) are allowed.",
            details={"session_id": session_id},
        )
    return session_id


DEFAULT_STORAGE_DIR = Path(".luna/sessions")


class SessionStorage:
    """Persists and recovers full harness session state and typed event streams.

    The directory comes from the caller (`LunaSettings.luna_storage_dir` at the entry point); this
    class does not read the environment (Requirement 19.2).
    """

    def __init__(self, storage_dir: Path | None = None, *, entry_point: str = "cli") -> None:
        # Entry point stamped on every Event_Log line: `cli` or `mcp` (Requirement 11.4).
        self.entry_point = entry_point
        if storage_dir:
            self.storage_dir = Path(storage_dir)
        else:
            self.storage_dir = DEFAULT_STORAGE_DIR

        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._resolved_root = self.storage_dir.resolve()

    def _safe_path(self, session_id: str, suffix: str) -> Path:
        clean_id = validate_session_id(session_id)
        target = (self.storage_dir / f"{clean_id}{suffix}").resolve()
        if not target.is_relative_to(self._resolved_root):
            raise InvalidSessionIdError(
                f"Path traversal detected for session_id '{session_id}'.", details={"session_id": session_id}
            )
        return target

    def _session_file(self, session_id: str) -> Path:
        return self._safe_path(session_id, ".json")

    def _events_file(self, session_id: str) -> Path:
        return self._safe_path(session_id, ".events.jsonl")

    def save(self, session: SessionState) -> Path:
        """Compare-and-write under one file lock (Requirement 6, D13).

        Reads the on-disk `revision`; if it differs from `session.revision` the write is refused
        with ConcurrentModificationError and the file is left untouched. Otherwise the file is
        written atomically with `revision + 1`, and only then is the in-memory object updated.

        Every successful save then appends a SESSION_STATE_CHANGED event naming the artifacts
        and gates that differ from the on-disk copy (Requirement 11.1, 11.3, D17). This is a
        mandatory sink, not a bus subscriber: a failure raises EVENT_LOG_WRITE_FAILED after the
        session file has been written.
        """
        target_path = self._session_file(session.session_id)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(_lock_path(target_path)), timeout=10.0):
            snapshot = _read_disk_snapshot(target_path, session.session_id) or {}
            on_disk = _revision_of(snapshot)
            if on_disk != session.revision:
                raise ConcurrentModificationError(
                    f"CONCURRENT_MODIFICATION: session '{session.session_id}' was modified by another writer "
                    f"(on disk revision {on_disk}, this copy {session.revision}). Reload and retry.",
                    details={
                        "session_id": session.session_id,
                        "expected_revision": session.revision,
                        "disk_revision": on_disk,
                    },
                )
            new_revision = session.revision + 1
            # Every write is stamped with the schema version of this code (Requirement 21.2).
            payload = session.model_copy(
                update={"revision": new_revision, "schema_version": CURRENT_SCHEMA_VERSION}
            ).model_dump_json(indent=2)
            _write_atomic_unlocked(target_path, payload)
            session.revision = new_revision
            session.schema_version = CURRENT_SCHEMA_VERSION
            written = json.loads(payload)
            gate_results = written.get("gate_results") or {}
            changed_gates = [
                {
                    "gate": name,
                    "verdict": (gate_results.get(name) or {}).get("verdict")
                    if isinstance(gate_results.get(name), dict)
                    else None,
                }
                for name in _changed_keys(snapshot.get("gate_results"), gate_results)
            ]
            self.append_event(
                session.session_id,
                BaseEvent(
                    session_id=session.session_id,
                    event_type=EventType.SESSION_STATE_CHANGED,
                    payload={
                        "revision": new_revision,
                        "changed_artifacts": _changed_keys(snapshot.get("artifacts"), written.get("artifacts")),
                        "changed_gates": changed_gates,
                        "status": written.get("status"),
                    },
                ),
            )
        return target_path

    def get(self, session_id: str) -> SessionState | None:
        """Loads session state by session_id; `None` when there is no file for it.

        The raw JSON is migrated to the current schema version before validation (Requirement 21.3, D27).
        A file that exists but cannot be read as a Session_State raises SESSION_SCHEMA_INVALID with the
        session id and the failing field (21.5); it is never reported as a missing session.
        An id that fails `validate_session_id` still raises `ValueError` (INVALID_SESSION_ID).
        """
        target_path = self._session_file(session_id)
        if not target_path.is_file():
            return None
        try:
            raw = json.loads(target_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as err:
            raise _schema_invalid(session_id, "$", [{"field": "$", "type": "json_invalid"}], f"not valid JSON (line {err.lineno})") from None
        except UnicodeDecodeError:
            raise _schema_invalid(session_id, "$", [{"field": "$", "type": "utf8_invalid"}], "not UTF-8 text") from None
        try:
            migrated = migrate_session_data(raw)
        except SessionMigrationError as err:
            field = str(err.details.get("field", "schema_version"))
            raise _schema_invalid(session_id, field, [{"field": field, "type": "migration_failed"}], str(err)) from None
        try:
            return SessionState.model_validate(migrated)
        except ValidationError as err:
            problems = [
                {"field": ".".join(str(p) for p in e["loc"]) or "$", "type": e["type"]}
                for e in err.errors(include_input=False, include_url=False)
            ]
            raise _schema_invalid(
                session_id, problems[0]["field"], problems, f"{err.error_count()} schema error(s)"
            ) from None

    def load(self, session_id: str) -> SessionState:
        """Like `get`, but a missing file raises SESSION_NOT_FOUND (Requirement 21.5)."""
        session = self.get(session_id)
        if session is None:
            raise SessionNotFoundError(
                f"Session '{session_id}' does not exist.", details={"session_id": session_id}
            )
        return session

    def list_sessions(self) -> list[dict[str, Any]]:
        """Lists metadata of all stored sessions, sorted by last update."""
        results: list[dict[str, Any]] = []
        for file in self.storage_dir.glob("*.json"):
            try:
                content = file.read_text(encoding="utf-8")
                data = json.loads(content)
            except (json.JSONDecodeError, UnicodeDecodeError, OSError) as err:
                logger.warning("Skipping unreadable session file '%s': %s", file.name, type(err).__name__)
                continue
            if not isinstance(data, dict):
                logger.warning(
                    "Skipping invalid session file '%s': expected JSON object, got %s",
                    file.name,
                    type(data).__name__,
                )
                continue
            raw_updated = data.get("updated_at", "")
            if not isinstance(raw_updated, str):
                logger.warning(
                    "Session file '%s' has non-string updated_at (%s); treating as empty for sorting",
                    file.name,
                    type(raw_updated).__name__,
                )
                raw_updated = ""
            results.append({
                "session_id": data.get("session_id") if isinstance(data.get("session_id"), str) else file.stem,
                "title": data.get("title") if isinstance(data.get("title"), str) else "Untitled",
                "status": data.get("status") if isinstance(data.get("status"), str) else "unknown",
                "current_phase": data.get("current_phase") if isinstance(data.get("current_phase"), str) else "b0_intake",
                "updated_at": raw_updated,
            })

        results.sort(key=lambda x: x["updated_at"], reverse=True)
        return results

    def delete(self, session_id: str) -> bool:
        """Deletes session snapshot and associated event log."""
        session_file = self._session_file(session_id)
        events_file = self._events_file(session_id)
        deleted = False

        if session_file.is_file():
            session_file.unlink()
            deleted = True
        if events_file.is_file():
            events_file.unlink()
            deleted = True
        for sidecar in (
            session_file.parent / f".{session_file.name}.lock",
            events_file.parent / f".{events_file.name}.lock",
        ):
            try:
                sidecar.unlink(missing_ok=True)
            except OSError:
                pass

        return deleted

    def append_event(self, session_id: str, event: BaseEvent) -> None:
        """Appends a typed event to the session Event_Log under a file lock.

        Stamps `entry_point`, DLP-filters the whole event (11.4, 11.5) and raises
        EventLogWriteError (EVENT_LOG_WRITE_FAILED) when the line cannot be written (11.6).
        """
        events_file = self._events_file(session_id)
        stamped = event.model_copy(update={"entry_point": self.entry_point})
        line = json.dumps(sanitize_data(stamped.model_dump(mode="json")), ensure_ascii=False)
        lock_path = events_file.parent / f".{events_file.name}.lock"
        try:
            with FileLock(str(lock_path), timeout=10.0), open(events_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
        except OSError as exc:
            raise EventLogWriteError(
                f"EVENT_LOG_WRITE_FAILED: could not append to the event log of session '{session_id}': "
                f"{type(exc).__name__}.",
                details={"session_id": session_id, "event_type": str(event.event_type.value)},
            ) from exc

    def get_events(self, session_id: str) -> list[dict[str, Any]]:
        """Reads all events logged for a given session."""
        events_file = self._events_file(session_id)
        if not events_file.is_file():
            return []

        events: list[dict[str, Any]] = []
        with open(events_file, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return events


def create_session_event_bus(storage: SessionStorage, session_id: str | Callable[[], str]) -> EventBus:
    """An EventBus whose Event_Log writer is a mandatory sink (Requirement 11.1, 11.6, D17).

    `session_id` may be a callable when the id is only known later (e.g. `luna intake`).
    Write failures surface as EVENT_LOG_WRITE_FAILED instead of being swallowed by the bus.
    """
    bus = EventBus()

    def _sink(event: BaseEvent) -> None:
        sid = session_id() if callable(session_id) else session_id
        storage.append_event(sid, event)

    bus.add_sink(_sink)
    return bus
