"""Requirement 6 (D13): optimistic concurrency on session saves via `revision`."""
from __future__ import annotations

import json
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from luna.core.errors import ConcurrentModificationError
from luna.core.persistence import SessionStorage
from luna.core.state import SessionState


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
    procs = [
        subprocess.Popen([sys.executable, str(script), str(sessions), str(sync), name, str(rounds)])
        for name in ("a", "b")
    ]

    def wait_for(path: Path) -> None:
        deadline = time.monotonic() + 60
        while not path.exists():
            assert time.monotonic() < deadline, f"timeout waiting for {path.name}"
            assert all(p.poll() is None for p in procs) or path.exists(), "worker died"
            time.sleep(0.005)

    try:
        for r in range(rounds):
            for name in ("a", "b"):
                wait_for(sync / f"loaded-{r}-{name}")
            loaded = {(sync / f"loaded-{r}-{n}").read_text() for n in ("a", "b")}
            assert len(loaded) == 1, f"round {r}: workers loaded different revisions {loaded}"
            before = int(loaded.pop())
            (sync / f"go-{r}").write_text("go")
            for name in ("a", "b"):
                wait_for(sync / f"result-{r}-{name}")
            results = sorted((sync / f"result-{r}-{n}").read_text() for n in ("a", "b"))
            assert results == ["CONCURRENT_MODIFICATION", "OK"], f"round {r}: {results}"
            after = SessionStorage(storage_dir=sessions).get("race").revision
            assert after == before + 1, f"round {r}: revision {before} -> {after}"
    finally:
        for p in procs:
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
    assert [p.returncode for p in procs] == [0, 0]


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