"""Error_Catalog of `luna/core/errors.py` (Requirement 22.1, task 27.1)."""

from __future__ import annotations

import importlib
import pkgutil
import re
from pathlib import Path

import pytest

import luna
from luna.core import errors
from luna.core.errors import LunaError

# cũ → mới (1B): cũ `create_cr(door_type=TYPE_2)` tạo thẳng CR Type-2; mới điều đó cần chữ ký người duyệt,
# nên test (không nói về phân loại) lấy một CR Type-2 đời cũ qua `create_type2_cr`.
from tests.ticket_helpers import create_type2_cr

CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)*$")


def _all_luna_error_classes() -> list[type[LunaError]]:
    """Every subclass of LunaError in the package, after importing every module (a class defined in an
    adapter or a port counts too)."""
    for module in pkgutil.walk_packages(luna.__path__, "luna."):
        importlib.import_module(module.name)
    found: list[type[LunaError]] = []
    stack: list[type[LunaError]] = [LunaError]
    while stack:
        for sub in stack.pop().__subclasses__():
            if sub not in found:
                found.append(sub)
                stack.append(sub)
    return found


CLASSES = _all_luna_error_classes()


def test_catalog_is_not_empty_and_includes_the_wave_c_codes() -> None:
    codes = {cls.code for cls in CLASSES}
    assert {
        "CR_SESSION_BLOCKED", "CR_BLOCKED_BY_CRITICAL_BUG", "SESSION_LINEAGE_VIOLATION", "WORKSPACE_ACCESS_DENIED",
        "NOT_FOUND", "INTERNAL_ERROR", "INTERNAL_STATE_ERROR", "SESSION_SCHEMA_INVALID", "SESSION_NOT_FOUND",
    } <= codes
    assert len(CLASSES) >= 30


def test_every_luna_error_subclass_has_unique_code() -> None:
    """A class that sets `code` owns it and no other class owns the same one; a class that sets none shares
    its parent's code on purpose; the root's placeholder is never used."""
    owners: dict[str, list[str]] = {}
    for cls in CLASSES:
        assert cls.code != LunaError.code, f"{cls.__name__} reports the placeholder code"
        if "code" in cls.__dict__:
            owners.setdefault(cls.code, []).append(f"{cls.__module__}.{cls.__name__}")
        else:
            parent_codes = {base.code for base in cls.__mro__[1:] if isinstance(base, type) and issubclass(base, LunaError)}
            assert cls.code in parent_codes
    duplicated = {code: names for code, names in owners.items() if len(names) > 1}
    assert duplicated == {}


def test_codes_are_upper_snake_case_english() -> None:
    for cls in CLASSES:
        assert CODE_PATTERN.match(cls.code), f"{cls.__name__}: {cls.code!r}"
        assert cls.code.isascii()


def test_module_all_lists_every_error_class_it_defines() -> None:
    defined = {name for name, obj in vars(errors).items() if isinstance(obj, type) and issubclass(obj, LunaError) and obj.__module__ == errors.__name__}
    assert defined - {"LunaError"} <= set(errors.__all__)
    assert "LunaError" in errors.__all__


@pytest.mark.parametrize(
    ("cls", "legacy"),
    [
        (errors.SessionLineageViolationError, ValueError),
        (errors.CRSessionBlockedError, ValueError),
        (errors.CRBlockedByCriticalBugError, ValueError),
        (errors.WorkspaceAccessDeniedError, ValueError),
        (errors.TrustPromotionBlockedError, ValueError),
        (errors.Tier1CapExceededError, ValueError),
        (errors.ProposalNotFoundError, ValueError),
        (errors.ProposalAlreadyResolvedError, ValueError),
        (errors.InvalidTargetTierError, ValueError),
        (errors.PathEscapeBlockedError, ValueError),
        (errors.KBDatabaseCorruptError, RuntimeError),
        (errors.TicketNotFoundError, ValueError),
        (errors.TaskNotFoundError, ValueError),
        (errors.LinkedSessionNotFoundError, ValueError),
    ],
)
def test_classes_that_replaced_a_builtin_error_still_are_that_error(cls: type[LunaError], legacy: type[Exception]) -> None:
    """An existing `except ValueError` / `pytest.raises(ValueError, match=CODE)` keeps working."""
    error = cls(f"{cls.code}: text")
    assert isinstance(error, legacy) and isinstance(error, LunaError)
    assert cls.code in str(error)


# ---- the raise sites report the new classes -------------------------------------------------


def _env(tmp_path: Path):  # type: ignore[no-untyped-def]
    from luna.core.persistence import SessionStorage
    from luna.core.state import SessionState
    from luna.core.tasks import TaskTracker
    from luna.core.tickets import TicketManager, TicketStorage

    sessions = SessionStorage(tmp_path / "sessions")
    sessions.save(SessionState(session_id="e-1", title="t"))
    manager = TicketManager(storage=TicketStorage(tmp_path / "tickets"), session_storage=sessions)
    return sessions, manager, TaskTracker(session_storage=sessions)


def test_missing_ticket_reports_not_found_with_the_ticket_id(tmp_path: Path) -> None:
    _, manager, _ = _env(tmp_path)
    for call in (
        lambda: manager.assess_cr("CR-404", impact_summary="x"),
        lambda: manager.approve_cr("CR-404", reason="x"),
        lambda: manager.reject_cr("CR-404", reason="x"),
        lambda: manager.apply_cr("CR-404"),
        lambda: manager.triage_bug("BUG-404"),
        lambda: manager.start_bug("BUG-404"),
        lambda: manager.verify_bug("BUG-404", evidence="x"),
        lambda: manager.close_bug("BUG-404"),
    ):
        with pytest.raises(errors.TicketNotFoundError) as err:
            call()
        assert err.value.code == "NOT_FOUND"
        assert err.value.details["ticket_id"] in {"CR-404", "BUG-404"}


def test_missing_linked_session_and_task_report_not_found(tmp_path: Path) -> None:
    _, manager, tracker = _env(tmp_path)
    with pytest.raises(errors.LinkedSessionNotFoundError) as session_err:
        manager.create_bug("t", "d", session_id="ghost-1")
    # cũ -> mới (BL-19, Owner 3A): the details also name what was not found, `kind = "session"`
    assert session_err.value.code == "NOT_FOUND"
    assert session_err.value.details == {"session_id": "ghost-1", "kind": "session"}
    with pytest.raises(errors.LinkedSessionNotFoundError):
        tracker.add_task("ghost-1", task_id="TASK-01", title="t")
    tracker.add_task("e-1", task_id="TASK-01", title="t")
    with pytest.raises(errors.TaskNotFoundError) as task_err:
        tracker.start_task("e-1", "TASK-99")
    assert task_err.value.code == "NOT_FOUND"
    assert task_err.value.details == {"task_id": "TASK-99", "session_id": "e-1"}


def test_workspace_guard_reports_workspace_access_denied(tmp_path: Path) -> None:
    from luna.adapters.mcp.security import WorkspaceGuard

    guard = WorkspaceGuard(tmp_path)
    for bad in ("", "../outside.py", "file:///etc/passwd", "missing.py", "bad\x00name.py"):
        with pytest.raises(errors.WorkspaceAccessDeniedError) as err:
            guard.resolve_path(bad, must_exist=True)
        assert err.value.code == "WORKSPACE_ACCESS_DENIED"
    with pytest.raises(errors.InvalidInputError):  # a missing root is a bad argument, not an access denial
        WorkspaceGuard(tmp_path / "no-such-dir")


def test_kb_errors_carry_their_codes(tmp_path: Path) -> None:
    from luna.core.kb.models import (
        KnowledgeTier,
        KnowledgeTrustLevel,
        validate_tier_trust_invariant,
    )
    from luna.core.kb.sqlite_store import SQLiteKBStore
    from luna.core.kb.worker import _confine_path

    # (a KnowledgeUnit built with the same arguments reports it as a Pydantic ValidationError, which wraps it)
    with pytest.raises(errors.TrustPromotionBlockedError) as err:
        validate_tier_trust_invariant(KnowledgeTier.TIER_1_OWNER_PRINCIPLE, KnowledgeTrustLevel.INFERRED)
    assert err.value.code == "TRUST_PROMOTION_BLOCKED"
    with pytest.raises(errors.PathEscapeBlockedError):
        _confine_path(tmp_path, tmp_path.parent / "outside.md")
    corrupt = tmp_path / "corrupt.sqlite"
    corrupt.write_bytes(b"NOT A DATABASE" * 50)
    with pytest.raises(errors.KBDatabaseCorruptError):
        SQLiteKBStore(corrupt)


def test_cr_guards_carry_their_codes(tmp_path: Path) -> None:
    """The cross-lock and lineage errors are catalog errors, raised through the real manager."""
    from luna.core.state import PipelineStatus, SessionState
    from luna.core.tickets import BugSeverity

    sessions, manager, _ = _env(tmp_path)
    cr = create_type2_cr(manager, "t", "d", session_id="e-1")
    manager.assess_cr(cr.ticket_id, impact_summary="i")

    session = sessions.load("e-1")
    session.status = PipelineStatus.FAILED
    sessions.save(session)
    with pytest.raises(errors.CRSessionBlockedError) as blocked:
        manager.approve_cr(cr.ticket_id, reason="r")
    assert blocked.value.code == "CR_SESSION_BLOCKED"

    session = sessions.load("e-1")
    session.status = PipelineStatus.RUNNING
    sessions.save(session)
    manager.create_bug("crit", "d", severity=BugSeverity.CRITICAL, session_id="e-1")
    with pytest.raises(errors.CRBlockedByCriticalBugError) as bug_block:
        manager.approve_cr(cr.ticket_id, reason="r")
    assert bug_block.value.code == "CR_BLOCKED_BY_CRITICAL_BUG"

    sessions.save(SessionState(session_id="e-2", title="t"))
    with pytest.raises(errors.SessionLineageViolationError) as lineage:
        manager.bind_session(cr.ticket_id, "e-2")
    assert lineage.value.code == "SESSION_LINEAGE_VIOLATION"
