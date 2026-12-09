"""Requirement 20.2, 20.4: the same input through Luna_CLI and Luna_MCP_Server gives the same state change
and the same error code (task 25.4).

Each operation runs twice on identical preconditions: once as `luna ... --json`, once through the MCP
service. The resulting tickets and session are compared after dropping what is channel identity or
time (actor, entry point, channel, timestamps, revision): Owner decision 2A (2026-12-05) lets the actor
label differ per channel.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.adapters.mcp.server import LunaMCPService
from luna.application.governance import GovernanceService
from luna.cli import app
from luna.core.errors import LunaError
from luna.core.persistence import SessionStorage
from luna.core.state import SessionState
from luna.core.tickets import TicketStorage
from tests.approval_fakes import HmacFakeApprover
from tests.test_errors import CLASSES
from tests.ticket_helpers import create_type2_cr

SID = "par-1"
PLAN = {
    "feature_name": "F",
    "architecture_overview": "A",
    "tasks_breakdown": [
        {"task_id": "TASK-01", "title": "Core", "layer": "core", "dependencies": [], "acceptance_criteria": ["ok"]},
        {"task_id": "TASK-02", "title": "API", "layer": "api", "dependencies": ["TASK-01"], "acceptance_criteria": []},
    ],
}
# keys that name the channel or the moment, not the state (decision 2A)
VOLATILE = {"actor", "entry_point", "channel", "approval_channel", "timestamp", "created_at", "updated_at",
            "revision", "resolved_at", "started_at", "completed_at", "decided_at", "blocked_at"}


@dataclass
class Side:
    root: Path
    sessions: SessionStorage = field(init=False)
    tickets: TicketStorage = field(init=False)

    def __post_init__(self) -> None:
        self.sessions = SessionStorage(self.root / "sessions")
        self.tickets = TicketStorage(self.root / "tickets")
        session = SessionState(session_id=SID, title="t")
        session.artifacts.planning_spec = PLAN
        self.sessions.save(session)

    def service(self) -> GovernanceService:
        return GovernanceService(session_storage=self.sessions, ticket_storage=self.tickets)

    def snapshot(self, extra: frozenset[str] = frozenset()) -> dict[str, Any]:
        tickets = {t.ticket_id: t.model_dump(mode="json") for t in self.tickets.list_tickets()}
        session = self.sessions.get(SID)
        state = session.model_dump(mode="json") if session else None
        return _strip({"tickets": tickets, "session": state}, VOLATILE | extra)


def _strip(value: Any, drop: set[str] | frozenset[str]) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v, drop) for k, v in value.items() if k not in drop}
    if isinstance(value, list):
        return [_strip(v, drop) for v in value]
    return value


@pytest.fixture
def sides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Side, Side, LunaMCPService]:
    cli, mcp = Side(tmp_path / "cli"), Side(tmp_path / "mcp")
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(cli.root / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(cli.root / "tickets"))
    monkeypatch.delenv("LUNA_APPROVAL_TOKEN", raising=False)
    # nobody types a passphrase: a Type-1 approval through the CLI has no credential, as through MCP
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: HmacFakeApprover(unavailable=True))
    service = LunaMCPService(workspace_root=tmp_path, sessions_dir=mcp.root / "sessions", tickets_dir=mcp.root / "tickets")
    return cli, mcp, service


def _cli(args: list[str]) -> dict[str, Any]:
    res = CliRunner().invoke(app, [*args, "--json"])
    out = res.stdout
    assert "{" in out, res.output
    return json.loads(out[out.index("{") :])


# ---- preconditions (run identically on both sides through the service) ---------------------------------
def _none(s: GovernanceService) -> None:
    return None


# cũ → mới (1B): cũ `create_cr(door_type="type_2")` tạo thẳng CR Type-2 ở cả hai kênh; mới điều đó cần chữ ký người
# duyệt (hai kênh đều từ chối, xem op "cr-create-type2-denied"), nên precondition lấy một CR Type-2 đời cũ.
def _new_cr(s: GovernanceService, door: str) -> None:
    if door == "type_2":
        # signed: a Type-2 CR without a classification signature is approvable on the CLI only (1a), so the parity
        # precondition is the signed kind both channels treat alike.
        create_type2_cr(s, "Rate limit", "60 req/min", signed=True)
    else:
        s.create_cr("Rate limit", "60 req/min", door_type=door)


def _cr(door: str) -> Callable[[GovernanceService], None]:
    return lambda s: (_new_cr(s, door), None)[1]


def _assessed(door: str) -> Callable[[GovernanceService], None]:
    def setup(s: GovernanceService) -> None:
        _new_cr(s, door)
        s.assess_cr("CR-001", "gateway")
    return setup


def _approved(s: GovernanceService) -> None:
    _assessed("type_2")(s)
    s.approve_cr("CR-001", "ok")


def _bug(*steps: str) -> Callable[[GovernanceService], None]:
    def setup(s: GovernanceService) -> None:
        s.create_bug("Crash", "NPE on login")
        if "triage" in steps:
            s.triage_bug("BUG-001", severity="high")
        if "start" in steps:
            s.start_bug("BUG-001")
        if "verify" in steps:
            s.verify_bug("BUG-001", "pytest: 3 passed")
    return setup


def _tasks(*started: str) -> Callable[[GovernanceService], None]:
    def setup(s: GovernanceService) -> None:
        s.init_tasks(SID)
        for task_id in started:
            s.start_task(SID, task_id)
    return setup


@dataclass(frozen=True)
class Op:
    id: str
    setup: Callable[[GovernanceService], None]
    cli: list[str]
    mcp: tuple[str, dict[str, Any]]
    # Fields that differ by channel on purpose, checked by the op's own test (see Requirement 4).
    channel_specific: frozenset[str] = frozenset()


def T(kind: str, action: str, **kw: Any) -> tuple[str, dict[str, Any]]:
    return ("ticket", {"ticket_kind": kind, "action": action, **kw})


def K(action: str, **kw: Any) -> tuple[str, dict[str, Any]]:
    return ("task", {"session_id": SID, "action": action, **kw})


OPS: list[Op] = [
    # --- CR
    Op("cr-create", _none, ["cr", "create", "--title", "T", "--desc", "D", "--session-id", SID],
       T("cr", "create", title="T", description="D", session_id=SID)),
    # 1B: both channels refuse to create a CR as Type-2 (its signature is bound to the id), with the same code.
    Op("cr-create-type2-denied", _none,
       ["cr", "create", "--title", "T", "--desc", "D", "--door", "type_2", "--session-id", SID],
       T("cr", "create", title="T", description="D", door_type="type_2", session_id=SID)),
    # 1B: lowering a Type-1 CR to Type-2 is refused on both channels (CLI without a credential: APPROVER_UNAVAILABLE;
    # MCP: ENTRY_POINT_FORBIDDEN). Code and state are the same.
    Op("cr-assess-type2-denied", _cr("type_1"), ["cr", "assess", "CR-001", "--impact", "gw", "--door", "type_2"],
       T("cr", "assess", ticket_id="CR-001", impact_summary="gw", door_type="type_2"), frozenset({"denial_reason"})),
    Op("cr-create-bad-door", _none, ["cr", "create", "--title", "T", "--desc", "D", "--door", "type_9"],
       T("cr", "create", title="T", description="D", door_type="type_9")),
    Op("cr-assess-keeps-door", _cr("type_2"), ["cr", "assess", "CR-001", "--impact", "gw"],
       T("cr", "assess", ticket_id="CR-001", impact_summary="gw")),  # BL-01 (decision 4A)
    Op("cr-assess-type1", _cr("type_1"), ["cr", "assess", "CR-001", "--impact", "db"],
       T("cr", "assess", ticket_id="CR-001", impact_summary="db")),
    Op("cr-assess-missing", _none, ["cr", "assess", "CR-404", "--impact", "x"],
       T("cr", "assess", ticket_id="CR-404", impact_summary="x")),
    Op("cr-approve-type2", _assessed("type_2"), ["cr", "approve", "CR-001", "--reason", "ok"],
       T("cr", "approve", ticket_id="CR-001", reason="ok")),
    # The reason differs by design: MCP is always ENTRY_POINT_FORBIDDEN for Type-1 (Requirement 4); the CLI
    # without a credential is APPROVER_UNAVAILABLE. Code and state are the same.
    Op("cr-approve-type1-denied", _assessed("type_1"), ["cr", "approve", "CR-001", "--reason", "agent"],
       T("cr", "approve", ticket_id="CR-001", reason="agent"), frozenset({"denial_reason"})),
    Op("cr-reject", _assessed("type_2"), ["cr", "reject", "CR-001", "--reason", "no"],
       T("cr", "reject", ticket_id="CR-001", reason="no")),
    Op("cr-reject-after-approve", _approved, ["cr", "reject", "CR-001", "--reason", "late"],
       T("cr", "reject", ticket_id="CR-001", reason="late")),
    Op("cr-apply", _approved, ["cr", "apply", "CR-001", "--spec-version", "2.0"],
       T("cr", "apply", ticket_id="CR-001", spec_version="2.0")),
    Op("cr-apply-unapproved", _cr("type_2"), ["cr", "apply", "CR-001"], T("cr", "apply", ticket_id="CR-001")),
    Op("cr-list", _approved, ["cr", "list", "--session-id", SID], T("cr", "list", session_id=SID)),
    Op("cr-show", _cr("type_2"), ["cr", "show", "CR-001"], T("cr", "show", ticket_id="CR-001")),
    Op("cr-show-missing", _none, ["cr", "show", "CR-404"], T("cr", "show", ticket_id="CR-404")),
    # --- BUG
    Op("bug-create", _none, ["bug", "create", "--title", "T", "--desc", "D", "--severity", "high"],
       T("bug", "create", title="T", description="D", severity="high")),
    Op("bug-create-bad-severity", _none, ["bug", "create", "--title", "T", "--desc", "D", "--severity", "urgent"],
       T("bug", "create", title="T", description="D", severity="urgent")),
    Op("bug-triage", _bug(), ["bug", "triage", "BUG-001", "--severity", "critical", "--root-cause", "race"],
       T("bug", "triage", ticket_id="BUG-001", severity="critical", root_cause="race")),
    Op("bug-start", _bug("triage"), ["bug", "start", "BUG-001"], T("bug", "start", ticket_id="BUG-001")),
    Op("bug-start-untriaged", _bug(), ["bug", "start", "BUG-001"], T("bug", "start", ticket_id="BUG-001")),
    Op("bug-verify", _bug("triage", "start"), ["bug", "verify", "BUG-001", "--evidence", "pytest ok"],
       T("bug", "verify", ticket_id="BUG-001", evidence="pytest ok")),
    Op("bug-verify-no-evidence", _bug("triage", "start"), ["bug", "verify", "BUG-001", "--evidence", " "],
       T("bug", "verify", ticket_id="BUG-001", evidence=" ")),
    Op("bug-close", _bug("triage", "start", "verify"), ["bug", "close", "BUG-001"], T("bug", "close", ticket_id="BUG-001")),
    Op("bug-list", _bug(), ["bug", "list", "--severity", "medium"], T("bug", "list", severity="medium")),
    Op("bug-show-missing", _none, ["bug", "show", "BUG-404"], T("bug", "show", ticket_id="BUG-404")),
    # --- TASK
    Op("task-init", _none, ["task", "init", SID], K("init")),
    Op("task-init-missing-session", _none, ["task", "init", "nope"], ("task", {"session_id": "nope", "action": "init"})),
    Op("task-add", _tasks(), ["task", "add", SID, "--id", "TASK-09", "--title", "Docs", "--dep", "TASK-01"],
       K("add", task_id="TASK-09", title="Docs", dependencies=["TASK-01"])),
    Op("task-add-bad-dep", _tasks(), ["task", "add", SID, "--id", "TASK-09", "--title", "X", "--dep", "NOPE"],
       K("add", task_id="TASK-09", title="X", dependencies=["NOPE"])),
    Op("task-list", _tasks(), ["task", "list", SID], K("list")),
    Op("task-start", _tasks(), ["task", "start", SID, "TASK-01"], K("start", task_id="TASK-01")),
    Op("task-start-blocked-by-dep", _tasks(), ["task", "start", SID, "TASK-02"], K("start", task_id="TASK-02")),
    Op("task-done", _tasks("TASK-01"), ["task", "done", SID, "TASK-01", "--evidence", "pytest ok"],
       K("done", task_id="TASK-01", evidence="pytest ok")),
    Op("task-done-no-evidence", _tasks("TASK-01"), ["task", "done", SID, "TASK-01", "--evidence", " "],
       K("done", task_id="TASK-01", evidence=" ")),
    Op("task-block", _tasks(), ["task", "block", SID, "TASK-02", "--reason", "waits"],
       K("block", task_id="TASK-02", reason="waits")),
]


def _mcp(service: LunaMCPService, call: tuple[str, dict[str, Any]]) -> dict[str, Any]:
    kind, kwargs = call
    kw = dict(kwargs)
    if kind == "ticket":
        raw = service.ticket_manage(kw.pop("ticket_kind"), kw.pop("action"), **kw)
    else:
        raw = service.task_update(kw.pop("session_id"), kw.pop("action"), **kw)
    return json.loads(raw)


def _code(payload: dict[str, Any]) -> str | None:
    return None if payload["ok"] else payload["error"]["code"]


@pytest.mark.parametrize("op", OPS, ids=[o.id for o in OPS])
def test_same_input_yields_same_state_change_and_error_code(op: Op, sides) -> None:
    cli_side, mcp_side, service = sides
    op.setup(cli_side.service())
    op.setup(mcp_side.service())
    assert cli_side.snapshot() == mcp_side.snapshot()  # identical starting point

    cli_out = _cli(op.cli)
    mcp_out = _mcp(service, op.mcp)

    assert _code(cli_out) == _code(mcp_out), (cli_out, mcp_out)
    assert cli_side.snapshot(op.channel_specific) == mcp_side.snapshot(op.channel_specific)


def test_type1_denial_reason_names_the_channel(sides) -> None:
    cli_side, mcp_side, service = sides
    for side in (cli_side, mcp_side):
        _assessed("type_1")(side.service())
    cli_out = _cli(["cr", "approve", "CR-001", "--reason", "agent"])
    mcp_out = _mcp(service, T("cr", "approve", ticket_id="CR-001", reason="agent"))
    assert cli_out["error"]["reason"] == "APPROVER_UNAVAILABLE"
    assert mcp_side.tickets.get_cr("CR-001").history[-1]["details"]["denial_reason"] == "ENTRY_POINT_FORBIDDEN"
    assert mcp_out["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"


def test_the_table_covers_every_shared_operation() -> None:
    covered = {(o.mcp[1].get("ticket_kind", "task"), o.mcp[1]["action"]) for o in OPS}
    expected = set(GovernanceService.TICKET_ACTIONS) | {("task", a) for a in GovernanceService.TASK_ACTIONS}
    assert expected <= covered
    # each group has error cases too (ids name them: bad, missing, denied, after, un..., no-..., blocked)
    markers = ("bad", "missing", "denied", "after", "unapproved", "untriaged", "no-evidence", "blocked")
    errors = [o.id for o in OPS if any(m in o.id for m in markers)]
    for group in ("cr-", "bug-", "task-"):
        assert sum(e.startswith(group) for e in errors) >= 3, group


def test_bl01_mcp_assess_without_door_keeps_type2(sides) -> None:
    """Before task 25.4 the MCP default `door_type="type_1"` turned a Type-2 CR into Type-1 (BL-01)."""
    _, mcp_side, service = sides
    create_type2_cr(mcp_side.service(), "T", "D")  # cũ → mới (1B): xem chú thích đầu phần precondition
    out = _mcp(service, T("cr", "assess", ticket_id="CR-001", impact_summary="gw"))
    assert out["ok"] and out["data"]["ticket"]["door_type"] == "type_2"
    assert out["data"]["ticket"]["status"] == "IMPACT_ASSESSED"
    explicit = _mcp(service, T("cr", "create", title="T2", description="D", door_type="type_1"))
    assert explicit["data"]["ticket"]["door_type"] == "type_1"
    default = _mcp(service, T("cr", "create", title="T3", description="D"))
    assert default["data"]["ticket"]["door_type"] == "type_1"  # create still defaults to Type-1 in both


@pytest.mark.parametrize("raw", ["type_1", "TYPE_1", "  Type_1  ", "\ttype_1\n"])
def test_enum_parsing_is_identical_in_both_adapters(raw: str, sides) -> None:
    # cũ → mới (1B): cũ kiểm bốn cách viết của type_2; type_2 nay bị từ chối khi tạo, nên kiểm type_1 ở đây
    # và cách viết của type_2 ở test kế tiếp (cả hai kênh cùng từ chối, nghĩa là đã đọc ra type_2).
    cli_side, mcp_side, service = sides
    cli_out = _cli(["cr", "create", "--title", "T", "--desc", "D", "--door", raw])
    mcp_out = _mcp(service, T("cr", "create", title="T", description="D", door_type=raw))
    assert cli_out["ticket"]["door_type"] == mcp_out["data"]["ticket"]["door_type"] == "type_1"


@pytest.mark.parametrize("raw", ["type_2", "TYPE_2", "  Type_2  ", "\ttype_2\n"])
def test_type2_spellings_are_read_the_same_and_refused_the_same(raw: str, sides) -> None:
    _, _, service = sides
    cli_out = _cli(["cr", "create", "--title", "T", "--desc", "D", "--door", raw])
    mcp_out = _mcp(service, T("cr", "create", title="T", description="D", door_type=raw))
    assert _code(cli_out) == _code(mcp_out) == "HUMAN_APPROVAL_REQUIRED"


@pytest.mark.parametrize("raw", [" HIGH ", "high", "High"])
def test_severity_parsing_is_identical_in_both_adapters(raw: str, sides) -> None:
    _, _, service = sides
    cli_out = _cli(["bug", "create", "--title", "T", "--desc", "D", "--severity", raw])
    mcp_out = _mcp(service, T("bug", "create", title="T", description="D", severity=raw))
    assert cli_out["ticket"]["severity"] == mcp_out["data"]["ticket"]["severity"] == "HIGH"


@pytest.mark.parametrize("raw", ["type_9", "", "type 2"])
def test_invalid_enum_gives_the_same_code_in_both_adapters(raw: str, sides) -> None:
    _, _, service = sides
    cli_out = _cli(["cr", "create", "--title", "T", "--desc", "D", "--door", raw])
    mcp_out = _mcp(service, T("cr", "create", title="T", description="D", door_type=raw or "  "))
    assert _code(cli_out) == _code(mcp_out) == "VALIDATION_ERROR"


def test_only_one_parse_enum_is_left() -> None:
    import ast

    import luna

    root = Path(luna.__file__).parent
    defs = [
        f"{p.relative_to(root).as_posix()}:{n.name}"
        for p in root.rglob("*.py")
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8-sig")))
        if isinstance(n, ast.FunctionDef) and n.name in ("_parse_enum", "parse_enum")
    ]
    assert defs == ["application/parsing.py:parse_enum"]
# ---- 27.4: the MCP server reports the same catalog code as the CLI (Requirement 22.4, 22.5) ----------


def _mcp_call(tmp_path: Path, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    import asyncio

    from luna.adapters.mcp.server import create_mcp_server

    server = create_mcp_server(workspace_root=tmp_path, sessions_dir=tmp_path / "sessions", tickets_dir=tmp_path / "tickets")
    result = asyncio.run(server.call_tool(tool, arguments))
    blocks = result[0] if isinstance(result, tuple) else result
    return json.loads(blocks[0].text)


@pytest.mark.parametrize("cls", CLASSES, ids=[c.__name__ for c in CLASSES])
def test_cli_and_mcp_return_same_code_for_same_domain_error(
    cls: type[LunaError], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same exception, raised below the adapters, has the same code in `luna cr show --json` and in the
    MCP tool `luna_ticket_manage` (a catalog error keeps its code and its details in both)."""
    from luna.application.governance import GovernanceService

    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    error = cls(f"{cls.code}: raised for the parity test", details={"ticket_id": "CR-001"})

    def boom(self: GovernanceService, *args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(GovernanceService, "show_cr", boom)
    cli = CliRunner().invoke(app, ["cr", "show", "CR-001", "--json"])
    mcp = _mcp_call(tmp_path, "luna_ticket_manage", {"ticket_kind": "cr", "action": "show", "ticket_id": "CR-001"})
    cli_error = json.loads(cli.stdout)["error"]
    assert cli.exit_code == 1
    assert mcp["ok"] is False
    assert cli_error["code"] == mcp["error"]["code"] == cls.code
    if cls.code != "HUMAN_APPROVAL_REQUIRED":  # the Type-1 envelope has its own fields (checkpoint_id, status, role)
        assert mcp["error"]["ticket_id"] == "CR-001"  # details are spread into the MCP error object
        assert cli_error["details"]["ticket_id"] == "CR-001"


@pytest.mark.parametrize(
    ("exc", "code"),
    [(ValueError("bad value"), "VALIDATION_ERROR"), (RuntimeError("boom"), "INTERNAL_ERROR"), (KeyError("k"), "INTERNAL_ERROR")],
    ids=["ValueError", "RuntimeError", "KeyError"],
)
def test_cli_and_mcp_return_same_code_for_an_exception_outside_the_domain(
    exc: Exception, code: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from luna.application.governance import GovernanceService

    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))

    def boom(self: GovernanceService, *args: object, **kwargs: object) -> None:
        raise exc

    monkeypatch.setattr(GovernanceService, "show_cr", boom)
    cli = CliRunner().invoke(app, ["cr", "show", "CR-001", "--json"])
    mcp = _mcp_call(tmp_path, "luna_ticket_manage", {"ticket_kind": "cr", "action": "show", "ticket_id": "CR-001"})
    assert json.loads(cli.stdout)["error"]["code"] == mcp["error"]["code"] == code


def test_mcp_has_no_error_code_of_its_own_left_for_unexpected_failures() -> None:
    """The three self-made catch-all codes are gone from the MCP server."""
    source = (Path(__file__).resolve().parents[1] / "luna" / "adapters" / "mcp" / "server.py").read_text(encoding="utf-8")
    for retired in ("TOOL_EXECUTION_ERROR", "KB_SEARCH_ERROR", "WORKSPACE_CONFINEMENT_ERROR"):
        assert retired not in source
