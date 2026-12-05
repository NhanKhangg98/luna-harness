"""Unit, CLI, Backward-Compatibility, and Adversarial Tests for PlanTask Tracker (Wave 5A)."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.core.errors import ConcurrentModificationError
from luna.core.events import EventBus, EventType
from luna.core.persistence import SessionStorage
from luna.core.state import SessionState
from luna.core.tasks import TaskStatus, TaskTracker, validate_task_id
from tests.storage_helpers import env_session_storage

# cũ → mới (task 24.2): cũ `SessionStorage()` / `TicketStorage()` tự đọc LUNA_STORAGE_DIR / LUNA_TICKETS_DIR;
# mới lớp lõi không đọc môi trường, nên test lấy thư mục từ LunaSettings (tests/storage_helpers.py).

runner = CliRunner()


def _seed_session_with_plan(tmp_path: Path, tasks_breakdown: list[dict] | None = None) -> tuple[SessionStorage, EventBus, TaskTracker, SessionState]:
    storage = SessionStorage(storage_dir=tmp_path / "sessions")
    bus = EventBus()
    tracker = TaskTracker(session_storage=storage, event_bus=bus)
    session = SessionState(
        session_id="sess-task-01",
        title="PlanTask Tracker Session",
        artifacts={
            "planning_spec": {
                "feature_name": "VietQR v0.3",
                "tasks_breakdown": tasks_breakdown
                if tasks_breakdown is not None
                else [
                    {
                        "task_id": "TASK-01",
                        "title": "Build core schema",
                        "layer": "core",
                        "dependencies": [],
                        "acceptance_criteria": ["Pydantic models pass unit tests"],
                    },
                    {
                        "task_id": "TASK-02",
                        "title": "Build CLI commands",
                        "layer": "cli",
                        "dependencies": ["TASK-01"],
                        "acceptance_criteria": ["CLI returns JSON and Rich tables"],
                    },
                ],
            }
        },
    )
    storage.save(session)
    return storage, bus, tracker, session


def test_v02_session_backward_compatibility(tmp_path: Path) -> None:
    """Legacy v0.2 session files without spec_version or task_executions must load cleanly."""
    storage = SessionStorage(storage_dir=tmp_path / "sessions")
    legacy_payload = {
        "session_id": "legacy-v02-01",
        "title": "Old v0.2 Session",
        "status": "completed",
        "current_phase": "b0_intake",
        "completed_phases": ["b0_intake"],
        "artifacts": {},
        "gate_results": {},
        "audit_log": [],
    }
    (tmp_path / "sessions" / "legacy-v02-01.json").write_text(
        json.dumps(legacy_payload), encoding="utf-8"
    )
    loaded = storage.get("legacy-v02-01")
    assert loaded is not None
    assert loaded.spec_version == "1.0"
    assert loaded.task_executions == {}


def test_task_tracker_happy_path_topological_order(tmp_path: Path) -> None:
    _, bus, tracker, session = _seed_session_with_plan(tmp_path)

    tasks = tracker.init_from_plan(session.session_id)
    assert len(tasks) == 2

    # Second init without overwrite fails closed
    with pytest.raises(ValueError, match="already has"):
        tracker.init_from_plan(session.session_id)

    t1 = tracker.start_task(session.session_id, "TASK-01", owner="Lukas")
    assert t1.status == TaskStatus.IN_PROGRESS
    assert t1.owner == "Lukas"

    t1_done = tracker.complete_task(session.session_id, "TASK-01", evidence="pytest tests/test_core.py: 20 passed")
    assert t1_done.status == TaskStatus.DONE
    assert t1_done.completed_at is not None

    # Now TASK-02 dependency is satisfied
    t2 = tracker.start_task(session.session_id, "TASK-02")
    assert t2.status == TaskStatus.IN_PROGRESS
    t2_done = tracker.complete_task(session.session_id, "TASK-02", evidence="luna break + pytest green")
    assert t2_done.status == TaskStatus.DONE

    summary = tracker.summary(session.session_id)
    assert summary["done"] == 2
    assert summary["completion_percent"] == 100.0
    assert any(ev.event_type == EventType.TASK_TRACKER_UPDATED for ev in bus.history)


# --- Negative & Adversarial Tests ---


@pytest.mark.parametrize("bad_id", ["", "A", "../TASK-01", "TASK 01", "TASK/01"])
def test_validate_task_id_blocks_invalid(bad_id: str) -> None:
    with pytest.raises(ValueError):
        validate_task_id(bad_id)


def test_task_tracker_blocks_dependency_cycle_and_unknown_dep(tmp_path: Path) -> None:
    # Circular dependency TASK-01 -> TASK-02 -> TASK-01
    _, _, tracker, session = _seed_session_with_plan(
        tmp_path,
        tasks_breakdown=[
            {"task_id": "TASK-01", "title": "A", "layer": "core", "dependencies": ["TASK-02"], "acceptance_criteria": []},
            {"task_id": "TASK-02", "title": "B", "layer": "core", "dependencies": ["TASK-01"], "acceptance_criteria": []},
        ],
    )
    with pytest.raises(ValueError, match="Circular task dependency"):
        tracker.init_from_plan(session.session_id)

    # Unknown dependency TASK-01 -> TASK-99
    _, _, tracker2, session2 = _seed_session_with_plan(
        tmp_path / "u",
        tasks_breakdown=[
            {"task_id": "TASK-01", "title": "A", "layer": "core", "dependencies": ["TASK-99"], "acceptance_criteria": []},
        ],
    )
    with pytest.raises(ValueError, match="unknown task_id 'TASK-99'"):
        tracker2.init_from_plan(session2.session_id)


def test_task_tracker_enforces_dependency_and_evidence_gates(tmp_path: Path) -> None:
    _, _, tracker, session = _seed_session_with_plan(tmp_path)
    tracker.init_from_plan(session.session_id)

    # Cannot start TASK-02 before TASK-01 is DONE
    with pytest.raises(ValueError, match="unfinished dependencies"):
        tracker.start_task(session.session_id, "TASK-02")

    # Cannot complete TASK-02 before TASK-01 is DONE
    with pytest.raises(ValueError, match="dependencies"):
        tracker.complete_task(session.session_id, "TASK-02", evidence="pytest ok")

    # Cannot complete TASK-01 with empty/whitespace evidence (Q-06 / Q-09)
    with pytest.raises(ValueError, match="evidence"):
        tracker.complete_task(session.session_id, "TASK-01", evidence="   ")

    # Blocking with invalid ticket_id fails closed
    with pytest.raises(ValueError, match="Invalid ticket_id"):
        tracker.block_task(session.session_id, "TASK-01", reason="Waiting", ticket_id="../CR-001")

    # Blocking with valid CR-001 succeeds; cannot complete while BLOCKED
    blocked = tracker.block_task(session.session_id, "TASK-01", reason="Waiting on CR", ticket_id="CR-001")
    assert blocked.status == TaskStatus.BLOCKED
    assert "CR-001" in blocked.linked_ticket_ids

    with pytest.raises(ValueError, match="BLOCKED"):
        tracker.complete_task(session.session_id, "TASK-01", evidence="tried to bypass block")

    # Unblock via start -> then complete with evidence
    tracker.start_task(session.session_id, "TASK-01")
    done = tracker.complete_task(session.session_id, "TASK-01", evidence="token=ghp_" + "a" * 36 + " passed")
    assert done.status == TaskStatus.DONE
    assert "ghp_" not in done.evidence_refs[-1]  # DLP sanitized


def test_concurrent_atomic_session_saves_remain_valid_json(tmp_path: Path) -> None:
    storage = SessionStorage(storage_dir=tmp_path / "sessions")
    session = SessionState(session_id="concurrent-sess", title="Atomic Write Test")
    storage.save(session)

    # cũ -> mới (task 7.4): cũ mỗi luồng lưu một đối tượng mới cùng id (ghi đè mù, revision 0);
    # mới mỗi luồng nạp lại rồi ghi, gặp CONCURRENT_MODIFICATION thì nạp lại và thử lại. Vẫn kiểm
    # tệp luôn là JSON hợp lệ, thêm kiểm không lần ghi nào bị mất (revision = 1 + 20).
    def _writer(i: int) -> None:
        while True:
            s = storage.get("concurrent-sess")
            assert s is not None
            s.title = f"Update {i}"
            s.spec_version = f"1.{i}"
            try:
                storage.save(s)
                return
            except ConcurrentModificationError:
                continue

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(_writer, range(20)))

    loaded = storage.get("concurrent-sess")
    assert loaded is not None
    assert loaded.title.startswith("Update ")
    assert loaded.revision == 21


def test_cli_task_workflow_with_json_and_show(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))

    storage = env_session_storage()
    storage.save(SessionState(session_id="cli-task-01", title="CLI Task Demo"))

    r_add1 = runner.invoke(
        app,
        ["task", "add", "cli-task-01", "--id", "TASK-01", "--title", "Core", "--layer", "core", "--json"],
    )
    assert r_add1.exit_code == 0, r_add1.output
    assert json.loads(r_add1.output)["task"]["task_id"] == "TASK-01"

    r_add2 = runner.invoke(
        app,
        [
            "task",
            "add",
            "cli-task-01",
            "--id",
            "TASK-02",
            "--title",
            "CLI",
            "--layer",
            "cli",
            "--dep",
            "TASK-01",
            "--json",
        ],
    )
    assert r_add2.exit_code == 0

    # Blocked start of TASK-02 before TASK-01 done
    r_fail = runner.invoke(app, ["task", "start", "cli-task-01", "TASK-02", "--json"])
    assert r_fail.exit_code == 1
    assert json.loads(r_fail.output)["ok"] is False

    # Complete TASK-01 with evidence
    r_done1 = runner.invoke(
        app,
        ["task", "done", "cli-task-01", "TASK-01", "--evidence", "pytest green", "--json"],
    )
    assert r_done1.exit_code == 0
    assert json.loads(r_done1.output)["task"]["status"] == "DONE"

    # List tasks JSON
    r_list = runner.invoke(app, ["task", "list", "cli-task-01", "--json"])
    assert r_list.exit_code == 0
    list_data = json.loads(r_list.output)
    assert list_data["summary"]["done"] == 1
    assert list_data["summary"]["total"] == 2

    # Show session Rich + JSON
    r_show_json = runner.invoke(app, ["show", "cli-task-01", "--json"])
    assert r_show_json.exit_code == 0
    show_data = json.loads(r_show_json.output)
    assert show_data["task_summary"]["done"] == 1
    assert show_data["task_summary"]["total"] == 2

    r_show_rich = runner.invoke(app, ["show", "cli-task-01"])
    assert r_show_rich.exit_code == 0
    assert "TASK-01" in r_show_rich.output
