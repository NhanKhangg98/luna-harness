"""Wave A seed of luna/core/errors.py (gap (b)): stable error codes."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from luna.core.errors import (
    ApproverKeyNotRegisteredError,
    ConcurrentModificationError,
    EventLogWriteError,
    HumanApprovalRequiredError,
    LunaError,
    TamperedBaselineError,
)


@pytest.mark.parametrize(
    ("cls", "code"),
    [
        (HumanApprovalRequiredError, "HUMAN_APPROVAL_REQUIRED"),
        (ApproverKeyNotRegisteredError, "APPROVER_KEY_NOT_REGISTERED"),
        (TamperedBaselineError, "TAMPERED_BASELINE"),
        (ConcurrentModificationError, "CONCURRENT_MODIFICATION"),
        (EventLogWriteError, "EVENT_LOG_WRITE_FAILED"),
    ],
)
def test_wave_a_error_codes_are_stable(cls: type[LunaError], code: str) -> None:
    assert issubclass(cls, LunaError)
    assert cls.code == code
    assert cls("x").code == code


def test_luna_error_carries_code_message_details() -> None:
    err = ConcurrentModificationError("stale revision", details={"session_id": "s-1"})
    assert err.code == "CONCURRENT_MODIFICATION"
    assert err.message == "stale revision"
    assert err.details == {"session_id": "s-1"}
    assert str(err) == "stale revision"
    assert err.to_dict() == {
        "code": "CONCURRENT_MODIFICATION",
        "message": "stale revision",
        "details": {"session_id": "s-1"},
    }


def test_errors_module_imports_only_stdlib() -> None:
    src = Path(__file__).resolve().parent.parent / "luna" / "core" / "errors.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    assert roots <= {"__future__", "typing"}
