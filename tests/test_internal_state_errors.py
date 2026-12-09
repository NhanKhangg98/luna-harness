"""Req 13.3: a value that is None where it must exist reports a coded error, never an `assert`."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.adapters.mcp.server import LunaMCPService
from luna.agents.planning_reviewer_agent import PlanningReviewerAgent
from luna.agents.reviewer_agent import ReviewerAgent
from luna.cli import app
from luna.core.errors import InternalStateError, LunaError

REPO = Path(__file__).resolve().parent.parent


class _NoProvider:
    """Stands in for a provider so the agent constructors never build a real Gemini client."""

    async def generate_structured(self, *args, **kwargs):  # pragma: no cover - never reached
        raise AssertionError("must not be called")


def test_internal_state_error_has_stable_code() -> None:
    err = InternalStateError("x", details={"where": "y"})
    assert isinstance(err, LunaError)
    assert err.code == "INTERNAL_STATE_ERROR"
    assert err.to_dict() == {"code": "INTERNAL_STATE_ERROR", "message": "x", "details": {"where": "y"}}


@pytest.mark.parametrize(
    ("agent_cls", "payload"),
    [
        (ReviewerAgent, {"title": "t", "content": "c"}),
        (PlanningReviewerAgent, "plain text spec"),
    ],
    ids=["reviewer", "planning_reviewer"],
)
async def test_agent_without_llm_raises_coded_internal_state_error(agent_cls, payload) -> None:
    agent = agent_cls(llm=_NoProvider())
    agent.llm = None  # the Optional the type checker flagged
    with pytest.raises(InternalStateError) as excinfo:
        await agent.execute(payload, "s-none-llm")
    assert excinfo.value.code == "INTERNAL_STATE_ERROR"
    assert excinfo.value.details["agent"] == agent.name


@pytest.mark.parametrize(
    "args",
    [["cr", "show", "CR-404", "--json"], ["bug", "show", "BUG-404", "--json"]],
    ids=["cr_show", "bug_show"],
)
def test_cli_show_of_missing_ticket_reports_coded_not_found(args, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize(("kind", "ticket_id"), [("cr", "CR-404"), ("bug", "BUG-404")])
def test_mcp_show_of_missing_ticket_reports_coded_not_found(kind, ticket_id, tmp_path: Path) -> None:
    service = LunaMCPService(
        workspace_root=tmp_path, sessions_dir=tmp_path / "sessions", tickets_dir=tmp_path / "tickets"
    )
    raw = service.ticket_manage(kind, "show", ticket_id=ticket_id)
    assert json.loads(raw)["error"]["code"] == "NOT_FOUND"


def _assert_nodes(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Assert)]


@pytest.mark.parametrize("phase", ["intake", "planning"])
async def test_rework_loop_that_never_ran_raises_internal_state_error(phase: str, tmp_path: Path) -> None:
    from luna.adapters.llm.antigravity import AntigravityNativeProvider
    from luna.agents.delivery_manager import DeliveryManager
    from luna.core.persistence import SessionStorage
    from luna.core.state import SessionState
    from luna.phases.b0_intake.models import IntakeAnalysisResult

    manager = DeliveryManager(
        llm=AntigravityNativeProvider(allow_demo_fallback=True), storage=SessionStorage(tmp_path / "s")
    )
    manager.max_rework_rounds = 0  # the loop body never runs, so the result stays None
    session = SessionState(session_id="s-none-loop", title="t")
    with pytest.raises(InternalStateError) as excinfo:
        if phase == "intake":
            await manager._run_intake_rework_loop(session, session.session_id, "req")
        else:
            await manager._run_planning_rework_loop(
                session, session.session_id, IntakeAnalysisResult.model_construct(), "req"
            )
    assert excinfo.value.code == "INTERNAL_STATE_ERROR"
    assert excinfo.value.details["phase"] == phase


def test_no_assert_used_for_optional_narrowing_in_delivery_manager_and_cli() -> None:
    for rel in ("luna/agents/delivery_manager.py", "luna/cli.py"):
        assert _assert_nodes(REPO / rel) == [], rel
