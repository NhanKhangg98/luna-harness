"""BL-03: the default reasons of a rejection name no role ("bởi Lead" was a role that does not exist)."""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path

import pytest
from typer.testing import CliRunner

import luna
import luna.cli as cli_module
from luna.adapters.cli.messages import DEFAULT_CANCEL_REASON, DEFAULT_REJECT_REASON
from luna.agents.delivery_manager import DeliveryManager
from luna.cli import app
from luna.core.persistence import SessionStorage
from luna.core.state import PipelineStatus, SessionState
from tests.llm_fakes import NoCallLLM

RUNNER = CliRunner()


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    return tmp_path


def _pending(tmp_path: Path, sid: str = "bl03") -> SessionState:
    session = SessionState(
        session_id=sid,
        title="t",
        status=PipelineStatus.HITL_PENDING,
        artifacts={"requirement": "r"},
        pending_checkpoint={
            "checkpoint_id": f"hitl-intake_gate-{sid}",
            "phase": "b0_intake",
            "gate_type": "intake_gate",
            "title": "t",
            "description": "d",
        },
    )
    SessionStorage(tmp_path / "sessions").save(session)
    return session


def _rejection_reason(session: SessionState) -> str:
    entry = [e for e in session.audit_log if e.action == "HITL_REJECT"][-1]
    return str(entry.details["reason"])


def test_default_reasons_name_no_role() -> None:
    for text in (DEFAULT_REJECT_REASON, DEFAULT_CANCEL_REASON):
        assert text
        assert "Lead" not in text
        assert "bởi" not in text


def test_no_string_in_the_package_says_rejected_or_cancelled_by_lead() -> None:
    offenders = []
    for path in Path(luna.__file__).parent.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and "bởi Lead" in node.value:
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []


def test_reject_without_reason_records_the_neutral_default(env: Path) -> None:
    _pending(env)
    result = RUNNER.invoke(app, ["reject", "bl03"])
    assert result.exit_code == 0, result.stdout
    stored = SessionStorage(env / "sessions").get("bl03")
    assert stored.status == PipelineStatus.CANCELLED
    assert _rejection_reason(stored) == DEFAULT_REJECT_REASON
    assert DEFAULT_REJECT_REASON in result.stdout


def test_reject_with_a_reason_keeps_that_reason(env: Path) -> None:
    _pending(env)
    result = RUNNER.invoke(app, ["reject", "bl03", "--reason", "scope sai"])
    assert result.exit_code == 0, result.stdout
    assert _rejection_reason(SessionStorage(env / "sessions").get("bl03")) == "scope sai"


def test_interactive_reject_offers_and_records_the_neutral_default(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = _pending(env)
    storage = SessionStorage(env / "sessions")
    manager = DeliveryManager(llm=NoCallLLM(), storage=storage)
    prompts: list[tuple[str, object]] = []

    def fake_prompt(text: str, default: object = None, **_: object) -> str:
        prompts.append((text, default))
        return "reject" if "Chọn hành động" in text else str(default)

    monkeypatch.setattr(cli_module.typer, "prompt", fake_prompt)
    final = asyncio.run(cli_module._drive_interactive_hitl(manager, storage, session, "bl03", approver=None))
    assert final.status == PipelineStatus.CANCELLED
    assert ("Lý do từ chối / hủy phiên", DEFAULT_CANCEL_REASON) in prompts
    assert _rejection_reason(storage.get("bl03")) == DEFAULT_CANCEL_REASON
