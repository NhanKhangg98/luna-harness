"""Requirement 6 (D13): optimistic concurrency on session saves via `revision`."""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.adapters.mcp.server import LunaMCPService, create_mcp_server
from luna.cli import app
from luna.core.errors import ConcurrentModificationError
from luna.core.persistence import SessionStorage
from luna.core.state import SessionState
from luna.phases.b5_breaker import SASTScanner
from tests.storage_helpers import env_session_storage

# cũ → mới (task 24.2): cũ `SessionStorage()` / `TicketStorage()` tự đọc LUNA_STORAGE_DIR / LUNA_TICKETS_DIR;
# mới lớp lõi không đọc môi trường, nên test lấy thư mục từ LunaSettings (tests/storage_helpers.py).


def _storage(tmp_path: Path) -> SessionStorage:
    return SessionStorage(storage_dir=tmp_path / "sessions")


def test_successful_save_increments_revision_by_one(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    session = SessionState(session_id="rev-1", title="t")
    assert session.revision == 0
    storage.save(session)
    assert session.revision == 1
    assert storage.get("rev-1").revision == 1
    session.title = "t2"
    storage.save(session)
    assert session.revision == 2
    on_disk = json.loads((tmp_path / "sessions" / "rev-1.json").read_text(encoding="utf-8"))
    assert on_disk["revision"] == 2


def test_stale_revision_is_rejected_and_disk_is_unchanged(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    storage.save(SessionState(session_id="rev-2", title="t"))
    first = storage.get("rev-2")
    second = storage.get("rev-2")
    first.title = "first writer"
    storage.save(first)
    path = tmp_path / "sessions" / "rev-2.json"
    before = path.read_bytes()
    second.title = "second writer"
    with pytest.raises(ConcurrentModificationError) as err:
        storage.save(second)
    assert err.value.code == "CONCURRENT_MODIFICATION"
    assert err.value.details["session_id"] == "rev-2"
    assert path.read_bytes() == before
    assert second.revision == 1  # in-memory copy untouched by the refused write


def test_legacy_file_without_revision_reads_as_zero(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    legacy = SessionState(session_id="rev-legacy", title="old").model_dump(mode="json")
    legacy.pop("revision")
    path = tmp_path / "sessions" / "rev-legacy.json"
    path.write_text(json.dumps(legacy), encoding="utf-8")
    loaded = storage.get("rev-legacy")
    assert loaded.revision == 0
    loaded.title = "migrated"
    storage.save(loaded)
    assert storage.get("rev-legacy").revision == 1


def test_in_memory_revision_updates_only_after_write(tmp_path: Path, monkeypatch) -> None:
    from luna.core import persistence

    storage = _storage(tmp_path)
    session = SessionState(session_id="rev-3", title="t")
    storage.save(session)
    seen: list[int] = []

    def _failing_write(path: Path, content: str) -> None:
        seen.append(session.revision)
        raise OSError("disk full")

    monkeypatch.setattr(persistence, "_write_atomic_unlocked", _failing_write)
    with pytest.raises(OSError):
        storage.save(session)
    assert seen == [1]
    assert session.revision == 1  # unchanged because the write failed


def test_sequential_writers_each_increment_once(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    storage.save(SessionState(session_id="rev-seq", title="t"))
    for i in range(5):
        s = storage.get("rev-seq")
        s.title = f"w{i}"
        storage.save(s)
    assert storage.get("rev-seq").revision == 6


WORKER = textwrap.dedent(
    """
    import sys, time
    from pathlib import Path
    from luna.core.errors import ConcurrentModificationError
    from luna.core.persistence import SessionStorage

    sessions, sync, name, rounds = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])
    storage = SessionStorage(storage_dir=sessions)

    def wait_for(p):
        deadline = time.monotonic() + 30
        while not p.exists():
            if time.monotonic() > deadline:
                raise SystemExit(f"timeout waiting for {p}")
            time.sleep(0.005)

    for r in range(rounds):
        s = storage.get("race")
        (sync / f"loaded-{r}-{name}").write_text(str(s.revision))
        wait_for(sync / f"go-{r}")
        s.title = f"{name}-{r}"
        try:
            storage.save(s)
            result = "OK"
        except ConcurrentModificationError as err:
            result = err.code
        (sync / f"result-{r}-{name}").write_text(result)
    """
)


def test_property8_two_processes_same_revision_exactly_one_wins(tmp_path: Path) -> None:
    sessions = tmp_path / "sessions"
    sync = tmp_path / "sync"
    sync.mkdir()
    SessionStorage(storage_dir=sessions).save(SessionState(session_id="race", title="t"))
    script = tmp_path / "worker.py"
    script.write_text(WORKER, encoding="utf-8")
    rounds = 20
    procs = {
        name: subprocess.Popen([sys.executable, str(script), str(sessions), str(sync), name, str(rounds)])
        for name in ("a", "b")
    }

    def wait_for(path: Path, name: str) -> None:
        # Only the worker that must write `path` matters: in the last round the other one may already
        # have finished and exited (that false "worker died" failed CI windows run 47480547262).
        deadline = time.monotonic() + 60
        while not path.exists():
            assert time.monotonic() < deadline, f"timeout waiting for {path.name}"
            if procs[name].poll() is not None and not path.exists():
                raise AssertionError(f"worker {name} exited ({procs[name].returncode}) before writing {path.name}")
            time.sleep(0.005)

    try:
        for r in range(rounds):
            for name in ("a", "b"):
                wait_for(sync / f"loaded-{r}-{name}", name)
            loaded = {(sync / f"loaded-{r}-{n}").read_text() for n in ("a", "b")}
            assert len(loaded) == 1, f"round {r}: workers loaded different revisions {loaded}"
            before = int(loaded.pop())
            (sync / f"go-{r}").write_text("go")
            for name in ("a", "b"):
                wait_for(sync / f"result-{r}-{name}", name)
            results = sorted((sync / f"result-{r}-{n}").read_text() for n in ("a", "b"))
            assert results == ["CONCURRENT_MODIFICATION", "OK"], f"round {r}: {results}"
            after = SessionStorage(storage_dir=sessions).get("race").revision
            assert after == before + 1, f"round {r}: revision {before} -> {after}"
    finally:
        for p in procs.values():
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
    assert [p.returncode for p in procs.values()] == [0, 0]


def test_save_retries_while_a_reader_holds_the_file_open(tmp_path: Path) -> None:
    """Windows: os.replace fails while another handle reads the target; save retries briefly."""
    import threading

    storage = _storage(tmp_path)
    session = SessionState(session_id="rev-reader", title="t")
    storage.save(session)
    path = tmp_path / "sessions" / "rev-reader.json"
    handle = open(path, encoding="utf-8")  # noqa: SIM115 - held open on purpose
    timer = threading.Timer(0.2, handle.close)
    timer.start()
    try:
        session.title = "written while a reader was open"
        storage.save(session)
    finally:
        timer.join()
        handle.close()
    assert storage.get("rev-reader").title == "written while a reader was open"

# --- 7.3: CLI and MCP report CONCURRENT_MODIFICATION ------------------------------------




def _clean_py(tmp_path: Path) -> Path:
    target = tmp_path / "svc.py"
    target.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    return target


def test_cli_reports_concurrent_modification_with_session_id(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    storage = env_session_storage()
    storage.save(SessionState(session_id="cm-cli", title="t"))
    original = SASTScanner.scan_file

    def _scan_and_race(path):
        other = env_session_storage().get("cm-cli")
        other.title = "written by another process"
        env_session_storage().save(other)
        return original(path)

    monkeypatch.setattr(SASTScanner, "scan_file", staticmethod(_scan_and_race))
    result = CliRunner().invoke(app, ["break", str(_clean_py(tmp_path)), "--session-id", "cm-cli"])
    assert result.exit_code == 1
    assert "CONCURRENT_MODIFICATION" in result.stdout
    assert "cm-cli" in result.stdout
    assert env_session_storage().get("cm-cli").title == "written by another process"


async def test_mcp_reports_concurrent_modification_with_session_id(tmp_path: Path, monkeypatch) -> None:
    import json as _json

    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    env_session_storage().save(SessionState(session_id="cm-mcp", title="t"))
    stale = env_session_storage().get("cm-mcp")
    fresh = env_session_storage().get("cm-mcp")
    fresh.title = "moved on"
    env_session_storage().save(fresh)
    mcp = create_mcp_server(workspace_root=tmp_path)
    monkeypatch.setattr(SessionStorage, "get", lambda self, sid: stale.model_copy(deep=True))
    raw = await mcp.call_tool("luna_task_update", {"session_id": "cm-mcp", "action": "add", "task_id": "TASK-01", "title": "x"})
    first = raw[0] if isinstance(raw, tuple) else raw
    payload = _json.loads(getattr(first[0], "text", first[0]) if isinstance(first, list) else first)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "CONCURRENT_MODIFICATION"
    assert payload["error"]["session_id"] == "cm-mcp"


def test_cli_load_then_mcp_task_update_then_cli_save_keeps_mcp_update(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    env_session_storage().save(SessionState(session_id="cm-mix", title="t"))
    service = LunaMCPService(workspace_root=tmp_path)
    original = SASTScanner.scan_file
    mcp_results: list[str] = []

    def _scan_while_mcp_updates(path):
        mcp_results.append(service.task_update("cm-mix", "add", task_id="TASK-01", title="from MCP"))
        return original(path)

    monkeypatch.setattr(SASTScanner, "scan_file", staticmethod(_scan_while_mcp_updates))
    result = CliRunner().invoke(app, ["break", str(_clean_py(tmp_path)), "--session-id", "cm-mix"])
    assert '"ok": true' in mcp_results[0]
    assert result.exit_code == 1
    assert "CONCURRENT_MODIFICATION" in result.stdout
    on_disk = env_session_storage().get("cm-mix")
    assert "TASK-01" in on_disk.task_executions
    assert "breaker_report" not in on_disk.artifacts


# --- 7.4: deliberate overwrites carry the current revision -------------------------------

INTAKE_PAYLOAD = {
    "topic": "Re-evaluate",
    "dimensions": [
        {"dimension_key": k, "dimension_name": k, "score": 4.2, "captured": ["x"], "gaps": []}
        for k in ("scope_context", "business_flow", "data_validation", "integration_api", "security_nfr", "ui_behavior")
    ],
    "weighted_score": 1.0,
    "verdict": "FAIL",
    "follow_up_questions": [],
    "next_steps": ["n"],
}


def test_cli_evaluate_twice_on_same_session_id_overwrites_without_conflict(tmp_path: Path, monkeypatch) -> None:
    import json as _json

    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    payload = tmp_path / "intake.json"
    payload.write_text(_json.dumps(INTAKE_PAYLOAD), encoding="utf-8")
    runner = CliRunner()
    first = runner.invoke(app, ["evaluate", str(payload), "--session-id", "re-eval"])
    rev1 = env_session_storage().get("re-eval").revision
    second = runner.invoke(app, ["evaluate", str(payload), "--session-id", "re-eval"])
    assert first.exit_code == second.exit_code == 2, second.stdout
    assert "CONCURRENT_MODIFICATION" not in second.stdout
    assert env_session_storage().get("re-eval").revision > rev1


def test_mcp_evaluate_intake_twice_on_same_session_id_overwrites_without_conflict(tmp_path: Path) -> None:
    import json as _json

    service = LunaMCPService(workspace_root=tmp_path, sessions_dir=tmp_path / "sessions", tickets_dir=tmp_path / "t")
    one = _json.loads(service.evaluate_intake(_json.dumps(INTAKE_PAYLOAD), session_id="re-mcp"))
    two = _json.loads(service.evaluate_intake(_json.dumps(INTAKE_PAYLOAD), session_id="re-mcp"))
    assert one["ok"] is True and two["ok"] is True, two
    assert service.session_storage.get("re-mcp").revision >= 2

def test_cli_intake_twice_on_same_session_id_overwrites_without_conflict(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    runner = CliRunner()
    args = ["intake", "Xây API thanh toán VietQR", "--session-id", "re-intake", "--offline-demo"]
    assert runner.invoke(app, args).exit_code == 0
    rev1 = env_session_storage().get("re-intake").revision
    second = runner.invoke(app, args)
    assert second.exit_code == 0, second.stdout
    assert env_session_storage().get("re-intake").revision > rev1
