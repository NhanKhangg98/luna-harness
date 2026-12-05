"""Input parsing shared by every adapter (Requirement 20.4).

Before Wave C `luna/adapters/cli/governance_commands.py` and `luna/adapters/mcp/server.py` each had a
`_parse_enum`. The two matched the same way but raised different errors. This is the one copy.
"""

from __future__ import annotations

from enum import Enum
from typing import TypeVar

from luna.core.errors import InvalidInputError

E = TypeVar("E", bound=Enum)


def parse_enum(enum_cls: type[E], raw: E | str, label: str) -> E:
    """Match `raw` against the member values and names, ignoring case and surrounding whitespace.

    An enum member passes through unchanged. Anything else raises `InvalidInputError`
    (code `VALIDATION_ERROR`) whose details name the field and the allowed values.
    """
    if isinstance(raw, enum_cls):
        return raw
    cleaned = str(raw).strip().lower()
    for member in enum_cls:
        if str(member.value).lower() == cleaned or member.name.lower() == cleaned:
            return member
    allowed = [str(m.value) for m in enum_cls]
    raise InvalidInputError(
        f"Invalid {label} '{raw}'. Allowed: {', '.join(allowed)}.",
        details={"field": label, "value": str(raw), "allowed": allowed},
    )


def parse_optional_enum(enum_cls: type[E], raw: E | str | None, label: str) -> E | None:
    """`None` or a blank string means "not given"; anything else goes through `parse_enum`."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    return parse_enum(enum_cls, raw, label)


__all__ = ["parse_enum", "parse_optional_enum"]
