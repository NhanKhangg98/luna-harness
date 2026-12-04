"""Requirement 11 (D17): Event_Log entries are complete, DLP-filtered and failures surface."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.adapters.mcp.server import LunaMCPService
from luna.cli import app
from luna.core.errors import EventLogWriteError
from luna.core.events import BaseEvent, EventType
from luna.core.persistence import SessionStorage
from luna.core.state import SessionState
from tests.dlp_samples import DLP_SAMPLES, SAMPLE_IDS


@pytest.mark.parametrize("entry_point", ["cli", "mcp"])
def test_each_event_has_type_utc_time_session_and_entry_point(tmp_path: Path, entry_point: str) -> None:
    storage = SessionStorage(tmp_path / "sessions", entry_point=entry_point)
    storage.append_event("ev-1", BaseEvent(session_id="ev-1", event_type=EventType.PHASE_STARTED, payload={"p": 1}))
    raw = (tmp_path / "sessions" / "ev-1.events.jsonl").read_text(encoding="utf-8").strip().splitlines()
    event = json.loads(raw[-1])
    assert event["event_type"] == "phase_started"
    assert event["session_id"] == "ev-1"
    assert event["entry_point"] == entry_point
    moment = datetime.fromisoformat(event["timestamp"])
    assert moment.utcoffset() is not None and moment.utcoffset().total_seconds() == 0


@pytest.mark.parametrize(("name", "text", "sensitive"), DLP_SAMPLES, ids=SAMPLE_IDS)
def test_event_payload_is_dlp_filtered_before_write(tmp_path: Path, name: str, text: str, sensitive: str) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    storage.append_event(
        "ev-dlp",
        BaseEvent(session_id="ev-dlp", event_type=EventType.MCP_TOOL_INVOKED, payload={"nested": {"msg": text}, "list": [text]}),
    )
    raw = (tmp_path / "sessions" / "ev-dlp.events.jsonl").read_text(encoding="utf-8")
    assert sensitive not in raw
    assert "REDACTED" in raw


def _break_event_log(tmp_path: Path, sid: str) -> None:
    # A directory where the .events.jsonl file should be: every append fails with an OSError.
    (tmp_path / "sessions" / f"{sid}.events.jsonl").mkdir(parents=True)


def test_event_log_write_failure_surfaces_error_code_cli(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    SessionStorage().save(SessionState(session_id="ev-fail", title="t"))
    _break_event_log(tmp_path, "ev-fail")
    result = CliRunner().invoke(
        app, ["cr", "create", "--title", "X", "--desc", "Y", "--session-id", "ev-fail", "--json"]
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "EVENT_LOG_WRITE_FAILED"
    assert payload["error"]["details"]["session_id"] == "ev-fail"


def test_event_log_write_failure_surfaces_error_code_mcp(tmp_path: Path, monkeypatch) -> None:
    import asyncio

    from luna.adapters.mcp.server import create_mcp_server

    sessions = tmp_path / "sessions"
    SessionStorage(sessions).save(SessionState(session_id="ev-mcp", title="t"))
    _break_event_log(tmp_path, "ev-mcp")
    service = LunaMCPService(workspace_root=tmp_path, sessions_dir=sessions, tickets_dir=tmp_path / "tickets")
    with pytest.raises(EventLogWriteError):
        service.ticket_manage("cr", "create", title="X", description="Y", session_id="ev-mcp")

    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    mcp = create_mcp_server(workspace_root=tmp_path)
    raw = asyncio.run(
        mcp.call_tool(
            "luna_ticket_manage",
            {"ticket_kind": "cr", "action": "create", "title": "X", "description": "Y", "session_id": "ev-mcp"},
        )
    )
    first = raw[0] if isinstance(raw, tuple) else raw
    payload = json.loads(first[0].text if isinstance(first, list) else first)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "EVENT_LOG_WRITE_FAILED"
    assert payload["error"]["session_id"] == "ev-mcp"


def test_legacy_event_lines_without_entry_point_are_readable(tmp_path: Path) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    legacy = {"event_id": "e1", "timestamp": "2026-11-01T00:00:00Z", "session_id": "ev-old",
              "event_type": "phase_started", "payload": {}}
    (tmp_path / "sessions" / "ev-old.events.jsonl").write_text(json.dumps(legacy) + "\n", encoding="utf-8")
    storage.append_event("ev-old", BaseEvent(session_id="ev-old", event_type=EventType.PHASE_COMPLETED))
    events = storage.get_events("ev-old")
    assert len(events) == 2
    assert "entry_point" not in events[0]
    assert events[1]["entry_point"] == "cli"
    BaseEvent.model_validate(events[0])  # legacy line still parses into the model
