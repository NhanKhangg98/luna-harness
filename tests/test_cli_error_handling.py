"""The one error boundary of Luna_CLI (Requirement 22.3, 22.5, 22.6, task 27.3)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

import luna.cli
from luna.adapters.cli.errors import run_with_error_boundary, wrap_luna_errors
from luna.adapters.cli.messages import specific_message
from luna.core.errors import InternalError, LunaError, SessionSchemaInvalidError
from tests.test_errors import CLASSES

SECRET = "AIza" + "x" * 35  # shaped like a Gemini key, caught by the DLP filter
EMAIL = "nguoi.dung@example.com"


def _app_raising(exc: BaseException, *, flag: str = "json_output") -> typer.Typer:
    """A throwaway app with one command that raises `exc`, wrapped like every real command."""
    app = typer.Typer(add_completion=False)

    if flag == "json_out":

        @app.command("boom")
        def boom(json_out: bool = typer.Option(False, "--json")) -> None:
            raise exc

    else:

        @app.command("boom")
        def boom(json_output: bool = typer.Option(False, "--json")) -> None:  # type: ignore[misc]
            raise exc

    @app.command("ok")
    def fine() -> None:
        typer.echo("fine")

    wrap_luna_errors(app)
    return app


@pytest.mark.parametrize("cls", CLASSES, ids=[c.__name__ for c in CLASSES])
def test_domain_error_prints_code_and_follows_exit_contract(cls: type[LunaError]) -> None:
    """Every catalog error exits 1 and prints its own code, once, in text mode."""
    # cũ -> mới (task 31.2): cũ the console printed the English message; mới it prints a Vietnamese lead for the code
    # followed by the English message as "Chi tiết" (or a dedicated Vietnamese sentence), wrapped by Rich at 80 columns.
    err = cls(f"{cls.code}: text of the error")
    result = CliRunner().invoke(_app_raising(err), ["boom"])
    assert result.exit_code == 1, result.stdout
    assert cls.code in result.stdout
    assert result.stdout.count(cls.code) == 1, "the code is printed once, not as prefix and again as code"
    shown = " ".join(result.stdout.split())
    dedicated = specific_message(err)
    if dedicated is None:
        assert "text of the error" in shown
    else:
        assert " ".join(dedicated.split()) in shown


def test_exit_code_contract_success_is_zero_and_typer_exits_pass_through() -> None:
    runner = CliRunner()
    app = _app_raising(LunaError("x"))
    assert runner.invoke(app, ["ok"]).exit_code == 0

    exit_app = typer.Typer(add_completion=False)

    @exit_app.command("hitl")
    def hitl() -> None:
        raise typer.Exit(code=2)  # `luna run` stopped at a HITL checkpoint: a result, not an error

    @exit_app.command("noop")
    def noop() -> None:  # a second command keeps Typer in sub-command mode, so "hitl" is a command name
        typer.echo("noop")

    wrap_luna_errors(exit_app)
    result = runner.invoke(exit_app, ["hitl"])
    assert result.exit_code == 2 and result.stdout == "" and "Usage" not in result.output

    usage = runner.invoke(app, ["no-such-command"])
    assert usage.exit_code == 2 and "INTERNAL_ERROR" not in usage.output


@pytest.mark.parametrize("flag", ["json_output", "json_out"])
def test_json_mode_prints_error_object_with_code_and_message(flag: str) -> None:
    err = SessionSchemaInvalidError("SESSION_SCHEMA_INVALID: session 'x' cannot be read", details={"session_id": "x", "field": "title"})
    result = CliRunner().invoke(_app_raising(err, flag=flag), ["boom", "--json"])
    assert result.exit_code == 1
    assert json.loads(result.stdout) == {
        "ok": False,
        "error": {"code": "SESSION_SCHEMA_INVALID", "message": err.message, "details": {"session_id": "x", "field": "title"}},
    }


def test_text_mode_does_not_misread_square_brackets_in_a_message() -> None:
    """Rich markup in an error message must not crash the reporter or change the output."""
    result = CliRunner().invoke(_app_raising(LunaError("NOT_FOUND: [/oops] and [bold]x[/bold]")), ["boom"])
    assert result.exit_code == 1
    assert "[/oops]" in result.stdout and "[bold]x[/bold]" in result.stdout


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["text", "json"])
def test_unexpected_exception_becomes_internal_error_with_dlp(flags: list[str]) -> None:
    boom = RuntimeError(f"upstream said: key={SECRET} user={EMAIL}")
    result = CliRunner().invoke(_app_raising(boom), ["boom", *flags])
    assert result.exit_code == 1
    assert "INTERNAL_ERROR" in result.stdout
    assert "RuntimeError" in result.stdout
    assert SECRET not in result.stdout and EMAIL not in result.stdout, "the DLP filter did not run"
    if flags:
        error = json.loads(result.stdout)["error"]
        assert error["code"] == "INTERNAL_ERROR" and error["details"] == {"exception": "RuntimeError"}
    assert isinstance(result.exception, SystemExit)


def test_unexpected_exception_keeps_its_cause_for_debugging() -> None:
    from luna.adapters.cli.errors import as_luna_error, report_exception

    boom = KeyError("missing")
    assert isinstance(as_luna_error(boom), InternalError)
    with pytest.raises(typer.Exit) as exit_info:
        report_exception(boom)
    assert exit_info.value.exit_code == 1 and exit_info.value.__cause__ is boom


# ---- main(): the boundary around app(), for what escapes outside a command -------------------


def _run_main(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], app: typer.Typer, argv: list[str]) -> tuple[int, str]:
    monkeypatch.setattr(luna.cli, "app", app)
    monkeypatch.setattr(sys, "argv", ["luna", *argv])
    with pytest.raises(SystemExit) as done:
        luna.cli.main()
    return int(done.value.code or 0), capsys.readouterr().out


def test_main_runs_the_app_and_exits_with_its_code(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _run_main(monkeypatch, capsys, _app_raising(LunaError("x")), ["ok"])
    assert (code, out.strip()) == (0, "fine")


def test_main_reports_a_domain_error_from_a_command(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = _run_main(monkeypatch, capsys, _app_raising(SessionSchemaInvalidError("SESSION_SCHEMA_INVALID: x")), ["boom"])
    assert code == 1 and "SESSION_SCHEMA_INVALID" in out


def test_main_catches_an_exception_raised_outside_any_command(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """A failing app callback (not wrapped like a command) is still reported with a code, as JSON when asked."""
    app = typer.Typer(add_completion=False)

    @app.callback()
    def start() -> None:
        raise OSError(f"disk said {EMAIL}")

    @app.command("ok")
    def fine() -> None:
        typer.echo("fine")

    code, out = _run_main(monkeypatch, capsys, app, ["ok", "--json"])
    assert code == 1
    payload = json.loads(out)
    assert payload["error"]["code"] == "INTERNAL_ERROR" and EMAIL not in out


def test_console_script_points_at_main() -> None:
    pyproject = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'^luna = "luna\.cli:main"$', pyproject, re.M)
    assert callable(luna.cli.main)
    assert run_with_error_boundary  # exported for other entry points


# ---- the repeated blocks are gone ------------------------------------------------------------


def test_no_ble001_noqa_left_in_cli_adapters() -> None:
    root = Path(__file__).resolve().parents[1] / "luna" / "adapters" / "cli"
    offenders = [f"{p.name}:{n}" for p in sorted(root.glob("*.py")) for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if "BLE001" in line]
    assert offenders == []


def test_kb_commands_report_catalog_codes_through_the_shared_boundary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The nine `kb` commands used to print `{"error": "<text>"}`; now they report the catalog error."""
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "s"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "t"))
    kb_dir = tmp_path / ".luna" / "kb"
    kb_dir.mkdir(parents=True)
    (kb_dir / "kb.sqlite").write_bytes(b"NOT A DATABASE" * 50)
    runner = CliRunner()

    corrupt = runner.invoke(luna.cli.app, ["kb", "status", "--workspace", str(tmp_path), "--json"])
    assert corrupt.exit_code == 1
    assert json.loads(corrupt.stdout)["error"]["code"] == "KB_DB_CORRUPT"

    text = runner.invoke(luna.cli.app, ["kb", "status", "--workspace", str(tmp_path)])
    assert text.exit_code == 1 and "KB_DB_CORRUPT" in text.stdout

    bad_status = runner.invoke(luna.cli.app, ["kb", "inbox", "--workspace", str(tmp_path), "--status", "bogus", "--json"])
    assert bad_status.exit_code == 1
    error = json.loads(bad_status.stdout)["error"]
    assert error["code"] == "VALIDATION_ERROR" and "pending" in error["details"]["allowed"]

# ---- 27.4: the MCP server's catch-all (Requirement 22.4, 22.5) ----


def test_mcp_unexpected_exception_becomes_internal_error_with_dlp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An exception no tool handler expects (here: from the session store) is INTERNAL_ERROR in the shared envelope,
    with the key and the e-mail address removed, for every tool that goes through `_guarded`."""
    from luna.core.persistence import SessionStorage
    from tests.test_cli_mcp_parity import _mcp_call

    def boom(self: SessionStorage, session_id: str) -> None:
        raise RuntimeError(f"upstream said: key={SECRET} user={EMAIL}")

    monkeypatch.setattr(SessionStorage, "get", boom)
    reply = _mcp_call(tmp_path, "luna_session_status", {"session_id": "abc-1"})
    text = json.dumps(reply, ensure_ascii=False)
    assert reply["ok"] is False and reply["error"]["code"] == "INTERNAL_ERROR"
    assert "RuntimeError" in reply["error"]["message"]
    assert SECRET not in text and EMAIL not in text
