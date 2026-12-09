"""Requirement 11 (D17): Event_Log entries are complete, DLP-filtered and failures surface."""
from __future__ import annotations

import json
from collections.abc import Callable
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
from tests.storage_helpers import env_session_storage, env_ticket_storage

# cũ → mới (1B): cũ `create_cr(door_type=TYPE_2)` tạo thẳng CR Type-2; mới điều đó cần chữ ký người duyệt,
# nên test (không nói về phân loại) lấy một CR Type-2 đời cũ qua `create_type2_cr`.
from tests.ticket_helpers import create_type2_cr

# cũ → mới (task 24.2): cũ `SessionStorage()` / `TicketStorage()` tự đọc LUNA_STORAGE_DIR / LUNA_TICKETS_DIR;
# mới lớp lõi không đọc môi trường, nên test lấy thư mục từ LunaSettings (tests/storage_helpers.py).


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
    events_file = tmp_path / "sessions" / f"{sid}.events.jsonl"
    events_file.unlink(missing_ok=True)  # the setup save already wrote session_state_changed
    events_file.mkdir(parents=True)


def test_event_log_write_failure_surfaces_error_code_cli(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    env_session_storage().save(SessionState(session_id="ev-fail", title="t"))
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


# --- Property 13: every state-changing command leaves an event (task 8.2) ---------------

INTAKE_OK = {
    "topic": "Event log",
    "dimensions": [
        {"dimension_key": k, "dimension_name": k, "score": 4.2, "captured": ["x"], "gaps": []}
        for k in ("scope_context", "business_flow", "data_validation", "integration_api", "security_nfr", "ui_behavior")
    ],
    "weighted_score": 1.0,
    "verdict": "FAIL",
    "follow_up_questions": [],
    "next_steps": ["n"],
}
PLAN = {"tasks_breakdown": [{"task_id": "TASK-01", "title": "Core", "layer": "core", "acceptance_criteria": ["ok"]}]}


def _seed(sid: str, **fields) -> None:
    env_session_storage().save(SessionState(session_id=sid, title="seed", **fields))


def _hitl(sid: str, gate: str = "intake_self_evaluated") -> None:
    from luna.core.state import PipelineStatus

    _seed(sid, status=PipelineStatus.HITL_PENDING, artifacts={"requirement": "Xây API"},
          pending_checkpoint={"checkpoint_id": f"cp-{sid}", "phase": "b0_intake", "gate_type": gate, "title": "t", "description": "d"})


def _cli(*args: str, input: str | None = None) -> None:
    CliRunner().invoke(app, list(args), input=input)


def _py_file(tmp: Path) -> str:
    target = tmp / "svc.py"
    target.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    return str(target)


def _tests_dir(tmp: Path) -> str:
    d = tmp / "suite"
    d.mkdir(exist_ok=True)
    (d / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    return str(d)


def _with_task(sid: str) -> None:
    _seed(sid)
    _cli("task", "add", sid, "--id", "TASK-01", "--title", "Core", "--json")


def _approved_t2_cr(sid: str) -> str:
    from luna.core.tickets import TicketManager

    _seed(sid)
    tm = TicketManager(storage=env_ticket_storage(), session_storage=env_session_storage())
    cr = create_type2_cr(tm, "T2", "d", session_id=sid)
    tm.assess_cr(cr.ticket_id, impact_summary="none")
    tm.approve_cr(cr.ticket_id, reason="ok")
    return cr.ticket_id


def _case_cli(name: str, tmp: Path, monkeypatch) -> tuple[str, Callable[[], object]]:
    sid = "p13-" + name.replace(" ", "-")
    payload = tmp / "intake.json"
    payload.write_text(json.dumps(INTAKE_OK), encoding="utf-8")
    if name == "approve":
        _hitl(sid)
        return sid, lambda: _cli("approve", sid, "--reason", "ok")
    if name == "break":
        _seed(sid)
        return sid, lambda: _cli("break", _py_file(tmp), "--session-id", sid)
    if name == "cr apply":
        cr_id = _approved_t2_cr(sid)
        return sid, lambda: _cli("cr", "apply", cr_id)
    if name == "cr create":
        _seed(sid)
        return sid, lambda: _cli("cr", "create", "--title", "x", "--desc", "y", "--session-id", sid, "--json")
    if name == "evaluate":
        return sid, lambda: _cli("evaluate", str(payload), "--session-id", sid)
    if name == "feedback":
        _hitl(sid, "intake_gate")
        return sid, lambda: _cli("feedback", sid, "thêm chi tiết", "--offline-demo")
    if name == "intake":
        return sid, lambda: _cli("intake", "Xây API thanh toán", "--session-id", sid, "--offline-demo")
    if name == "reject":
        _hitl(sid)
        return sid, lambda: _cli("reject", sid, "--reason", "no")
    if name == "resume":
        _seed(sid, artifacts={"requirement": "Xây API thanh toán"})
        return sid, lambda: _cli("resume", sid, "--offline-demo")
    if name == "run":
        return sid, lambda: _cli("run", "Demo VietQR", "--offline-demo", "--session-id", sid)
    if name == "task add":
        _seed(sid)
        return sid, lambda: _cli("task", "add", sid, "--id", "TASK-01", "--title", "Core", "--json")
    if name == "task init":
        _seed(sid, artifacts={"planning_spec": PLAN})
        return sid, lambda: _cli("task", "init", sid, "--json")
    if name == "task start":
        _with_task(sid)
        return sid, lambda: _cli("task", "start", sid, "TASK-01", "--json")
    if name == "task done":
        _with_task(sid)
        _cli("task", "start", sid, "TASK-01", "--json")
        return sid, lambda: _cli("task", "done", sid, "TASK-01", "--evidence", "pytest ok", "--json")
    if name == "task block":
        _with_task(sid)
        return sid, lambda: _cli("task", "block", sid, "TASK-01", "--reason", "waiting", "--json")
    if name == "test-live":
        from tests.cli_fakes import patch_test_live

        _seed(sid)
        patch_test_live(monkeypatch)
        return sid, lambda: _cli("test-live", _py_file(tmp), "--session-id", sid)
    if name == "verify-tests":
        from tests.cli_fakes import patch_verify_tests_signer

        _seed(sid)
        patch_verify_tests_signer(monkeypatch, tmp)
        return sid, lambda: _cli("verify-tests", "snapshot", _tests_dir(tmp), "--session-id", sid)
    raise AssertionError(name)


CLI_STATE_CHANGING = [
    "approve", "break", "cr apply", "cr create", "evaluate", "feedback", "intake", "reject", "resume", "run",
    "task add", "task block", "task done", "task init", "task start", "test-live", "verify-tests",
]
CLI_NO_SESSION_CHANGE = {
    "approver keygen", "approver presign", "approver register", "approver show", "audit-code", "benchmark",
    "init",  # scaffolds .luna/ and .env; touches no session (Requirement 27)
    "schema",  # writes or checks schemas/; touches no session (Requirement 29)
    "bug close", "bug create", "bug list", "bug show", "bug start", "bug triage", "bug verify",
    "cr approve", "cr assess", "cr list", "cr reject", "cr show",  # ticket-only writes; events via _emit
    "docs check", "docs manifest", "docs sync", "doctor", "export-dataset", "harvest", "harvest-golden",
    "kb accept", "kb add-decision", "kb add-ref", "kb compact", "kb dismiss", "kb inbox", "kb search", "kb status",
    "kb sync", "mcp serve", "register-capability", "registry-list", "sessions", "show", "task list", "version",
}
MCP_STATE_CHANGING = ["luna_evaluate_intake", "luna_sast_scan", "luna_task_update", "luna_ticket_manage", "luna_verify_tests"]
MCP_NO_SESSION_CHANGE = {"luna_kb_search", "luna_list_sessions", "luna_session_status"}


def _case_mcp(name: str, tmp: Path, monkeypatch) -> tuple[str, Callable[[], object]]:
    sid = "p13-" + name
    service = LunaMCPService(workspace_root=tmp)
    if name == "luna_evaluate_intake":
        return sid, lambda: service.evaluate_intake(json.dumps(INTAKE_OK), session_id=sid)
    _seed(sid)
    if name == "luna_sast_scan":
        return sid, lambda: service.sast_scan(_py_file(tmp), session_id=sid)
    if name == "luna_task_update":
        return sid, lambda: service.task_update(sid, "add", task_id="TASK-01", title="Core")
    if name == "luna_ticket_manage":
        return sid, lambda: service.ticket_manage("cr", "create", title="x", description="y", session_id=sid)
    if name == "luna_verify_tests":
        from tests.cli_fakes import patch_verify_tests_signer, seed_signed_baseline

        signer = patch_verify_tests_signer(monkeypatch, tmp)
        seed_signed_baseline(env_session_storage(), sid, Path(_tests_dir(tmp)), tmp, signer)
        return sid, lambda: service.verify_tests("verify", "suite", session_id=sid)
    raise AssertionError(name)


@pytest.fixture
def p13_env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    monkeypatch.setenv("LUNA_WATCHDOG_TIMEOUT", "300")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize(
    ("surface", "name"),
    [("cli", n) for n in CLI_STATE_CHANGING] + [("mcp", n) for n in MCP_STATE_CHANGING],
)
def test_property13_every_state_changing_command_appends_event(surface: str, name: str, p13_env: Path, monkeypatch) -> None:
    sid, run = (_case_cli if surface == "cli" else _case_mcp)(name, p13_env, monkeypatch)
    storage = env_session_storage()
    before_events = len(storage.get_events(sid))
    before_rev = storage.get(sid).revision if storage.get(sid) else 0
    run()
    after = storage.get(sid)
    assert after is not None and after.revision > before_rev, f"{name} did not change the session"
    assert len(storage.get_events(sid)) > before_events
    assert any(e["event_type"] == "session_state_changed" for e in storage.get_events(sid))


def test_command_table_covers_all_cli_commands_and_mcp_tools() -> None:
    from luna.core.docsync.facts import extract_cli_commands, extract_mcp_tools

    repo = Path(__file__).resolve().parent.parent
    cli = set(extract_cli_commands(repo))
    mcp = set(extract_mcp_tools(repo))
    assert not set(CLI_STATE_CHANGING) & CLI_NO_SESSION_CHANGE
    assert cli == set(CLI_STATE_CHANGING) | CLI_NO_SESSION_CHANGE, (
        f"unclassified: {sorted(cli - set(CLI_STATE_CHANGING) - CLI_NO_SESSION_CHANGE)}; "
        f"stale: {sorted((set(CLI_STATE_CHANGING) | CLI_NO_SESSION_CHANGE) - cli)}"
    )
    assert mcp == set(MCP_STATE_CHANGING) | MCP_NO_SESSION_CHANGE

# --- 8.3: break / test-live / verify-tests record a gate event --------------------------

GATE_CASES = [
    ("cli", "break", "Adversarial_Breaker_Gate"),
    ("cli", "test-live", "Live_Execution_Gate"),
    ("cli", "verify-tests", "Test_Integrity_Gate"),
    ("mcp", "luna_sast_scan", "Adversarial_Breaker_Gate"),
    ("mcp", "luna_verify_tests", "Test_Integrity_Gate"),
]


def _signed_baseline(tmp: Path, sid: str, monkeypatch) -> str:
    from tests.cli_fakes import patch_verify_tests_signer

    patch_verify_tests_signer(monkeypatch, tmp)
    suite = _tests_dir(tmp)
    result = CliRunner().invoke(app, ["verify-tests", "snapshot", suite, "--session-id", sid])
    assert result.exit_code == 0, result.stdout
    return suite


@pytest.mark.parametrize(("surface", "name", "gate"), GATE_CASES)
def test_gate_commands_with_session_id_log_gate_event(surface, name, gate, p13_env: Path, monkeypatch) -> None:
    sid = "gate-" + name
    _seed(sid)
    tmp = p13_env
    if name == "break":
        _cli("break", _py_file(tmp), "--session-id", sid)
    elif name == "test-live":
        from tests.cli_fakes import patch_test_live

        patch_test_live(monkeypatch)
        _cli("test-live", _py_file(tmp), "--session-id", sid)
    elif name == "verify-tests":
        suite = _signed_baseline(tmp, sid, monkeypatch)
        _cli("verify-tests", "verify", suite, "--session-id", sid)
    elif name == "luna_sast_scan":
        LunaMCPService(workspace_root=tmp).sast_scan(_py_file(tmp), session_id=sid)
    else:
        _signed_baseline(tmp, sid, monkeypatch)
        LunaMCPService(workspace_root=tmp).verify_tests("verify", "suite", session_id=sid)
    gate_events = [e for e in env_session_storage().get_events(sid) if e["event_type"] == "gate_evaluated"]
    assert gate_events, f"{name}: no gate_evaluated event"
    last = gate_events[-1]
    assert last["gate_name"] == gate
    verdict = env_session_storage().get(sid).gate_results[gate].verdict
    assert last["evidence"]["verdict"] == verdict == last["payload"]["verdict"]
    assert verdict in ("PASS", "WARN", "FAIL")

# --- 8.4: one shared bus factory -------------------------------------------------------


def test_cli_has_no_manual_event_log_subscription() -> None:
    import re

    src = (Path(__file__).resolve().parent.parent / "luna" / "cli.py").read_text(encoding="utf-8")
    calls = re.findall(r"subscribe\((.*)\)", src)
    assert calls, "expected console subscriptions to remain"
    assert not [c for c in calls if "append_event" in c or "_storage_event_listener" in c]
    # cũ → mới (task 25.3): cũ ≥ 7 lần trong cli.py; mới `luna evaluate` dựng bus trong IntakeService
    # (luna/application/intake.py), nên cli.py còn 6 và service phải có lời gọi của nó.
    assert src.count("create_session_event_bus(") >= 6
    service_src = (Path(__file__).resolve().parent.parent / "luna" / "application" / "intake.py").read_text(encoding="utf-8")
    assert "create_session_event_bus(" in service_src


def test_shared_bus_factory_persists_published_events(tmp_path: Path) -> None:
    import asyncio

    from luna.core.persistence import create_session_event_bus

    storage = SessionStorage(tmp_path / "sessions")
    bus = create_session_event_bus(storage, "bus-1")
    bus.subscribe(lambda ev: (_ for _ in ()).throw(RuntimeError("faulty subscriber is isolated")))
    bus.publish_sync(BaseEvent(session_id="bus-1", event_type=EventType.PHASE_STARTED))
    asyncio.run(bus.publish(BaseEvent(session_id="bus-1", event_type=EventType.PHASE_COMPLETED)))
    types = [e["event_type"] for e in storage.get_events("bus-1")]
    assert types == ["phase_started", "phase_completed"]

    later = {"sid": "pending"}
    late_bus = create_session_event_bus(storage, lambda: later["sid"])
    later["sid"] = "bus-2"
    late_bus.publish_sync(BaseEvent(session_id="bus-2", event_type=EventType.PHASE_STARTED))
    assert len(storage.get_events("bus-2")) == 1

    _break_event_log(tmp_path, "bus-3")
    broken = create_session_event_bus(storage, "bus-3")
    with pytest.raises(EventLogWriteError):
        broken.publish_sync(BaseEvent(session_id="bus-3", event_type=EventType.PHASE_STARTED))
    with pytest.raises(EventLogWriteError):
        asyncio.run(broken.publish(BaseEvent(session_id="bus-3", event_type=EventType.PHASE_STARTED)))
