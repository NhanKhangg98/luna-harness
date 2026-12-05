"""Unit tests for Session State and Audit Trace Persistence."""

from pathlib import Path

from luna.core.events import GateEvaluatedEvent
from luna.core.persistence import SessionStorage
from luna.core.state import PhaseName, PipelineStatus, SessionState


def test_session_storage_lifecycle(tmp_path: Path):
    storage = SessionStorage(storage_dir=tmp_path)

    # 1. Create and save session
    session = SessionState(
        session_id="test-session-001",
        title="Tính năng hoàn tiền VietQR",
        status=PipelineStatus.RUNNING,
        current_phase=PhaseName.INTAKE,
        artifacts={"requirement": "Chi tiết yêu cầu hoàn tiền"},
        gate_results={"Readiness_Gate": {"score": 4.2, "verdict": "PASS"}},
    )
    session.log_action("TestActor", "ACTION_START", {"step": 1})
    saved_file = storage.save(session)
    assert saved_file.exists()

    # 2. Load session
    loaded = storage.get("test-session-001")
    assert loaded is not None
    assert loaded.session_id == "test-session-001"
    assert loaded.title == "Tính năng hoàn tiền VietQR"
    assert loaded.status == PipelineStatus.RUNNING
    assert loaded.artifacts.requirement == "Chi tiết yêu cầu hoàn tiền"
    assert loaded.gate_results["Readiness_Gate"].score == 4.2
    assert len(loaded.audit_log) == 1

    # 3. List sessions
    all_sessions = storage.list_sessions()
    assert len(all_sessions) == 1
    assert all_sessions[0]["session_id"] == "test-session-001"

    # 4. Append and retrieve typed events
    event = GateEvaluatedEvent(
        session_id="test-session-001",
        gate_name="TestGate",
        passed=True,
        score=4.5,
        threshold=3.5,
        summary="Passed gate successfully",
    )
    storage.append_event("test-session-001", event)
    events = storage.get_events("test-session-001")
    # cũ -> mới (task 8.2): cũ chỉ có 1 dòng event (event vừa append); mới save() tự ghi thêm một
    # event session_state_changed trước đó, nên có 2 dòng và event gate là dòng cuối.
    assert len(events) == 2
    assert events[0]["event_type"] == "session_state_changed"
    assert events[-1]["gate_name"] == "TestGate"
    assert events[-1]["passed"] is True

    # 5. Delete session
    assert storage.delete("test-session-001") is True
    assert storage.get("test-session-001") is None
    assert storage.delete("non-existent") is False
