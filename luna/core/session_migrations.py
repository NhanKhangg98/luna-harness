"""Session_State schema versions and the migration table (Requirement 21.2, 21.3, 21.4, D27).

`SessionStorage.get` runs `migrate_session_data` on the raw JSON dict before Pydantic validates it.
A file without `schema_version` is version 0: every file written by Luna v0.3.0 and by this branch
before task 26.2. Each step of `MIGRATIONS` turns version N into N+1; steps run in order up to
`CURRENT_SCHEMA_VERSION`. A file newer than the code, a version that is not a non-negative integer, or
a gap in the table is refused: reading it would silently drop fields the code does not know, and the
next save would erase them.

`revision` (optimistic concurrency, task 7.1) is a different counter and is never touched here.

Version history:
- 0: Luna v0.3.0 (`9ed70d2`) and every file without the key.
- 1: Session_State with the typed fields of task 26.1. The typed models accept the version 0 shape
  unchanged: measured on the ten files in `tests/fixtures/sessions_v030/` (validate, dump, compare:
  no key lost or changed). The 0 -> 1 step therefore only stamps the version.

Downgrade [not run]: Luna v0.3.0 is expected to read a version 1 file, because its `SessionState` uses
Pydantic's default `extra="ignore"` for unknown top-level keys (`schema_version`, `revision`) and keeps the
seven fields as plain dicts and lists. This was read from the code of `9ed70d2`, not executed.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

SCHEMA_VERSION_KEY = "schema_version"
CURRENT_SCHEMA_VERSION = 1

RawSession = dict[str, Any]


class SessionMigrationError(ValueError):
    """A session file whose schema version cannot be brought to the current one."""

    def __init__(self, message: str, *, details: dict[str, Any]) -> None:
        super().__init__(message)
        self.details = details


def _v0_to_v1(data: RawSession) -> RawSession:
    """Version 0 (Luna v0.3.0) -> 1 (typed fields of task 26.1). The shape is unchanged."""
    return data


MIGRATIONS: dict[int, Callable[[RawSession], RawSession]] = {
    0: _v0_to_v1,
}


def schema_version_of(data: RawSession) -> int:
    """The schema version a raw session dict declares; 0 when the key is absent."""
    value = data.get(SCHEMA_VERSION_KEY, 0)
    # bool is an int subclass; `true` in a file is not a version.
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        shown = repr(value)[:40]  # a value read from the file: keep it short
        raise SessionMigrationError(
            f"Invalid {SCHEMA_VERSION_KEY} {shown}: expected a non-negative integer.",
            details={"field": SCHEMA_VERSION_KEY, "value": shown},
        )
    return value


def migrate_session_data(data: Any) -> RawSession:
    """Brings a raw session dict to `CURRENT_SCHEMA_VERSION`. Returns a new dict; `data` is not changed.

    The module attributes are read at call time, so a test can extend the table.
    """
    if not isinstance(data, dict):
        raise SessionMigrationError(
            "A session file must hold a JSON object.", details={"field": "$", "value": type(data).__name__}
        )
    current = CURRENT_SCHEMA_VERSION
    version = schema_version_of(data)
    if version > current:
        raise SessionMigrationError(
            f"Session file has {SCHEMA_VERSION_KEY} {version}, newer than this Luna ({current}).",
            details={"field": SCHEMA_VERSION_KEY, "value": str(version), "current": str(current)},
        )
    migrated = dict(data)
    while version < current:
        step = MIGRATIONS.get(version)
        if step is None:
            raise SessionMigrationError(
                f"No migration from {SCHEMA_VERSION_KEY} {version} to {version + 1}.",
                details={"field": SCHEMA_VERSION_KEY, "value": str(version), "current": str(current)},
            )
        migrated = step(dict(migrated))
        version += 1
        migrated[SCHEMA_VERSION_KEY] = version
    return migrated


__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "MIGRATIONS",
    "SCHEMA_VERSION_KEY",
    "SessionMigrationError",
    "migrate_session_data",
    "schema_version_of",
]
