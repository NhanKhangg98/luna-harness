"""Session_State schema: typed fields, version, migration, error codes (Requirement 21)."""

from __future__ import annotations

import json
import types
import typing
from datetime import UTC, datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from luna.core.rework import (
    CritiqueItem,
    CritiqueSeverity,
    HITLAction,
    HITLCheckpoint,
    ReworkRoundRecord,
)
from luna.core.security.approval_requests import session_approval_request, session_is_type1_pending
from luna.core.security.content_hash import session_checkpoint_content_sha256
from luna.core.security.registry_audit import PackageAuditFinding, RegistryAuditResult
from luna.core.session_models import (
    AuditLogEntry,
    DoorClassification,
    GateResult,
    HumanFeedbackEntry,
    KBPreflightSummary,
    ModelDiversity,
    SessionArtifacts,
    TaskExecutionRecord,
    TaskStatus,
)
from luna.core.state import PhaseName, PipelineStatus, SessionState, SessionTrustLevel
from tests.ticket_helpers import force_type2_in

SEVEN_FIELDS = (
    "artifacts",
    "gate_results",
    "rework_history",
    "pending_checkpoint",
    "human_feedback_history",
    "task_executions",
    "audit_log",
)


def _leaf_types(annotation: Any) -> list[Any]:
    """Every type an annotation is made of, with `list`, `dict` and `|` taken apart."""
    origin = typing.get_origin(annotation)
    if origin in (list, dict, typing.Union, types.UnionType):
        leaves: list[Any] = []
        for arg in typing.get_args(annotation):
            leaves.extend(_leaf_types(arg))
        return leaves
    return [annotation]


def test_seven_fields_have_concrete_types() -> None:
    """Requirement 21.1: no field is `dict[str, Any]` or `list[dict[str, Any]]` any more."""
    for name in SEVEN_FIELDS:
        annotation = SessionState.model_fields[name].annotation
        leaves = _leaf_types(annotation)
        assert typing.Any not in leaves, f"{name}: {annotation}"
        concrete = [leaf for leaf in leaves if leaf is not type(None) and leaf is not str]
        assert concrete, f"{name}: {annotation}"
        for leaf in concrete:
            assert isinstance(leaf, type) and issubclass(leaf, BaseModel), f"{name}: {leaf} is not a model"


def test_seven_fields_hold_the_expected_models() -> None:
    session = SessionState(session_id="typed-1", title="t")
    assert isinstance(session.artifacts, SessionArtifacts)
    session.gate_results["g"] = GateResult(verdict="PASS", score=4.0)
    session.log_action("a", "ACT", {"step": 1})
    assert isinstance(session.audit_log[0], AuditLogEntry)
    assert session.rework_history == [] and session.pending_checkpoint is None
    assert session.human_feedback_history == [] and session.task_executions == {}


def test_models_in_the_seven_fields_reject_unknown_keys_and_wrong_types() -> None:
    session = SessionState(session_id="typed-2", title="t")
    with pytest.raises(ValidationError):
        session.artifacts.not_an_artifact = 1  # type: ignore[attr-defined]
    with pytest.raises(ValidationError):
        session.artifacts.requirement = 5  # type: ignore[assignment]
    # A value that could not be written back to JSON must fail where it is written, not on the next read.
    with pytest.raises(ValidationError):
        session.artifacts.intake_analysis = {"x": object()}  # type: ignore[dict-item]
    with pytest.raises(ValidationError):
        GateResult(not_a_gate_key=1)  # type: ignore[call-arg]


def test_none_fields_are_left_out_of_the_session_file(tmp_path: Path) -> None:
    """The file keeps the Luna v0.3.0 shape: an artifact that is not set is absent, not `null`."""
    session = SessionState(session_id="sparse-1", title="t")
    session.artifacts.requirement = "Xây API thanh toán"
    session.gate_results["Readiness_Gate_6Dim"] = GateResult(score=4.0, verdict="PASS", threshold=3.5)
    session.human_feedback_history.append(HumanFeedbackEntry(action="approve", actor="Lead", reason="ok"))
    data = json.loads(session.model_dump_json())
    assert data["artifacts"] == {"requirement": "Xây API thanh toán"}
    assert data["gate_results"]["Readiness_Gate_6Dim"] == {"verdict": "PASS", "score": 4.0, "threshold": 3.5}
    assert "claimed_name" not in data["human_feedback_history"][0]
    assert data["pending_checkpoint"] is None  # a top-level field keeps its null, as v0.3.0 wrote it


def test_log_action_stores_the_json_form_of_its_details() -> None:
    class Level(str, Enum):
        HIGH = "high"

    session = SessionState(session_id="log-1", title="t")
    session.log_action("a", "ACT", {"level": Level.HIGH, "path": Path("x/y"), "ids": {"b"}})
    details = session.audit_log[-1].details
    assert details == {"level": "high", "path": str(Path("x/y")), "ids": ["b"]}


def test_every_field_survives_a_json_round_trip() -> None:
    session = SessionState(session_id="rt-1", title="t")
    session.artifacts.requirement = "r"
    session.artifacts.bezos_door_classification = DoorClassification(door_type="type_1_one_way", reasons=["DB"])
    session.gate_results["Intake_Readiness_Gate"] = GateResult(score=4.2, verdict="PASS", threshold=3.5, round=1)
    session.rework_history.append(ReworkRoundRecord(phase="b0_intake", round_number=1, approved=True))
    session.pending_checkpoint = HITLCheckpoint(
        checkpoint_id="c-1", phase="b0_intake", gate_type="intake_gate", title="t", description="d"
    )
    session.human_feedback_history.append(HumanFeedbackEntry(action="feedback", actor="Lead", feedback="more"))
    session.task_executions["TASK-01"] = TaskExecutionRecord(task_id="TASK-01", title="T")
    session.log_action("a", "ACT", {"n": 1})
    again = SessionState.model_validate_json(session.model_dump_json())
    assert again == session


# ---- Type-1 detection must not depend on how the checkpoint is stored (design D27) ---------


def _type1_session() -> SessionState:
    session = SessionState(session_id="t1-1", title="t")
    session.artifacts.requirement = "Đổi schema bảng orders"
    session.artifacts.planning_spec = {"tasks_breakdown": [{"task_id": "T-1"}]}
    session.artifacts.bezos_door_classification = DoorClassification(door_type="type_1_one_way", reasons=["DB schema"])
    session.pending_checkpoint = HITLCheckpoint(
        checkpoint_id="hitl-planning-t1-1", phase="b0_planning", gate_type="planning_gate", title="Plan", description="d"
    )
    return session


def test_typed_pending_checkpoint_is_still_seen_as_type1() -> None:
    """A Type-1 plan behind a typed `HITLCheckpoint` must still need a credential (fail-closed)."""
    session = _type1_session()
    assert session_is_type1_pending(session) is True
    request = session_approval_request(session)
    assert request.object_type == "session_checkpoint"
    assert request.object_id == "hitl-planning-t1-1"
    assert "DB schema" in request.summary


def test_type2_plan_behind_typed_checkpoint_is_not_type1() -> None:
    session = _type1_session()
    session.artifacts.bezos_door_classification = DoorClassification(door_type="type_2_two_way", reasons=[])
    assert session_is_type1_pending(session) is False


def test_checkpoint_content_hash_is_the_same_for_typed_and_plain_session() -> None:
    """The hash a presigned token was bound to before 21.1 still verifies after it."""
    session = _type1_session()
    assert session.pending_checkpoint is not None
    plain = types.SimpleNamespace(
        session_id="t1-1",
        artifacts={
            "requirement": "Đổi schema bảng orders",
            "planning_spec": {"tasks_breakdown": [{"task_id": "T-1"}]},
            "bezos_door_classification": {"door_type": "type_1_one_way", "reasons": ["DB schema"]},
        },
    )
    checkpoint = session.pending_checkpoint.model_dump(mode="json")
    assert session_checkpoint_content_sha256(session, checkpoint) == session_checkpoint_content_sha256(plain, checkpoint)
    assert session_checkpoint_content_sha256(session, session.pending_checkpoint) == session_checkpoint_content_sha256(
        plain, checkpoint
    )


# ---- artifacts that have a core model (Owner choice B, 2026-12-05) --------------------------


def test_dependency_registry_audit_artifact_is_the_core_model(tmp_path: Path) -> None:
    from luna.core.persistence import SessionStorage
    from luna.core.security.registry_audit import DependencyRegistryAudit, RegistryAuditResult

    result = DependencyRegistryAudit().audit_packages({"requests", "definitely-not-a-real-package-xyz"})
    session = SessionState(session_id="audit-1", title="t")
    session.artifacts.dependency_registry_audit = result
    storage = SessionStorage(tmp_path)
    storage.save(session)
    loaded = storage.get("audit-1")
    assert loaded is not None
    assert isinstance(loaded.artifacts.dependency_registry_audit, RegistryAuditResult)
    assert loaded.artifacts.dependency_registry_audit == result
    with pytest.raises(ValidationError):
        session.artifacts.dependency_registry_audit = {"passed": "not-a-bool-or-anything"}  # type: ignore[assignment]


def test_malformed_stored_signature_is_tampered_baseline_not_an_unreadable_session(tmp_path: Path) -> None:
    """`baseline_test_signature` stays JSON in the session: typed, a tampered signature would make the
    whole session unreadable and the caller would never see TAMPERED_BASELINE (Owner choice B, task 26.1)."""
    from luna.application.verification import VerificationService
    from luna.core.persistence import SessionStorage
    from luna.core.security.approval_guard import ApprovalGuard
    from luna.core.security.test_integrity import TAMPERED_BASELINE

    storage = SessionStorage(tmp_path)
    storage.save(SessionState(session_id="tamper-1", title="t"))
    path = tmp_path / "tamper-1.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["artifacts"] = {
        "baseline_test_dir": "suite",
        "baseline_test_suite_hash": "a" * 64,
        "baseline_test_files_map": {},
        "baseline_test_signature": {"payload": "garbage"},
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    outcome = VerificationService(session_storage=storage, actor="t").verify_baseline(
        tmp_path, "suite", ApprovalGuard(None), session_id="tamper-1", baseline_file=tmp_path / "unused.json"
    )
    assert outcome.status == TAMPERED_BASELINE


# ---- 26.2: schema_version and the migration table (Requirement 21.2, 21.3, 21.4) ------------

FIXTURES_V030 = Path(__file__).parent / "fixtures" / "sessions_v030"
V030_FILES = sorted(FIXTURES_V030.glob("*.json"))


def _store_raw(directory: Path, raw: dict[str, Any]) -> str:
    """Writes a raw session dict the way an older Luna left it on disk; returns its id."""
    session_id = str(raw["session_id"])
    (directory / f"{session_id}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return session_id


def _diff_paths(before: Any, after: Any, path: str = "$") -> list[str]:
    """Paths of `before` that are missing or different in `after` (keys only `after` has are ignored)."""
    if isinstance(before, dict) and isinstance(after, dict):
        out: list[str] = []
        for key, value in before.items():
            if key not in after:
                out.append(f"{path}.{key} missing")
            else:
                out.extend(_diff_paths(value, after[key], f"{path}.{key}"))
        return out
    if isinstance(before, list) and isinstance(after, list):
        if len(before) != len(after):
            return [f"{path} length {len(before)} -> {len(after)}"]
        return [p for i, (x, y) in enumerate(zip(before, after, strict=True)) for p in _diff_paths(x, y, f"{path}[{i}]")]
    return [] if before == after else [f"{path}: {before!r} -> {after!r}"]


def test_v030_fixtures_are_present_and_were_written_by_v030() -> None:
    """The fixture is the output of commit 9ed70d2 (README), not hand-written: no file has the keys added later."""
    assert len(V030_FILES) >= 10
    assert (FIXTURES_V030 / "README.md").is_file()
    for path in V030_FILES:
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert "schema_version" not in raw and "revision" not in raw, path.name


def test_save_writes_schema_version(tmp_path: Path) -> None:
    from luna.core.persistence import SessionStorage
    from luna.core.session_migrations import CURRENT_SCHEMA_VERSION

    storage = SessionStorage(tmp_path)
    session = SessionState(session_id="ver-1", title="t", schema_version=0)
    storage.save(session)
    on_disk = json.loads((tmp_path / "ver-1.json").read_text(encoding="utf-8"))
    assert on_disk["schema_version"] == CURRENT_SCHEMA_VERSION
    assert session.schema_version == CURRENT_SCHEMA_VERSION
    assert on_disk["revision"] == 1  # the concurrency counter keeps its own meaning (task 7.1)


@pytest.mark.parametrize("path", V030_FILES, ids=[p.stem for p in V030_FILES])
def test_v030_session_files_load_as_valid_state(path: Path, tmp_path: Path) -> None:
    """Requirement 21.4: every file Luna v0.3.0 wrote loads; nothing it held is lost on load and save."""
    from luna.core.persistence import SessionStorage
    from luna.core.session_migrations import CURRENT_SCHEMA_VERSION

    raw = json.loads(path.read_text(encoding="utf-8"))
    session_id = _store_raw(tmp_path, raw)
    storage = SessionStorage(tmp_path)
    loaded = storage.get(session_id)
    assert loaded is not None, f"{path.name} did not load"
    assert loaded.schema_version == CURRENT_SCHEMA_VERSION
    assert loaded.revision == 0

    assert _diff_paths(raw, json.loads(loaded.model_dump_json())) == []
    storage.save(loaded)
    rewritten = json.loads((tmp_path / f"{session_id}.json").read_text(encoding="utf-8"))
    assert _diff_paths(raw, rewritten) == []
    assert set(rewritten) - set(raw) == {"schema_version", "revision"}


def test_v030_type1_checkpoint_still_needs_a_credential_after_load(tmp_path: Path) -> None:
    """A Type-1 checkpoint written by v0.3.0 is still Type-1 once migrated (the guard must still ask)."""
    from luna.core.persistence import SessionStorage

    raw = json.loads((FIXTURES_V030 / "run_offline_demo_type1_hitl_pending.json").read_text(encoding="utf-8"))
    loaded = SessionStorage(tmp_path).get(_store_raw(tmp_path, raw))
    assert loaded is not None and loaded.pending_checkpoint is not None
    assert loaded.pending_checkpoint.gate_type == "type1_door"
    assert session_is_type1_pending(loaded) is True


def test_older_schema_is_migrated_to_current(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Requirement 21.3: a file of an older version runs every step of the table, in order, before validation."""
    from luna.core import session_migrations
    from luna.core.persistence import SessionStorage

    calls: list[int] = []

    def v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
        calls.append(1)
        assert data["schema_version"] == 1, "steps must run in order"
        data["title"] = f"{data['title']} (v2)"
        return data

    monkeypatch.setattr(session_migrations, "CURRENT_SCHEMA_VERSION", 2)
    monkeypatch.setitem(session_migrations.MIGRATIONS, 1, v1_to_v2)
    raw = json.loads((FIXTURES_V030 / "evaluate_warn.json").read_text(encoding="utf-8"))
    original = json.loads(json.dumps(raw))
    migrated = session_migrations.migrate_session_data(raw)
    assert migrated["schema_version"] == 2 and migrated["title"].endswith("(v2)")
    assert raw == original, "the input dict is not changed"
    assert calls == [1]

    loaded = SessionStorage(tmp_path).get(_store_raw(tmp_path, original))
    assert loaded is not None and loaded.title.endswith("(v2)") and loaded.schema_version == 2
    assert calls == [1, 1]


def test_current_version_file_is_not_migrated(monkeypatch: pytest.MonkeyPatch) -> None:
    from luna.core import session_migrations

    def boom(data: dict[str, Any]) -> dict[str, Any]:
        raise AssertionError("must not run")

    monkeypatch.setitem(session_migrations.MIGRATIONS, 0, boom)
    data = {"session_id": "s", "title": "t", "schema_version": session_migrations.CURRENT_SCHEMA_VERSION}
    assert session_migrations.migrate_session_data(data) == data


@pytest.mark.parametrize(
    "value",
    [99, -1, "1", 1.0, True, None],
    ids=["newer-than-code", "negative", "string", "float", "bool", "null"],
)
def test_unusable_schema_version_is_refused(value: Any, tmp_path: Path) -> None:
    """A file newer than the code (or with a nonsense version) is refused instead of read with fields dropped."""
    from luna.core.persistence import SessionStorage
    from luna.core.session_migrations import SessionMigrationError, migrate_session_data

    raw = {"session_id": "bad-ver", "title": "t", "schema_version": value}
    from luna.core.errors import SessionSchemaInvalidError

    with pytest.raises(SessionMigrationError) as err:
        migrate_session_data(raw)
    assert err.value.details["field"] == "schema_version"
    _store_raw(tmp_path, raw)
    # cũ → mới (task 26.3): cũ `get()` trả None (giống phiên không tồn tại); mới báo SESSION_SCHEMA_INVALID
    # kèm id phiên và trường `schema_version`.
    with pytest.raises(SessionSchemaInvalidError) as invalid:
        SessionStorage(tmp_path).get("bad-ver")
    assert invalid.value.details["session_id"] == "bad-ver"
    assert invalid.value.details["field"] == "schema_version"


def test_gap_in_migration_table_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    from luna.core import session_migrations

    monkeypatch.setattr(session_migrations, "CURRENT_SCHEMA_VERSION", 3)
    monkeypatch.setitem(session_migrations.MIGRATIONS, 1, lambda d: d)  # no step 2 -> 3
    with pytest.raises(session_migrations.SessionMigrationError, match="No migration from schema_version 2"):
        session_migrations.migrate_session_data({"session_id": "s", "title": "t"})


def test_migration_table_reaches_the_current_version_without_gaps() -> None:
    from luna.core.session_migrations import CURRENT_SCHEMA_VERSION, MIGRATIONS

    assert sorted(MIGRATIONS) == list(range(CURRENT_SCHEMA_VERSION))


# ---- 26.3: SESSION_SCHEMA_INVALID separate from SESSION_NOT_FOUND (Requirement 21.5) ---------

SECRET_LIKE = "khách hàng Nguyễn Văn A, 0912345678"  # must never be copied into the error


def _valid_raw(session_id: str) -> dict[str, Any]:
    return json.loads(SessionState(session_id=session_id, title="t").model_dump_json())


def _broken_files() -> list[tuple[str, Any, str]]:
    wrong_type = _valid_raw("bad-1")
    wrong_type["artifacts"] = {"requirement": {"text": SECRET_LIKE}}
    unknown_artifact = _valid_raw("bad-1")
    unknown_artifact["artifacts"] = {"not_an_artifact": SECRET_LIKE}
    missing_title = _valid_raw("bad-1")
    del missing_title["title"]
    bad_enum = _valid_raw("bad-1")
    bad_enum["status"] = SECRET_LIKE
    bad_gate = _valid_raw("bad-1")
    bad_gate["gate_results"] = {"G": {"score": SECRET_LIKE}}
    bad_checkpoint = _valid_raw("bad-1")
    bad_checkpoint["pending_checkpoint"] = {"checkpoint_id": "c", "note": SECRET_LIKE}
    return [
        ("wrong-type", wrong_type, "artifacts.requirement"),
        ("unknown-artifact", unknown_artifact, "artifacts.not_an_artifact"),
        ("missing-title", missing_title, "title"),
        ("bad-enum", bad_enum, "status"),
        ("bad-gate-score", bad_gate, "gate_results.G.score"),
        ("bad-checkpoint", bad_checkpoint, "pending_checkpoint."),
        ("not-json", "{" + SECRET_LIKE, "$"),
        ("json-array", [SECRET_LIKE], "$"),
        ("newer-schema", {**_valid_raw("bad-1"), "schema_version": 99}, "schema_version"),
    ]


@pytest.mark.parametrize(("case", "content", "field"), _broken_files(), ids=[c[0] for c in _broken_files()])
def test_invalid_file_reports_schema_invalid_with_session_id_and_field(
    case: str, content: Any, field: str, tmp_path: Path
) -> None:
    from luna.core.errors import LunaError, SessionNotFoundError, SessionSchemaInvalidError
    from luna.core.persistence import SessionStorage

    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    (tmp_path / "bad-1.json").write_text(text, encoding="utf-8")
    with pytest.raises(SessionSchemaInvalidError) as err:
        SessionStorage(tmp_path).get("bad-1")
    error = err.value
    assert error.code == "SESSION_SCHEMA_INVALID"
    assert isinstance(error, LunaError)
    assert not isinstance(error, (ValueError, SessionNotFoundError)), "never INVALID_SESSION_ID or not-found"
    assert error.details["session_id"] == "bad-1"
    assert error.details["field"].startswith(field), error.details
    assert error.details["errors"] and error.details["error_count"] >= 1
    assert "bad-1" in error.message
    assert SECRET_LIKE not in json.dumps(error.to_dict(), ensure_ascii=False), "file content leaked into the error"
    with pytest.raises(SessionSchemaInvalidError):
        SessionStorage(tmp_path).load("bad-1")


def test_missing_file_reports_not_found(tmp_path: Path) -> None:
    from luna.core.errors import NotFoundError, SessionNotFoundError
    from luna.core.persistence import SessionStorage

    storage = SessionStorage(tmp_path)
    assert storage.get("nope-1") is None
    with pytest.raises(SessionNotFoundError) as err:
        storage.load("nope-1")
    assert err.value.code == "SESSION_NOT_FOUND"
    assert err.value.details == {"session_id": "nope-1"}
    assert isinstance(err.value, NotFoundError)  # handlers of NOT_FOUND still catch it
    storage.save(SessionState(session_id="nope-1", title="t"))
    assert storage.load("nope-1").title == "t"


def test_invalid_session_id_is_still_a_value_error(tmp_path: Path) -> None:
    from luna.core.persistence import SessionStorage

    with pytest.raises(ValueError, match="Invalid session_id"):
        SessionStorage(tmp_path).get("../etc/passwd")


def test_cli_show_distinguishes_broken_file_from_missing_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from luna.cli import app

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    broken = _valid_raw("cli-bad")
    broken["artifacts"] = {"requirement": 5}
    (sessions / "cli-bad.json").write_text(json.dumps(broken), encoding="utf-8")

    bad = CliRunner().invoke(app, ["show", "cli-bad", "--json"])
    assert bad.exit_code == 1, bad.stdout
    error = json.loads(bad.stdout.strip().splitlines()[-1])["error"]
    assert error["code"] == "SESSION_SCHEMA_INVALID"
    assert error["details"]["session_id"] == "cli-bad"
    assert error["details"]["field"] == "artifacts.requirement"

    missing = CliRunner().invoke(app, ["show", "cli-missing", "--json"])
    assert missing.exit_code == 1
    assert json.loads(missing.stdout.strip().splitlines()[-1])["error"]["code"] == "NOT_FOUND"


def test_mcp_session_status_distinguishes_broken_file_from_missing_session(tmp_path: Path) -> None:
    import asyncio

    from luna.adapters.mcp.server import create_mcp_server

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    broken = _valid_raw("mcp-bad")
    broken["gate_results"] = {"G": {"score": "high"}}
    (sessions / "mcp-bad.json").write_text(json.dumps(broken), encoding="utf-8")
    server = create_mcp_server(workspace_root=tmp_path, sessions_dir=sessions, tickets_dir=tmp_path / "tickets")

    async def call(session_id: str) -> dict[str, Any]:
        result = await server.call_tool("luna_session_status", {"session_id": session_id})
        blocks = result[0] if isinstance(result, tuple) else result
        return json.loads(blocks[0].text)

    bad = asyncio.run(call("mcp-bad"))
    assert bad["ok"] is False
    assert bad["error"]["code"] == "SESSION_SCHEMA_INVALID"
    assert bad["error"]["session_id"] == "mcp-bad"
    assert bad["error"]["field"] == "gate_results.G.score"
    missing = asyncio.run(call("mcp-missing"))
    assert missing["error"]["code"] == "NOT_FOUND"


def test_run_on_a_broken_session_file_does_not_overwrite_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Before 26.3 `get()` returned None for a broken file, so `luna run --session-id` started a new session
    and wrote over the old file. Now the run stops with SESSION_SCHEMA_INVALID and the file is untouched."""
    from typer.testing import CliRunner

    from luna.cli import app

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    broken = _valid_raw("run-bad")
    broken["artifacts"] = {"requirement": ["giữ nguyên tệp này"]}
    path = sessions / "run-bad.json"
    path.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf-8")
    before = path.read_bytes()
    result = CliRunner().invoke(app, ["run", "Xây API thanh toán", "--offline-demo", "--session-id", "run-bad"])
    assert result.exit_code == 1, result.stdout
    assert "SESSION_SCHEMA_INVALID" in result.stdout
    assert path.read_bytes() == before


# ---- 26.4: read after write gives an equivalent Session_State (Requirement 21.6) ------------




_text = st.text(max_size=12)
_key = st.text(min_size=1, max_size=8)
_finite = st.floats(allow_nan=False, allow_infinity=False, width=64)
_moment = st.datetimes(
    min_value=datetime(2000, 1, 1), max_value=datetime(2100, 1, 1),
    timezones=st.sampled_from([UTC, timezone(timedelta(hours=7)), timezone(timedelta(hours=-3, minutes=-30))]),
)
_json = st.recursive(
    st.none() | st.booleans() | st.integers(min_value=-(2**63), max_value=2**63 - 1) | _finite | _text,
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(_key, inner, max_size=3),
    max_leaves=8,
)
_json_object = st.dictionaries(_key, _json, max_size=4)


def _opt(strategy: st.SearchStrategy[Any]) -> st.SearchStrategy[Any]:
    return st.none() | strategy


_gate = st.builds(
    GateResult,
    verdict=_opt(st.sampled_from(["PASS", "WARN", "FAIL"])), score=_opt(_finite), threshold=_opt(_finite),
    round=_opt(st.integers(0, 9)), approved=_opt(st.booleans()), trust_level=_opt(_text), verified=_opt(st.booleans()),
    target=_opt(_text), passed=_opt(st.booleans()), tampered_files=_opt(st.lists(_text, max_size=3)),
    unhandled_500_errors=_opt(st.integers(0, 99)),
)
_artifacts = st.builds(
    SessionArtifacts,
    requirement=_opt(_text), synthetic=_opt(st.booleans()), intake_analysis=_opt(_json_object),
    kb_preflight_context=_opt(st.builds(KBPreflightSummary, active_principles_count=st.integers(0, 9))),
    planning_spec=_opt(_json_object), planning_review=_opt(_json_object), independent_review=_opt(_json_object),
    model_diversity=_opt(st.dictionaries(_key, st.builds(
        ModelDiversity, producer=_text, reviewer=_text, diversity_level=_text, is_same_model=st.booleans(), warning=_text,
    ), max_size=2)),
    bezos_door_classification=_opt(st.builds(DoorClassification, door_type=_text, reasons=st.lists(_text, max_size=2))),
    dependency_registry_audit=_opt(st.builds(
        RegistryAuditResult, passed=st.booleans(),
        findings=st.lists(st.builds(PackageAuditFinding, package_name=_text, reason=_text), max_size=2),
    )),
    type1_door_approved=_opt(st.booleans()), breaker_report=_opt(_json_object), live_execution_report=_opt(_json_object),
    baseline_test_dir=_opt(_text), baseline_test_suite_hash=_opt(_text),
    baseline_test_files_map=_opt(st.dictionaries(_key, _text, max_size=3)), baseline_test_signature=_opt(_json_object),
)
_round = st.builds(
    ReworkRoundRecord, phase=_text, round_number=st.integers(0, 9), producer_score=_finite, reviewer_score=_finite,
    approved=st.booleans(), reflexion_note=_text, timestamp=_text,
    critiques=st.lists(st.builds(CritiqueItem, item_id=_text, finding=_text, severity=st.sampled_from(CritiqueSeverity)), max_size=2),
)
_checkpoint = st.builds(
    HITLCheckpoint, checkpoint_id=_text, phase=_text, gate_type=_text, title=_text, description=_text,
    pending=st.booleans(), resolved_action=_opt(st.sampled_from(HITLAction)), resolved_at=_opt(_text),
)
_feedback = st.builds(
    HumanFeedbackEntry, action=_text, actor=_text, checkpoint_id=_text, timestamp=_opt(_text), reason=_opt(_text),
    feedback=_opt(_text), outcome=_opt(_text), identity=_opt(_text), key_fingerprint=_opt(_text),
)
_task = st.builds(
    TaskExecutionRecord, task_id=_key, title=_text, status=st.sampled_from(TaskStatus),
    dependencies=st.lists(_key, max_size=2), evidence_refs=st.lists(_text, max_size=2),
    started_at=_opt(_moment), completed_at=_opt(_moment), updated_at=_moment,
)
_audit = st.builds(AuditLogEntry, timestamp=_text, actor=_text, action=_text, details=_json_object)

session_states = st.builds(
    SessionState,
    session_id=st.from_regex(r"\A[A-Za-z0-9_-]{1,64}\Z"),
    title=_text,
    status=st.sampled_from(PipelineStatus), current_phase=st.sampled_from(PhaseName),
    trust_level=st.sampled_from(SessionTrustLevel),
    ticket_id=_opt(_text), parent_session_id=_opt(_text), superseded_by=_opt(_text), supersede_reason=_text,
    is_synthetic=st.booleans(), created_at=_moment, updated_at=_moment,
    completed_phases=st.lists(_text, max_size=3), spec_version=_text,
    artifacts=_artifacts,
    gate_results=st.dictionaries(_key, _gate, max_size=3),
    rework_history=st.lists(_round, max_size=2),
    pending_checkpoint=_opt(_checkpoint),
    human_feedback_history=st.lists(_feedback, max_size=2),
    task_executions=st.dictionaries(_key, _task, max_size=2),
    audit_log=st.lists(_audit, max_size=3),
)


def _roundtrip(session: SessionState, directory: Path) -> SessionState:
    from luna.core.persistence import SessionStorage

    storage = SessionStorage(directory)
    storage.delete(session.session_id)  # Hypothesis reuses the directory between examples
    storage.save(session)
    loaded = storage.get(session.session_id)
    assert loaded is not None
    return loaded


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
@given(session=session_states)
def test_roundtrip_preserves_valid_session_state(session: SessionState, tmp_path: Path) -> None:
    """Requirement 21.6: for every valid Session_State, save then get gives an equal object.

    `save` stamps `revision` and `schema_version` on the object it was given, so the comparison is with that
    object after the save.
    """
    loaded = _roundtrip(session, tmp_path)
    assert loaded == session
    assert loaded.model_dump(mode="json") == session.model_dump(mode="json")


@pytest.mark.parametrize("path", V030_FILES, ids=[p.stem for p in V030_FILES])
def test_roundtrip_preserves_v030_fixture_sessions(path: Path, tmp_path: Path) -> None:
    """The fixed examples of 21.6: every v0.3.0 fixture, loaded, saved and read back, is equal to itself."""
    session = SessionState.model_validate(json.loads(path.read_text(encoding="utf-8")))
    assert _roundtrip(session, tmp_path) == session


@pytest.mark.parametrize(
    "assign",
    [
        lambda s: s.gate_results.__setitem__("G", GateResult(score=float("nan"))),
        lambda s: setattr(s.artifacts, "intake_analysis", {"weighted_score": float("inf")}),
        lambda s: s.rework_history.append(ReworkRoundRecord(phase="p", round_number=1, reviewer_score=float("nan"))),
    ],
    ids=["gate-score-nan", "artifact-json-inf", "rework-score-nan"],
)
def test_non_finite_floats_are_refused_where_they_are_written(assign: Any) -> None:
    """JSON has no NaN/infinity: Pydantic would write `null`, read back a different value, or (for a required
    score) leave a file that no longer loads. Found by measuring in task 26.4; refused at the point of writing."""
    session = SessionState(session_id="nan-1", title="t")
    with pytest.raises(ValidationError, match="finite"):
        assign(session)


# ---- 26.5: the session keeps ticket ids; ticket content lives in the Ticket_Store (21.7, 21.8) -----

_TICKET_TEXT = {
    "cr_title": "CRTITLE-7f3a hoàn tiền một phần",
    "cr_desc": "CRDESC-7f3a mở rộng webhook",
    "cr_impact": "CRIMPACT-7f3a chỉ đụng TASK-02",
    "cr_reason": "CRREASON-7f3a đảo ngược được",
    "bug_title": "BUGTITLE-7f3a webhook trả 500",
    "bug_desc": "BUGDESC-7f3a chữ ký rỗng",
    "bug_repro": "BUGREPRO-7f3a gửi POST không header",
}
_PLAN = {
    "feature_name": "F", "architecture_overview": "A",
    "tasks_breakdown": [
        {"task_id": "TASK-01", "title": "T1", "layer": "core", "dependencies": [], "acceptance_criteria": ["ok"]},
        {"task_id": "TASK-02", "title": "T2", "layer": "api", "dependencies": [], "acceptance_criteria": ["ok"]},
    ],
}


def _cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    sessions, tickets = tmp_path / "sessions", tmp_path / "tickets"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tickets))
    return sessions, tickets


def _seed_session(sessions: Path, session_id: str) -> None:
    from luna.core.persistence import SessionStorage

    session = SessionState(session_id=session_id, title="t")
    session.artifacts.planning_spec = _PLAN
    SessionStorage(sessions).save(session)


def _invoke(*args: str) -> dict[str, Any]:
    from typer.testing import CliRunner

    from luna.cli import app

    result = CliRunner().invoke(app, [*args, "--json"])
    assert result.exit_code == 0, result.stdout
    return json.loads(result.stdout)


def test_session_file_contains_ticket_ids_not_ticket_content(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """21.7: every ticket command that touches the session leaves ids there, never the ticket's text."""
    sessions, tickets = _cli_env(tmp_path, monkeypatch)
    _seed_session(sessions, "tk-1")
    t = _TICKET_TEXT
    _invoke("task", "init", "tk-1")
# cũ → mới (1B): cũ tạo thẳng CR Type-2 bằng `--door type_2` / `door_type="type_2"`; mới điều đó cần chữ ký người
# duyệt (xem tests/test_door_classification_credential.py). Test này không nói về phân loại, nên lấy CR Type-2 đời cũ.
    cr = _invoke("cr", "create", "--title", t["cr_title"], "--desc", t["cr_desc"], "--session-id", "tk-1",
                 "--affects", "TASK-02")["ticket"]["ticket_id"]
    force_type2_in(tickets, cr)
    _invoke("cr", "assess", cr, "--impact", t["cr_impact"])
    _invoke("cr", "approve", cr, "--reason", t["cr_reason"])
    _invoke("cr", "apply", cr)
    bug = _invoke("bug", "create", "--title", t["bug_title"], "--desc", t["bug_desc"], "--session-id", "tk-1",
                  "--repro", t["bug_repro"], "--severity", "HIGH")["ticket"]["ticket_id"]
    _invoke("task", "block", "tk-1", "TASK-01", "--reason", "chờ sửa lỗi", "--ticket", bug)

    session_text = (sessions / "tk-1.json").read_text(encoding="utf-8")
    ticket_text = "".join(p.read_text(encoding="utf-8") for p in tickets.glob("*.json"))
    for name, text in t.items():
        assert text in ticket_text, f"{name} should be in the Ticket_Store"
        assert text not in session_text, f"{name} was copied into the session file"
    session = json.loads(session_text)
    assert cr in session_text and bug in session_text  # the ids are kept
    assert session["ticket_id"] == cr
    assert session["task_executions"]["TASK-01"]["linked_ticket_ids"] == [bug]
    assert {"ticket_id": cr, "spec_version": "1.1", "affected_task_ids": ["TASK-02"]} in [
        e["details"] for e in session["audit_log"] if e["action"] == "CR_APPLIED"
    ]


@pytest.mark.parametrize("path", V030_FILES, ids=[p.stem for p in V030_FILES])
def test_v030_session_files_hold_ticket_ids_not_ticket_content(path: Path) -> None:
    """Measured for 26.5: Luna v0.3.0 never wrote ticket content into a session either."""
    session_text = path.read_text(encoding="utf-8")
    for ticket_file in sorted((FIXTURES_V030 / "tickets").glob("*.json")):
        ticket = json.loads(ticket_file.read_text(encoding="utf-8"))
        for field in ("title", "description", "impact_summary", "decision_reason", "repro_steps"):
            value = ticket.get(field)
            if value:
                assert value not in session_text, f"{ticket_file.stem}.{field} found in {path.name}"


def test_no_session_write_reads_ticket_content() -> None:
    """Static guard for 21.7: no statement that writes into a session reads a ticket's text fields."""
    import ast

    ticket_names = {"cr", "bug", "ticket", "created", "linked", "change_request"}
    content = {"title", "description", "impact_summary", "decision_reason", "repro_steps", "history",
               "model_dump", "model_dump_json", "decision_claimed_name", "human_signoff_ref"}
    session_lists = {"audit_log", "human_feedback_history", "rework_history"}

    def writes_session(node: ast.AST) -> bool:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            func = node.func
            if func.attr == "log_action":
                return True
            return func.attr in ("append", "extend") and isinstance(func.value, ast.Attribute) and func.value.attr in session_lists
        if isinstance(node, ast.Assign):
            return any(
                any(part in ast.unparse(t) for part in (".artifacts", ".task_executions", ".gate_results"))
                or ast.unparse(t).endswith(".ticket_id")
                for t in node.targets
            )
        return False

    offenders, writes = [], 0
    for path in sorted((Path(__file__).parents[1] / "luna").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not writes_session(node):
                continue
            writes += 1
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Attribute) and sub.attr in content
                        and isinstance(sub.value, ast.Name) and sub.value.id in ticket_names):
                    offenders.append(f"{path.name}:{node.lineno} {ast.unparse(sub)}")
    assert writes >= 50, "the scan found too few session writes; the patterns no longer match the code"
    assert offenders == []


def test_show_and_mcp_session_status_read_tickets_from_ticket_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """21.8: change the ticket in the Ticket_Store after the session was saved; both outputs show the new text."""
    import asyncio

    from luna.adapters.mcp.server import create_mcp_server
    from luna.core.tickets import TicketStorage

    sessions, tickets = _cli_env(tmp_path, monkeypatch)
    _seed_session(sessions, "tk-2")
    cr = _invoke("cr", "create", "--title", "Tiêu đề cũ", "--desc", "Mô tả cũ", "--session-id", "tk-2")["ticket"]["ticket_id"]
    session_before = (sessions / "tk-2.json").read_bytes()

    store = TicketStorage(tickets)
    stored = store.get(cr)
    assert stored is not None
    store.save(stored.model_copy(update={"title": "Tiêu đề MỚI sau khi lưu phiên", "description": "Mô tả MỚI"}))
    assert (sessions / "tk-2.json").read_bytes() == session_before  # the session itself did not change

    shown = _invoke("show", "tk-2")
    assert [(t["ticket_id"], t["title"], t["description"]) for t in shown["open_tickets"]] == [
        (cr, "Tiêu đề MỚI sau khi lưu phiên", "Mô tả MỚI")
    ]

    server = create_mcp_server(workspace_root=tmp_path, sessions_dir=sessions, tickets_dir=tickets)
    result = asyncio.run(server.call_tool("luna_session_status", {"session_id": "tk-2"}))
    blocks = result[0] if isinstance(result, tuple) else result
    status = json.loads(blocks[0].text)
    assert [(t["ticket_id"], t["title"], t["description"]) for t in status["data"]["open_tickets"]] == [
        (cr, "Tiêu đề MỚI sau khi lưu phiên", "Mô tả MỚI")
    ]


# ---- 26.5 / 21.9: no Luna version stored a ticket copy in a session (Owner choice A, 2026-12-05) ----

# Every artifact key any commit of luna/ ever assigned (`git log -p --all -G 'artifacts\['`, measured 2026-12-05
# at 7295629 with tmp/wc_26_5_keys.py). Kept as a literal because CI checks out a shallow clone.
ARTIFACT_KEYS_EVER_WRITTEN = frozenset({
    "baseline_test_dir", "baseline_test_files_map", "baseline_test_signature", "baseline_test_suite_hash",
    "bezos_door_classification", "breaker_report", "dependency_registry_audit", "independent_review",
    "intake_analysis", "kb_preflight_context", "live_execution_report", "model_diversity", "planning_review",
    "planning_spec", "requirement", "synthetic", "type1_door_approved",
})


def test_no_artifact_key_ever_written_holds_a_ticket_copy() -> None:
    """21.9 has no real input: no artifact key of any version is a ticket copy, and every one is declared."""
    assert not any(word in key for key in ARTIFACT_KEYS_EVER_WRITTEN for word in ("ticket", "cr", "bug"))
    assert ARTIFACT_KEYS_EVER_WRITTEN == set(SessionArtifacts.model_fields)


@pytest.mark.parametrize("key", ["ticket", "tickets", "change_request", "linked_cr"])
def test_session_file_with_a_ticket_copy_is_refused_not_kept(key: str, tmp_path: Path) -> None:
    """A session file carrying a ticket copy (hand-edited, or from a Luna outside this history) cannot be read
    with a divergent copy silently kept: it reports SESSION_SCHEMA_INVALID naming the key, and the
    Ticket_Store stays the only source of ticket content (Requirement 21.7, 21.9; Owner choice A)."""
    from luna.core.errors import SessionSchemaInvalidError
    from luna.core.persistence import SessionStorage

    raw = _valid_raw("copy-1")
    raw["artifacts"] = {key: {"ticket_id": "CR-001", "title": "Bản sao lệch", "description": "khác Ticket_Store"}}
    (tmp_path / "copy-1.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(SessionSchemaInvalidError) as err:
        SessionStorage(tmp_path).get("copy-1")
    assert err.value.details["field"] == f"artifacts.{key}"
    assert "Bản sao lệch" not in json.dumps(err.value.to_dict(), ensure_ascii=False)
