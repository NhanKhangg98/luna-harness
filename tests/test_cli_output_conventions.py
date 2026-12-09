"""Requirement 25 (CLI output conventions): banner placement, `--quiet`, language of messages."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.core.docsync.facts import extract_cli_commands

REPO = Path(__file__).resolve().parent.parent
BANNER_MARKER = "Deterministic Computational"
BANNER_COMMANDS = {"doctor", "run", "version"}


@pytest.fixture
def cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)  # no stray `.env` from the repo root
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return tmp_path


def _invoke(args: list[str]) -> tuple[int, str]:
    result = CliRunner().invoke(app, args)
    return result.exit_code, result.stdout + (result.stderr if result.stderr_bytes is not None else "")


def test_banner_only_on_doctor_run_version_without_json(cli_env: Path) -> None:
    """25.1: `version`, `doctor` and `run` (no --json on any of them) print the banner."""
    for args in (["version"], ["doctor"], ["run", "Demo", "--offline-demo", "--session-id", "banner-01"]):
        _code, out = _invoke(args)
        assert BANNER_MARKER in out, args


# Commands that run to completion (success or a plain error) with no setup, so their output is the real thing.
_OTHER_COMMANDS = [
    ["sessions"],
    ["registry-list"],
    ["cr", "list"],
    ["bug", "list"],
    ["task", "list", "--session-id", "nope"],
    ["show", "nope"],
    ["cr", "show", "CR-404"],
    ["bug", "show", "BUG-404"],
    ["docs", "check"],
    ["approver", "show"],
    ["evaluate", "nope.json"],
    ["break", "nope.py"],
    ["verify-tests", "verify", "--help"],
    ["feedback", "nope", "--reason", "x"],
    ["reject", "nope", "--reason", "x"],
    ["resume", "nope"],
    ["cr", "create", "--title", "t", "--description", "d", "--requester", "r"],
    ["init"],
    ["schema", "--check"],
]


def test_every_listed_command_is_a_known_cli_command() -> None:
    """Guards `_OTHER_COMMANDS` against going stale: each entry starts with a command from the Doc-Sync list."""
    known = set(extract_cli_commands(REPO))
    for args in _OTHER_COMMANDS:
        words = [w for w in args if not w.startswith("-")]
        prefix = " ".join(words[:2]) if len(words) > 1 and f"{words[0]} {words[1]}" in known else words[0]
        assert prefix in known, args


@pytest.mark.parametrize("args", _OTHER_COMMANDS, ids=lambda a: " ".join(a))
def test_no_banner_on_other_commands_or_errors(cli_env: Path, args: list[str]) -> None:
    """25.2: any other command prints no banner, whether it succeeds or ends in an error."""
    _code, out = _invoke(args)
    assert BANNER_MARKER not in out


def test_run_ending_in_a_refused_provider_prints_no_banner(cli_env: Path) -> None:
    """25.2: `run` that ends in an error before doing any work (no API key, bad provider) prints no banner."""
    code, out = _invoke(["run", "Demo"])
    assert code == 1 and "GEMINI_API_KEY" in out
    assert BANNER_MARKER not in out
    code, out = _invoke(["run", "Demo", "--provider", "bogus"])
    assert code == 1
    assert BANNER_MARKER not in out


def test_banner_calls_live_only_in_the_three_banner_commands() -> None:
    """25.1, 25.2 (structural): across `luna/cli.py` and `luna/adapters/cli/`, `print_banner()` is called only from
    `version`, `doctor` and the provider resolution that `run` uses; no other command function can print it."""
    allowed_functions = {"version", "doctor", "_resolve_cli_provider"}
    offenders: list[str] = []
    paths = [REPO / "luna" / "cli.py", *sorted((REPO / "luna" / "adapters" / "cli").glob("*.py"))]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for func in ast.walk(tree):
            if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(func):
                is_call = isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                if is_call and node.func.id == "print_banner" and func.name not in allowed_functions:  # type: ignore[union-attr]
                    offenders.append(f"{path.name}:{node.lineno} in {func.name}")
    assert offenders == []


def test_quiet_suppresses_banner_everywhere(cli_env: Path) -> None:
    """25.3: `--quiet` removes the banner from the three commands that print it, and does not leak to the next call."""
    for args in (
        ["--quiet", "version"],
        ["-q", "version"],
        ["--quiet", "doctor"],
        ["--quiet", "run", "Demo", "--offline-demo", "--session-id", "quiet-01"],
    ):
        _code, out = _invoke(args)
        assert BANNER_MARKER not in out, args
    _code, out = _invoke(["--quiet", "version"])
    assert "v" in out  # the version itself is still printed
    _code, out = _invoke(["version"])
    assert BANNER_MARKER in out, "quiet must not leak into the next invocation"

# --- 25.4, 25.5: user-facing text is Vietnamese; codes stay English -------------------------------------

import json  # noqa: E402
import re  # noqa: E402

from luna.adapters.approval import wiring  # noqa: E402
from luna.adapters.cli.messages import _LEADS, display_message, specific_message  # noqa: E402
from luna.application.governance import GovernanceService  # noqa: E402
from luna.core.errors import (  # noqa: E402
    REASON_OUTSIDE_WORKSPACE,
    HumanApprovalRequiredError,
    InvalidInputError,
    WorkspaceAccessDeniedError,
)
from luna.core.persistence import SessionStorage  # noqa: E402
from luna.core.state import SessionState  # noqa: E402
from luna.core.tickets import TicketStorage  # noqa: E402
from tests.approval_fakes import HmacFakeApprover  # noqa: E402
from tests.test_errors import CLASSES  # noqa: E402
from tests.ticket_helpers import create_type2_cr  # noqa: E402

_VN = re.compile(
    r"[àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]", re.IGNORECASE
)
_PLAN = {
    "feature_name": "F",
    "architecture_overview": "A",
    "tasks_breakdown": [
        {"task_id": "TASK-01", "title": "Core", "layer": "core", "dependencies": [], "acceptance_criteria": ["ok"]},
        {"task_id": "TASK-02", "title": "API", "layer": "api", "dependencies": ["TASK-01"], "acceptance_criteria": []},
    ],
}


def _service(root: Path) -> GovernanceService:
    sessions = SessionStorage(root / "sessions")
    session = SessionState(session_id="msg-1", title="t")
    session.artifacts.planning_spec = _PLAN
    sessions.save(session)
    return GovernanceService(session_storage=sessions, ticket_storage=TicketStorage(root / "tickets"))


def _shown(args: list[str]) -> tuple[int, str]:
    code, out = _invoke(args)
    return code, " ".join(out.split())


def test_four_known_messages_are_vietnamese_and_keep_codes(
    cli_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """25.5: `Fail-Closed: Cannot complete task`, `must be in HITL_PENDING`, `HUMAN_APPROVAL_REQUIRED` and
    `Access denied (T-03)` reach a person in Vietnamese; the error code stays the English identifier."""
    service = _service(cli_env)
    service.init_tasks("msg-1")

    # 1. a task whose dependencies are not DONE
    code, shown = _shown(["task", "done", "msg-1", "TASK-02", "--evidence", "pytest ok"])
    assert code == 1
    assert "không thể hoàn thành task 'TASK-02'" in shown and "TASK-01" in shown
    assert "Cannot complete task" not in shown
    code, out = _invoke(["task", "done", "msg-1", "TASK-02", "--evidence", "pytest ok", "--json"])
    error = json.loads(out[out.index("{") :])["error"]
    assert error["code"] == "VALIDATION_ERROR" and error["details"]["reason"] == "TASK_DEPENDENCIES_NOT_DONE"

    # 2. a Type-1 CR approved before `assess`
    service.create_cr("Doi kien truc", "Chuyen sang event sourcing", door_type="type_1")
    code, shown = _shown(["cr", "approve", "CR-001", "--reason", "ok"])
    assert code == 1
    assert "phải ở trạng thái HITL_PENDING" in shown and "luna cr assess" in shown
    assert "must be in HITL_PENDING" not in shown
    code, out = _invoke(["cr", "approve", "CR-001", "--reason", "ok", "--json"])
    error = json.loads(out[out.index("{") :])["error"]
    # cũ -> mới (task 32.1): an unassessed CR (OPEN) now reports CR_NOT_ASSESSED with the full assess command;
    # CR_NOT_HITL_PENDING stays for a Type-1 CR in any other status (checked on the renderer below).
    assert error["code"] == "VALIDATION_ERROR" and error["details"]["reason"] == "CR_NOT_ASSESSED"
    pending = InvalidInputError(
        "Type-1 CR 'CR-009' must be in HITL_PENDING", details={"reason": "CR_NOT_HITL_PENDING", "ticket_id": "CR-009", "status": "REJECTED"}
    )
    assert "phải ở trạng thái HITL_PENDING" in display_message(pending) and "must be in" not in display_message(pending)

    # 3. HUMAN_APPROVAL_REQUIRED: nobody can sign, so the Type-1 CR stays pending
    service.assess_cr("CR-001", "toan he thong")
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: HmacFakeApprover(unavailable=True))
    monkeypatch.delenv("LUNA_APPROVAL_TOKEN", raising=False)
    code, shown = _shown(["cr", "approve", "CR-001", "--reason", "ok"])
    assert code == 1
    assert "HUMAN_APPROVAL_REQUIRED" in shown and "Duyệt Type-1 bị từ chối" in shown
    assert _VN.search(shown)
    err = HumanApprovalRequiredError("HUMAN_APPROVAL_REQUIRED: Type-1 approval refused", details={"denial_reason": "NO_CREDENTIAL"})
    text = display_message(err)
    assert _VN.search(text) and "Type-1 approval refused" not in text
    assert "HUMAN_APPROVAL_REQUIRED" not in text, "the code is printed beside the text by the error boundary"

    # 4. Access denied (T-03): raised by the workspace guard, rendered by the CLI error boundary
    denied = WorkspaceAccessDeniedError(
        "Access denied (T-03): Path '../x' resolves outside workspace_root '/w'.",
        details={"reason": REASON_OUTSIDE_WORKSPACE, "path": "../x", "workspace_root": "/w"},
    )
    text = display_message(denied)
    assert _VN.search(text) and "T-03" in text and "Access denied" not in text
    assert denied.code == "WORKSPACE_ACCESS_DENIED"
    assert denied.message.startswith("Access denied (T-03)"), "the exception message stays English (25.6)"


def test_every_catalog_code_has_a_vietnamese_lead() -> None:
    """25.4: no catalog code falls back to the generic lead, so a person never reads an English-only error."""
    missing = sorted({cls.code for cls in CLASSES} - set(_LEADS))
    assert missing == []
    for code, lead in _LEADS.items():
        assert _VN.search(lead), code


def test_error_without_dedicated_text_shows_vietnamese_lead_then_english_detail() -> None:
    from luna.core.errors import InvalidInputError

    err = InvalidInputError("Approval reason cannot be empty.")
    assert specific_message(err) is None
    text = display_message(err)
    assert text.startswith("Dữ liệu đầu vào không hợp lệ.") and text.endswith("Chi tiết: Approval reason cannot be empty.")


# Literals that are identifiers rather than sentences: a field name printed as a label, and a hash name.
_LITERAL_ALLOWLIST = {"Key_Fingerprint: {}", "📄 Doc-Sync ({}) · facts_hash={}"}
_OUTPUT_FUNCTIONS = {"_fail", "emit_error"}


def _output_call_strings() -> list[tuple[str, int, str]]:
    found: list[tuple[str, int, str]] = []
    paths = [REPO / "luna" / "cli.py", *sorted((REPO / "luna" / "adapters" / "cli").glob("*.py"))]
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and node.args):
                continue
            func = node.func
            if isinstance(func, ast.Attribute):
                owner = func.value.id if isinstance(func.value, ast.Name) else ""
                is_output = (func.attr == "print" and owner in ("console", "err_console", "target")) or (
                    func.attr in ("echo", "prompt", "confirm") and owner == "typer"
                )
            else:
                is_output = isinstance(func, ast.Name) and func.id in _OUTPUT_FUNCTIONS
            if not is_output:
                continue
            stack = [node.args[0]]
            while stack:
                part = stack.pop()
                if isinstance(part, ast.BinOp):
                    stack.extend([part.left, part.right])
                elif isinstance(part, ast.Constant) and isinstance(part.value, str):
                    found.append((path.name, part.lineno, part.value))
                elif isinstance(part, ast.JoinedStr):
                    text = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in part.values)
                    found.append((path.name, part.lineno, text))
    return found


def test_user_facing_cli_literals_are_vietnamese() -> None:
    """25.4: a sentence handed to console.print / typer.echo / typer.prompt / _fail in the CLI package has Vietnamese
    in it. Markup, placeholders and identifiers are not sentences; the allowlist is explicit."""
    offenders: list[str] = []
    for name, line, text in _output_call_strings():
        plain = re.sub(r"\[/?[a-z ]+\]", "", text)
        words = re.findall(r"[A-Za-z]{3,}", plain)
        if len(words) >= 2 and not _VN.search(plain) and plain not in _LITERAL_ALLOWLIST:
            offenders.append(f"{name}:{line}: {plain[:80]!r}")
    assert offenders == []

# --- 25.6: exception messages, log lines, error codes and JSON keys are English ---------------------------


def _vietnamese_literals_in_raise_and_log() -> list[str]:
    log_methods = {"debug", "info", "warning", "warn", "error", "exception", "critical"}
    log_owners = {"logger", "log", "logging", "_logger", "LOGGER"}
    offenders: list[str] = []
    for path in sorted((REPO / "luna").rglob("*.py")):
        rel = path.relative_to(REPO).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            target: ast.AST | None = None
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                target = node.exc
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in log_methods
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in log_owners
            ):
                target = node
            if target is None:
                continue
            for part in ast.walk(target):
                if isinstance(part, ast.Constant) and isinstance(part.value, str) and _VN.search(part.value):
                    offenders.append(f"{rel}:{part.lineno}: {part.value[:70]!r}")
    return offenders


def test_exception_and_log_messages_are_english() -> None:
    """25.6: no `raise X("...")` and no logger call in `luna/` carries Vietnamese text; the Vietnamese a person
    reads is built by the CLI from the code and details (messages.py)."""
    assert _vietnamese_literals_in_raise_and_log() == []


def _walk_keys(value: object) -> list[str]:
    keys: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            keys.append(str(key))
            keys.extend(_walk_keys(item))
    elif isinstance(value, list):
        for item in value:
            keys.extend(_walk_keys(item))
    return keys


def test_json_keys_are_english(cli_env: Path) -> None:
    """25.6: every key of the `--json` output of the commands (success and error) is an English identifier."""
    service = _service(cli_env)
    service.init_tasks("msg-1")
    # cũ → mới (1B): cũ tạo thẳng CR Type-2; mới điều đó cần chữ ký, nên lấy CR Type-2 đời cũ.
    create_type2_cr(service, "Doi kien truc", "Chuyen sang event sourcing")
    service.create_bug("Crash", "NPE on login")
    commands = [
        ["sessions"],
        ["show", "msg-1"],
        ["task", "list", "msg-1"],
        ["task", "done", "msg-1", "TASK-02", "--evidence", "pytest ok"],
        ["cr", "list"],
        ["cr", "show", "CR-001"],
        ["cr", "show", "CR-404"],
        ["cr", "approve", "CR-404", "--reason", "x"],
        ["bug", "list"],
        ["bug", "show", "BUG-001"],
        ["approver", "show"],
    ]
    checked = 0
    for args in commands:
        _code, out = _invoke([*args, "--json"])
        assert "{" in out, args
        payload = json.loads(out[out.index("{") :])
        for key in _walk_keys(payload):
            assert not _VN.search(key), (args, key)
            assert re.fullmatch(r"[A-Za-z0-9_.:\- ]+", key), (args, key)
            checked += 1
    assert checked > 50
