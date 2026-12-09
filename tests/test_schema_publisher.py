"""Requirement 29: the JSON Schema of every `--json` output, of the error object and of Session_State.

29.1 and 29.4: `luna schema` covers every command with `--json` (found by walking the Typer app), the error object and
Session_State, each with its schema version. 29.5: the copy in `schemas/` equals a fresh generation. 29.2 and 29.3 are
checked against real output and real session files further down.
"""
from __future__ import annotations

import ast
import inspect
import json
import shutil
import textwrap
from pathlib import Path

import pytest
from typer.main import get_command
from typer.testing import CliRunner

from luna.adapters.cli.output_models import COMMAND_OUTPUTS, OUTPUT_SCHEMA_VERSION
from luna.adapters.cli.schema_publisher import (
    ERROR_FILE,
    INDEX_FILE,
    SCHEMA_VERSION_KEY,
    SESSION_FILE,
    build_schema_documents,
    command_file,
    schema_drift,
    write_schema_documents,
)
from luna.cli import app
from luna.core.session_migrations import CURRENT_SCHEMA_VERSION

REPO = Path(__file__).resolve().parent.parent
SCHEMAS = REPO / "schemas"


def _leaf_commands(group, prefix=()):
    for name, command in sorted(group.commands.items()):
        path = (*prefix, name)
        if hasattr(command, "commands"):
            yield from _leaf_commands(command, path)
        else:
            yield " ".join(path), command


def json_commands() -> dict[str, object]:
    """Every Luna_CLI command that has a `--json` option, by walking the parameters of the Typer app."""
    return {
        name: command
        for name, command in _leaf_commands(get_command(app))
        if any("--json" in getattr(param, "opts", ()) for param in command.params)
    }


# ---- 29.1, 29.4 -------------------------------------------------------------------------------------------


def test_schema_covers_every_json_command_error_object_and_session_state() -> None:
    """29.1: one schema per command with `--json` (no more, no less), plus the error object and Session_State."""
    commands = json_commands()
    assert len(commands) >= 30
    assert set(commands) == set(COMMAND_OUTPUTS), (
        f"no output model: {sorted(set(commands) - set(COMMAND_OUTPUTS))}; "
        f"stale: {sorted(set(COMMAND_OUTPUTS) - set(commands))}"
    )
    documents = build_schema_documents()
    for command in commands:
        assert command_file(command) in documents, command
    assert {ERROR_FILE, SESSION_FILE, INDEX_FILE} <= set(documents)
    assert len(documents) == len(commands) + 3
    index = documents[INDEX_FILE]
    assert index["commands"] == {c: command_file(c) for c in sorted(commands)}
    # every command schema can describe the shared error object as well as its own success shape
    for command in commands:
        refs = json.dumps(documents[command_file(command)])
        assert "ErrorEnvelope" in refs, command
    session = documents[SESSION_FILE]
    assert {"session_id", "status", "artifacts", "schema_version", "revision"} <= set(session["properties"])


def test_every_schema_carries_schema_version() -> None:
    """29.4: every published document states its schema version."""
    documents = build_schema_documents()
    for name, document in documents.items():
        assert isinstance(document.get(SCHEMA_VERSION_KEY), int), name
    assert documents[SESSION_FILE][SCHEMA_VERSION_KEY] == CURRENT_SCHEMA_VERSION
    assert documents[ERROR_FILE][SCHEMA_VERSION_KEY] == OUTPUT_SCHEMA_VERSION
    for command in COMMAND_OUTPUTS:
        document = documents[command_file(command)]
        assert document[SCHEMA_VERSION_KEY] == OUTPUT_SCHEMA_VERSION
        assert document["$schema"].startswith("https://json-schema.org/") and document["title"] == f"luna {command} --json"


_EMIT_NAMES = {"emit_model", "_emit", "_emit_ticket", "_emit_error", "_fail", "_fail_with", "_reject", "_print_error"}
_FORBIDDEN = {"emit_json", "dumps"}  # a dict printed without a model


def test_json_commands_print_only_through_output_models() -> None:
    """29.2 (structure): the callback of a `--json` command never prints a JSON dict itself; it goes through a model
    (`emit_model` or a helper that builds one). The helpers are checked to build a model too."""
    offenders: list[str] = []
    for name, command in json_commands().items():
        callback = command.callback
        while hasattr(callback, "__wrapped__"):
            callback = callback.__wrapped__
        tree = ast.parse(textwrap.dedent(inspect.getsource(callback)))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                called = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
                if called in _FORBIDDEN:
                    offenders.append(f"{name}: {called}")
    assert offenders == []
    # JSON text is produced in two places only: the emitter, and the publisher writing schema files.
    cli_dir = REPO / "luna" / "adapters" / "cli"
    allowed = {"json_output.py", "schema_publisher.py", "output_models.py"}  # output_models: text form of `details`
    for path in [REPO / "luna" / "cli.py", *sorted(cli_dir.glob("*.py"))]:
        if path.name in allowed:
            continue
        source = path.read_text(encoding="utf-8")
        assert "emit_json(" not in source and "json.dumps(" not in source, path.name


# ---- 29.5 ---------------------------------------------------------------------------------------------------


def test_committed_schemas_match_generated() -> None:
    """29.5: `schemas/` in the repository equals what `luna schema` generates from the code now."""
    assert SCHEMAS.is_dir(), "run `luna schema` and commit schemas/"
    assert schema_drift(SCHEMAS) == []


def test_schema_drift_is_reported_for_a_changed_missing_or_extra_file(tmp_path: Path) -> None:
    """29.5: the comparison catches a changed schema, a missing one and an unexpected one (in a temporary copy)."""
    copy = tmp_path / "schemas"
    shutil.copytree(SCHEMAS, copy)
    assert schema_drift(copy) == []

    target = copy / command_file("cr show")
    document = json.loads(target.read_text(encoding="utf-8"))
    document["$defs"]["ErrorObject"]["properties"]["code"]["type"] = "integer"
    target.write_text(json.dumps(document), encoding="utf-8")
    (copy / command_file("task list")).unlink()
    (copy / "cli" / "ghost.schema.json").write_text("{}", encoding="utf-8")
    (copy / ERROR_FILE).write_text("not json", encoding="utf-8")

    drift = schema_drift(copy)
    assert f"changed: {command_file('cr show')}" in drift
    assert f"missing: {command_file('task list')}" in drift
    assert "unexpected: cli/ghost.schema.json" in drift
    assert f"changed: {ERROR_FILE} (not valid JSON)" in drift


def test_crlf_checkout_is_not_drift(tmp_path: Path) -> None:
    """A checkout with CRLF line ends (git autocrlf on Windows) holds the same schemas: no drift."""
    copy = tmp_path / "schemas"
    write_schema_documents(copy)
    for path in copy.rglob("*.json"):
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert schema_drift(copy) == []


def test_luna_schema_command_writes_and_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`luna schema --out` writes the documents, `--check` exits 0 when they match and 1 with the list when not."""
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    out = tmp_path / "published"
    written = runner.invoke(app, ["schema", "--out", str(out)])
    assert written.exit_code == 0, written.stdout
    assert {p.relative_to(out).as_posix() for p in out.rglob("*.json")} == set(build_schema_documents())
    assert runner.invoke(app, ["schema", "--check", "--out", str(out)]).exit_code == 0
    (out / SESSION_FILE).unlink()
    stale = out / "cli" / "old-command.schema.json"
    stale.write_text("{}", encoding="utf-8")
    checked = runner.invoke(app, ["schema", "--check", "--out", str(out)])
    assert checked.exit_code == 1
    assert f"missing: {SESSION_FILE}" in checked.stdout and "unexpected: cli/old-command.schema.json" in checked.stdout
    rewritten = runner.invoke(app, ["schema", "--out", str(out)])
    assert rewritten.exit_code == 0 and not stale.exists(), "a schema that no longer exists is removed"
    assert schema_drift(out) == []

# ---- 29.2: the output of every command validates against its published schema -------------------------------

from collections.abc import Callable  # noqa: E402
from dataclasses import dataclass  # noqa: E402

from luna.adapters.approval import wiring  # noqa: E402
from luna.adapters.cli.output_models import (  # noqa: E402
    CapabilityRejectEnvelope,
    DocsErrorOutput,
    ErrorEnvelope,
)
from luna.adapters.cli.schema_publisher import validate_output  # noqa: E402
from luna.application.governance import GovernanceService  # noqa: E402
from luna.core.persistence import SessionStorage  # noqa: E402
from luna.core.state import SessionState  # noqa: E402
from luna.core.tickets import TicketStorage  # noqa: E402
from tests.approval_fakes import HmacFakeApprover  # noqa: E402

_ERROR_SHAPES = (ErrorEnvelope, DocsErrorOutput, CapabilityRejectEnvelope)
_PLAN = {
    "feature_name": "F",
    "architecture_overview": "A",
    "tasks_breakdown": [
        {"task_id": "TASK-01", "title": "Core", "layer": "core", "dependencies": [], "acceptance_criteria": ["ok"]},
        {"task_id": "TASK-02", "title": "API", "layer": "api", "dependencies": ["TASK-01"], "acceptance_criteria": []},
    ],
}
_SAFE = "def add(a, b):\n    return a + b\n"


@dataclass
class World:
    root: Path
    monkeypatch: pytest.MonkeyPatch

    @property
    def service(self) -> GovernanceService:
        return GovernanceService(
            session_storage=SessionStorage(self.root / "sessions"), ticket_storage=TicketStorage(self.root / "tickets")
        )

    def session(self, session_id: str = "s-1") -> str:
        state = SessionState(session_id=session_id, title="t")
        state.artifacts.planning_spec = _PLAN
        SessionStorage(self.root / "sessions").save(state)
        return session_id

    def cli(self, args: list[str]) -> tuple[int, str]:
        result = CliRunner().invoke(app, args)
        return result.exit_code, result.stdout

    def kb_workspace(self) -> str:
        (self.root / "AGENTS.md").write_text(
            "# AGENTS\n\n1. **Computational Scaffold**: Never trust LLM self-computed scores.\n"
            "2. **Infrastructure Over Prompt**: Enforce safety with WatchdogTimer.\n",
            encoding="utf-8",
        )
        (self.root / "docs").mkdir(exist_ok=True)
        (self.root / "docs" / "ARCHITECTURE.md").write_text("# Architecture\n\n## Storage\nSQLite WAL.\n", encoding="utf-8")
        return str(self.root)

    def kb_proposal(self) -> str:
        workspace = self.kb_workspace()
        self.cli(["kb", "sync", "--workspace", workspace, "--bootstrap", "--json"])
        _, out = self.cli(["kb", "inbox", "--workspace", workspace, "--json"])
        return json.loads(out)["proposals"][0]["proposal_id"]

    def corrupt_kb(self) -> str:
        db = self.root / ".luna" / "kb" / "kb.sqlite"
        db.parent.mkdir(parents=True, exist_ok=True)
        db.write_bytes(b"this is not a sqlite database" * 10)
        return str(self.root)

    def code_file(self, name: str = "safe.py", text: str = _SAFE) -> str:
        (self.root / name).write_text(text, encoding="utf-8")
        return str(self.root / name)

    def luna_copy(self) -> str:
        workspace = self.root / "ws"
        shutil.copytree(REPO / "luna", workspace / "luna", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(REPO / "pyproject.toml", workspace / "pyproject.toml")  # Doc-Sync reads facts from it
        return str(workspace)


Case = Callable[[World], list[str]]


# cũ → mới (1B): cũ tạo thẳng CR Type-2 bằng `--door type_2` / `door_type="type_2"`; mới điều đó cần chữ ký người
# duyệt (xem tests/test_door_classification_credential.py). Test này không nói về phân loại, nên lấy CR Type-2 đời cũ.
def _cr(world: World, door: str = "type_2", *steps: str) -> None:
    service = world.service
    if door == "type_2":
        create_type2_cr(service, "Rate limit", "60 req/min")
    else:
        service.create_cr("Rate limit", "60 req/min", door_type=door)
    if "assess" in steps:
        service.assess_cr("CR-001", "gateway")
    if "approve" in steps:
        service.approve_cr("CR-001", "ok")


def _bug(world: World, *steps: str) -> None:
    service = world.service
    service.create_bug("Crash", "NPE on login")
    for step in steps:
        if step == "triage":
            service.triage_bug("BUG-001", severity="high")
        elif step == "start":
            service.start_bug("BUG-001")
        elif step == "verify":
            service.verify_bug("BUG-001", "pytest: 3 passed")


def _tasks(world: World, *started: str) -> str:
    sid = world.session()
    world.service.init_tasks(sid)
    for task_id in started:
        world.service.start_task(sid, task_id)
    return sid


def _show_case(world: World) -> list[str]:
    world.cli(["run", "Demo VietQR", "--offline-demo", "--session-id", "demo-1"])
    create_type2_cr(world.service, "Doi kien truc", "event sourcing", session_id="demo-1")
    return ["show", "demo-1"]


def _no_key_management(world: World) -> list[str]:
    world.monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: HmacFakeApprover())
    return ["approver", "show"]


OK_CASES: dict[str, Case] = {
    "approver show": lambda w: ["approver", "show"],
    "break": lambda w: ["break", w.code_file()],
    "bug close": lambda w: (_bug(w, "triage", "start", "verify"), ["bug", "close", "BUG-001"])[1],
    "bug create": lambda w: ["bug", "create", "--title", "Crash", "--desc", "NPE", "--severity", "HIGH"],
    "bug list": lambda w: (_bug(w), ["bug", "list"])[1],
    "bug show": lambda w: (_bug(w), ["bug", "show", "BUG-001"])[1],
    "bug start": lambda w: (_bug(w, "triage"), ["bug", "start", "BUG-001"])[1],
    "bug triage": lambda w: (_bug(w), ["bug", "triage", "BUG-001", "--severity", "high"])[1],
    "bug verify": lambda w: (_bug(w, "triage", "start"), ["bug", "verify", "BUG-001", "--evidence", "pytest ok"])[1],
    "cr apply": lambda w: (_cr(w, "type_2", "assess", "approve"), ["cr", "apply", "CR-001"])[1],
    "cr approve": lambda w: (_cr(w, "type_2", "assess"), ["cr", "approve", "CR-001", "--reason", "ok"])[1],
    "cr assess": lambda w: (_cr(w), ["cr", "assess", "CR-001", "--impact", "gateway"])[1],
    "cr create": lambda w: ["cr", "create", "--title", "Rate limit", "--desc", "60 req/min"],
    "cr list": lambda w: (_cr(w), ["cr", "list"])[1],
    "cr reject": lambda w: (_cr(w), ["cr", "reject", "CR-001", "--reason", "not now"])[1],
    "cr show": lambda w: (_cr(w), ["cr", "show", "CR-001"])[1],
    "docs check": lambda w: ["docs", "check", "--workspace", str(REPO)],
    "docs manifest": lambda w: ["docs", "manifest", "--workspace", w.luna_copy(), "--out", "docs/manifest.json"],
    "docs sync": lambda w: ["docs", "sync", "--workspace", str(REPO)],
    "kb accept": lambda w: ["kb", "accept", w.kb_proposal(), "--workspace", str(w.root)],
    "kb add-decision": lambda w: [
        "kb", "add-decision", "--title", "WAL", "--problem", "concurrency", "--chosen", "SQLite WAL",
        "--workspace", w.kb_workspace(),
    ],
    "kb add-ref": lambda w: [
        "kb", "add-ref", "--title", "Ref", "--content", "Tom tat", "--source", "https://example.com",
        "--workspace", w.kb_workspace(),
    ],
    "kb compact": lambda w: ["kb", "compact", "--workspace", w.kb_workspace()],
    "kb dismiss": lambda w: ["kb", "dismiss", w.kb_proposal(), "--workspace", str(w.root), "--reason", "dup"],
    "kb inbox": lambda w: (w.kb_proposal(), ["kb", "inbox", "--workspace", str(w.root)])[1],
    "kb search": lambda w: (w.kb_proposal(), ["kb", "search", "SQLite WAL", "--workspace", str(w.root)])[1],
    "kb status": lambda w: ["kb", "status", "--workspace", w.kb_workspace()],
    "kb sync": lambda w: ["kb", "sync", "--workspace", w.kb_workspace(), "--bootstrap"],
    "register-capability": lambda w: [
        "register-capability", w.code_file(), "--id", "adder", "--name", "Adder", "--desc", "Cong hai so",
    ],
    "sessions": lambda w: (w.session(), ["sessions"])[1],
    "show": _show_case,
    "task add": lambda w: ["task", "add", w.session(), "--id", "TASK-09", "--title", "Extra"],
    "task block": lambda w: ["task", "block", _tasks(w), "TASK-01", "--reason", "waiting"],
    "task done": lambda w: ["task", "done", _tasks(w, "TASK-01"), "TASK-01", "--evidence", "pytest ok"],
    "task init": lambda w: ["task", "init", w.session()],
    "task list": lambda w: ["task", "list", _tasks(w)],
    "task start": lambda w: ["task", "start", _tasks(w), "TASK-01"],
}

ERROR_CASES: dict[str, Case] = {
    "approver show": _no_key_management,
    "break": lambda w: ["break", str(w.root / "missing.py")],
    "bug close": lambda w: ["bug", "close", "BUG-404"],
    "bug create": lambda w: ["bug", "create", "--title", "Crash", "--desc", "NPE", "--severity", "WORST"],
    "bug list": lambda w: ["bug", "list", "--status", "NOPE"],
    "bug show": lambda w: ["bug", "show", "BUG-404"],
    "bug start": lambda w: ["bug", "start", "BUG-404"],
    "bug triage": lambda w: ["bug", "triage", "BUG-404", "--severity", "high"],
    "bug verify": lambda w: ["bug", "verify", "BUG-404", "--evidence", "x"],
    "cr apply": lambda w: ["cr", "apply", "CR-404"],
    "cr approve": lambda w: ["cr", "approve", "CR-404", "--reason", "x"],
    "cr assess": lambda w: ["cr", "assess", "CR-404", "--impact", "x"],
    "cr create": lambda w: ["cr", "create", "--title", "t", "--desc", "d", "--door", "type_9"],
    "cr list": lambda w: ["cr", "list", "--status", "NOPE"],
    "cr reject": lambda w: ["cr", "reject", "CR-404", "--reason", "x"],
    "cr show": lambda w: ["cr", "show", "CR-404"],
    "docs check": lambda w: ["docs", "check", "--workspace", str(w.root / "nope")],
    "docs manifest": lambda w: ["docs", "manifest", "--workspace", str(w.root / "nope")],
    "docs sync": lambda w: ["docs", "sync", "--workspace", str(w.root / "nope")],
    "kb accept": lambda w: ["kb", "accept", "PROP-404", "--workspace", w.kb_workspace()],
    "kb add-decision": lambda w: [
        "kb", "add-decision", "--title", "t", "--problem", "p", "--chosen", "c", "--workspace", w.corrupt_kb(),
    ],
    "kb add-ref": lambda w: [
        "kb", "add-ref", "--title", "t", "--content", "c", "--source", "s", "--workspace", w.corrupt_kb(),
    ],
    "kb compact": lambda w: ["kb", "compact", "--workspace", w.corrupt_kb()],
    "kb dismiss": lambda w: ["kb", "dismiss", "PROP-404", "--workspace", w.kb_workspace()],
    "kb inbox": lambda w: ["kb", "inbox", "--workspace", w.corrupt_kb()],
    "kb search": lambda w: ["kb", "search", "x", "--workspace", w.corrupt_kb()],
    "kb status": lambda w: ["kb", "status", "--workspace", w.corrupt_kb()],
    "kb sync": lambda w: ["kb", "sync", "--workspace", w.corrupt_kb()],
    "register-capability": lambda w: [
        "register-capability", w.code_file(), "--id", "adder", "--name", "A", "--desc", "B", "--license", "GPL-3.0",
    ],
    "sessions": lambda w: ["sessions", "--delete", "nope"],
    "show": lambda w: ["show", "nope"],
    "task add": lambda w: ["task", "add", "nope", "--id", "TASK-09", "--title", "Extra"],
    "task block": lambda w: ["task", "block", "nope", "TASK-01", "--reason", "x"],
    "task done": lambda w: ["task", "done", _tasks(w), "TASK-02", "--evidence", "x"],
    "task init": lambda w: ["task", "init", "nope"],
    "task list": lambda w: ["task", "list", "nope"],
    "task start": lambda w: ["task", "start", "nope", "TASK-01"],
}

#: Shapes a command prints only in some states, each driven once more.
EXTRA_CASES: list[tuple[str, str, Case]] = [
    ("sessions", "ok", lambda w: ["sessions", "--delete", w.session()]),
    ("break", "error", lambda w: ["break", w.code_file(), "--session-id", "nope"]),
    ("break", "ok", lambda w: ["break", w.code_file("vuln.py", "import os\n\ndef run(x):\n    os.system(x)\n")]),
    ("cr approve", "error", lambda w: (_cr(w, "type_1"), ["cr", "approve", "CR-001", "--reason", "ok"])[1]),
    ("register-capability", "error", lambda w: [
        "register-capability", w.code_file(), "--id", "Bad ID!", "--name", "Bad", "--desc", "x",
    ]),
]

_ALL_CASES = (
    [(c, "ok", f) for c, f in OK_CASES.items()]
    + [(c, "error", f) for c, f in ERROR_CASES.items()]
    + EXTRA_CASES
)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    monkeypatch.chdir(tmp_path)
    for name in ("GEMINI_API_KEY", "LUNA_APPROVAL_TOKEN", "LUNA_KB_PATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    monkeypatch.setenv("LUNA_REGISTRY_DIR", str(tmp_path / "registry"))
    monkeypatch.setenv("LUNA_APPROVERS_FILE", str(tmp_path / "luna-approvers.json"))
    monkeypatch.setenv("LUNA_APPROVER_KEY_FILE", str(tmp_path / "approver.key.json"))
    return World(tmp_path, monkeypatch)


def test_cases_cover_every_json_command_in_success_and_error() -> None:
    """29.2: the table below drives every command with `--json` at least once to success and once to an error."""
    assert set(OK_CASES) == set(COMMAND_OUTPUTS) == set(ERROR_CASES)
    for command, _kind, _case in EXTRA_CASES:
        assert command in COMMAND_OUTPUTS


@pytest.mark.parametrize(
    ("command", "kind", "case"), _ALL_CASES, ids=[f"{c}-{k}-{i}" for i, (c, k, _) in enumerate(_ALL_CASES)]
)
def test_json_output_of_every_command_validates_against_published_schema(
    world: World, command: str, kind: str, case: Case
) -> None:
    """29.2: stdout of `luna <command> --json` is exactly one JSON document, it parses with the model that generated
    the command's published schema, and dumping the parsed model gives the same document back (no key was ignored)."""
    args = [*case(world), "--json"]
    exit_code, stdout = world.cli(args)
    payload = json.loads(stdout)  # the whole of stdout, nothing printed before or after
    parsed = validate_output(command, payload)
    assert parsed.model_dump(mode="json") == payload
    is_error = isinstance(parsed, _ERROR_SHAPES)
    assert is_error == (kind == "error"), (args, type(parsed).__name__, payload)
    if is_error:
        assert exit_code != 0, args
    elif command != "break":  # `break` reports a FAIL verdict as a success shape with exit 1 (CI gate)
        assert exit_code == 0, (args, payload)

# ---- 29.3: every session file Session_Store writes is valid by the published Session_State schema ------------

from luna.adapters.mcp.server import LunaMCPService  # noqa: E402
from luna.core.session_migrations import SCHEMA_VERSION_KEY as SESSION_VERSION_KEY  # noqa: E402
from tests.cli_fakes import patch_verify_tests_signer  # noqa: E402
from tests.ticket_helpers import create_type2_cr, force_type2_in  # noqa: E402

FIXTURES_V030 = REPO / "tests" / "fixtures" / "sessions_v030"
_DIMENSIONS = ("scope_context", "business_flow", "data_validation", "integration_api", "security_nfr", "ui_behavior")


def _intake_payload(score: float = 4.0) -> str:
    dims = [
        {"dimension_key": key, "dimension_name": key, "score": score, "captured": ["x"], "gaps": []} for key in _DIMENSIONS
    ]
    return json.dumps({"topic": "VietQR", "dimensions": dims})


def _flow_run(w: World) -> None:
    w.cli(["run", "Demo VietQR", "--offline-demo", "--session-id", "flow"])


def _flow_reject(w: World) -> None:
    _flow_run(w)
    w.cli(["reject", "flow", "--reason", "huy"])


def _flow_evaluate(w: World) -> None:
    (w.root / "payload.json").write_text(_intake_payload(), encoding="utf-8")
    w.cli(["evaluate", str(w.root / "payload.json"), "--session-id", "flow"])


def _flow_task(w: World) -> None:
    w.session("flow")
    for args in (["task", "init", "flow"], ["task", "start", "flow", "TASK-01"],
                 ["task", "done", "flow", "TASK-01", "--evidence", "pytest ok"],
                 ["task", "block", "flow", "TASK-02", "--reason", "cho"]):
        w.cli([*args, "--json"])


def _flow_cr(w: World) -> None:
    w.session("flow")
    w.cli(["task", "init", "flow", "--json"])
# cũ → mới (1B): cũ tạo thẳng CR Type-2 bằng `--door type_2` / `door_type="type_2"`; mới điều đó cần chữ ký người
# duyệt (xem tests/test_door_classification_credential.py). Test này không nói về phân loại, nên lấy CR Type-2 đời cũ.
    w.cli(["cr", "create", "--title", "t", "--desc", "d", "--session-id", "flow", "--affects", "TASK-02", "--json"])
    force_type2_in(w.root / "tickets", "CR-001")
    for args in (["cr", "assess", "CR-001", "--impact", "api"], ["cr", "approve", "CR-001", "--reason", "ok"],
                 ["cr", "apply", "CR-001"],
                 ["bug", "create", "--title", "b", "--desc", "d", "--session-id", "flow", "--severity", "HIGH"]):
        w.cli([*args, "--json"])


def _flow_break(w: World) -> None:
    w.session("flow")
    w.cli(["break", w.code_file(), "--session-id", "flow", "--json"])


def _flow_verify_tests(w: World) -> None:
    w.session("flow")
    patch_verify_tests_signer(w.monkeypatch, w.root / "keyhome")
    (w.root / "suite").mkdir()
    (w.root / "suite" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    w.cli(["verify-tests", "snapshot", "suite", "--session-id", "flow"])
    w.cli(["verify-tests", "verify", "suite", "--session-id", "flow"])


def _mcp(w: World) -> LunaMCPService:
    return LunaMCPService(workspace_root=w.root, sessions_dir=w.root / "sessions", tickets_dir=w.root / "tickets")


def _flow_mcp(w: World) -> None:
    service = _mcp(w)
    service.evaluate_intake(_intake_payload(3.0), session_id="flow")
    w.session("flow-2")
    service.task_update("flow-2", "init")
    service.task_update("flow-2", "start", task_id="TASK-01")
    service.ticket_manage("cr", "create", title="t", description="d", session_id="flow-2")


SESSION_FLOWS: dict[str, Callable[[World], None]] = {
    "run --offline-demo": _flow_run,
    "reject": _flow_reject,
    "evaluate": _flow_evaluate,
    "task": _flow_task,
    "cr and bug": _flow_cr,
    "break --session-id": _flow_break,
    "verify-tests --session-id": _flow_verify_tests,
    "mcp tools": _flow_mcp,
}


#: What each flow must have written, so a command that failed silently cannot pass on a seeded file.
FLOW_WROTE: dict[str, Callable[[dict[str, dict]], bool]] = {
    "run --offline-demo": lambda s: s["flow"]["status"] == "hitl_pending",
    "reject": lambda s: s["flow"]["status"] == "cancelled",
    "evaluate": lambda s: "intake_analysis" in s["flow"]["artifacts"],
    "task": lambda s: s["flow"]["task_executions"]["TASK-01"]["status"] == "DONE",
    "cr and bug": lambda s: s["flow"].get("ticket_id") == "CR-001" and s["flow"]["spec_version"] != "1.0",
    "break --session-id": lambda s: "breaker_report" in s["flow"]["artifacts"],
    "verify-tests --session-id": lambda s: "baseline_test_signature" in s["flow"]["artifacts"],
    "mcp tools": lambda s: "intake_analysis" in s["flow"]["artifacts"] and "TASK-01" in s["flow-2"]["task_executions"],
}


def _assert_valid_session_file(path: Path) -> None:
    """A session file is valid by the published schema: it parses with the model that generated the schema,
    dumps back to the same document, carries the current schema version and has no key the schema lacks."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    published = build_schema_documents()[SESSION_FILE]
    assert set(raw) <= set(published["properties"]), sorted(set(raw) - set(published["properties"]))
    assert set(published.get("required", [])) <= set(raw)
    assert raw[SESSION_VERSION_KEY] == published[SCHEMA_VERSION_KEY] == CURRENT_SCHEMA_VERSION
    parsed = SessionState.model_validate(raw)
    assert parsed.model_dump(mode="json") == raw, path.name


@pytest.mark.parametrize("flow", list(SESSION_FLOWS), ids=list(SESSION_FLOWS))
def test_session_files_written_by_store_validate_against_session_schema(world: World, flow: str) -> None:
    """29.3: every flow that writes a session leaves files that are valid by the Session_State schema."""
    SESSION_FLOWS[flow](world)
    files = sorted((world.root / "sessions").glob("*.json"))
    assert files, f"{flow} wrote no session file"
    for path in files:
        _assert_valid_session_file(path)
    written = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in files}
    assert set(FLOW_WROTE) == set(SESSION_FLOWS)
    assert FLOW_WROTE[flow](written), f"{flow} did not write what it should: {sorted(written)}"


@pytest.mark.parametrize("path", sorted(FIXTURES_V030.glob("*.json")), ids=lambda p: p.stem)
def test_v030_session_files_after_migration_validate_against_session_schema(world: World, path: Path) -> None:
    """29.3: a session file written by Luna v0.3.0, loaded (migrated) and saved again, is valid by the schema."""
    sessions = world.root / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert SESSION_VERSION_KEY not in raw, "the fixture is a v0.3.0 file"
    stored = sessions / f"{raw['session_id']}.json"  # Session_Store names a file after its session id
    stored.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    storage = SessionStorage(sessions)
    session = storage.load(raw["session_id"])
    storage.save(session)
    _assert_valid_session_file(stored)
