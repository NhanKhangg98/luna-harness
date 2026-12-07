

"""BL-19 (Owner choice 3A, 2026-12-05): a session that does not exist keeps the code `NOT_FOUND` at the CLI and MCP
adapters and says what was not found in `details.kind = "session"`."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from luna.adapters.cli import approver_commands
from luna.adapters.mcp.server import LunaMCPService
from luna.application.sessions import require_session
from luna.cli import app
from luna.core.errors import NotFoundError
from luna.core.persistence import SessionStorage


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    return tmp_path


def _cli_error(args: list[str]) -> dict:
    result = CliRunner().invoke(app, [*args, "--json"])
    assert result.exit_code == 1, result.stdout
    return json.loads(result.stdout[result.stdout.index("{") :])["error"]


def test_cli_show_missing_session_is_not_found_with_kind(env: Path) -> None:
    error = _cli_error(["show", "ghost-1"])
    assert error["code"] == "NOT_FOUND"
    assert error["details"] == {"session_id": "ghost-1", "kind": "session"}


def test_cli_sessions_delete_missing_session_is_not_found_with_kind(env: Path) -> None:
    error = _cli_error(["sessions", "--delete", "ghost-1"])
    assert error["code"] == "NOT_FOUND"
    assert error["details"] == {"session_id": "ghost-1", "kind": "session"}


def test_mcp_session_status_missing_session_is_not_found_with_kind(env: Path) -> None:
    service = LunaMCPService(workspace_root=env, sessions_dir=env / "sessions", tickets_dir=env / "tickets")
    error = json.loads(service.session_status("ghost-1"))["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["session_id"] == "ghost-1" and error["kind"] == "session"


def test_application_require_session_is_not_found_with_kind(env: Path) -> None:
    with pytest.raises(NotFoundError) as caught:
        require_session(SessionStorage(env / "sessions"), "ghost-1")
    assert caught.value.code == "NOT_FOUND"
    assert caught.value.details == {"session_id": "ghost-1", "kind": "session"}


def test_approver_presign_missing_session_is_not_found_with_kind(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict = {}

    def spy(message: str, **kwargs: object) -> None:
        seen.update(kwargs, message=message)
        raise typer.Exit(code=1)

    monkeypatch.setattr(approver_commands, "_fail", spy)
    result = CliRunner().invoke(app, ["approver", "presign", "session", "ghost-1"])
    assert result.exit_code == 1
    assert seen["code"] == "NOT_FOUND" and seen["details"] == {"session_id": "ghost-1", "kind": "session"}


def test_approver_fail_helper_puts_details_in_json(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(typer.Exit):
        approver_commands._fail("x", json_output=True, code="NOT_FOUND", details={"kind": "session"})
    error = json.loads(capsys.readouterr().out)["error"]
    assert error == {"code": "NOT_FOUND", "message": "x", "details": {"kind": "session"}}
