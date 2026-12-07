"""Requirement 8 (D14): DLP at the inbound boundary, before anything is stored."""
from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from luna.agents.planning_reviewer_agent import PlanningReviewVerdict
from luna.agents.reviewer_agent import ReviewVerdict
from luna.core.ports.llm import BaseLLMProvider
from luna.core.security.dlp import ZeroTrustDLP, sanitize_data, sanitize_model
from luna.phases.b0_intake.models import DimensionScore, IntakeAnalysisResult, IntakeVerdict
from luna.phases.b0_planning.models import APIContract, PlanningSpec, PlanTask
from tests.dlp_samples import DLP_SAMPLES, SAMPLE_IDS, SECRET
from tests.storage_helpers import env_session_storage

# cũ → mới (task 24.2): cũ `SessionStorage()` / `TicketStorage()` tự đọc LUNA_STORAGE_DIR / LUNA_TICKETS_DIR;
# mới lớp lõi không đọc môi trường, nên test lấy thư mục từ LunaSettings (tests/storage_helpers.py).

# ---- 11.1 -------------------------------------------------------------------------------

COMBOS = [" | ".join(s[1] for s in pair) for pair in itertools.combinations(DLP_SAMPLES, 2)]
COMBOS.append("\n".join(s[1] for s in DLP_SAMPLES))


@pytest.mark.parametrize("text", [s[1] for s in DLP_SAMPLES], ids=SAMPLE_IDS)
def test_property10_sanitize_is_idempotent_per_pattern(text: str) -> None:
    dlp = ZeroTrustDLP()
    once = dlp.sanitize(text).clean_text
    assert dlp.sanitize(once).clean_text == once
    assert sanitize_data(sanitize_data(text)) == sanitize_data(text)


@pytest.mark.parametrize("text", COMBOS, ids=[f"combo{i}" for i in range(len(COMBOS))])
def test_property10_sanitize_is_idempotent_on_combinations(text: str) -> None:
    dlp = ZeroTrustDLP()
    once = dlp.sanitize(text).clean_text
    assert dlp.sanitize(once).clean_text == once


def test_property10_samples_cover_every_pattern() -> None:
    dlp = ZeroTrustDLP()
    hit = {item.entity_type for _, text, _ in DLP_SAMPLES for item in dlp.sanitize(text).items}
    assert hit == set(ZeroTrustDLP.PATTERNS)


def test_sanitize_data_handles_nested_structures() -> None:
    secret = DLP_SAMPLES[6][1]
    data = {"a": [secret, {"b": (secret, 3)}], "n": 1.5, "none": None, "flag": True, "keep": "plain"}
    out = sanitize_data(data)
    flat = repr(out)
    assert secret not in flat
    assert out["n"] == 1.5 and out["none"] is None and out["flag"] is True and out["keep"] == "plain"
    assert isinstance(out["a"][1]["b"], tuple) and out["a"][1]["b"][1] == 3

    class M(BaseModel):
        title: str
        items: list[str]
        meta: dict[str, str]

    model = sanitize_model(M(title=secret, items=["x", secret], meta={"k": secret}))
    assert isinstance(model, M)
    assert secret not in model.model_dump_json()


def test_legacy_helpers_delegate_to_core(monkeypatch, tmp_path: Path) -> None:
    # cũ → mới (task 25.3): cũ kiểm `cli._dlp_sanitize_data` và `sanitize_for_mcp` cùng gọi lõi; mới
    # `cli._dlp_sanitize_data` đã bỏ vì báo cáo được lưu qua VerificationService, nên kiểm service gọi lõi.
    import luna.adapters.mcp.security as mcp_security
    from luna.application import verification

    calls: list[str] = []

    def spy(value, dlp=None):
        calls.append("core")
        return {"cleaned": True} if isinstance(value, dict) else "CLEANED"

    monkeypatch.setattr(verification, "sanitize_data", spy)
    monkeypatch.setattr(mcp_security, "sanitize_data", spy)
    assert mcp_security.sanitize_for_mcp(["y"], ZeroTrustDLP()) == "CLEANED"

    class _Report:
        overall_score, unhandled_500_errors, network_errors, verdict = 4.0, 0, 0, "PASS"

        def model_dump(self, mode="python"):
            return {"x": "y"}

    from luna.core.persistence import SessionStorage
    from luna.core.state import SessionState

    storage = SessionStorage(tmp_path)
    session = SessionState(session_id="dlp-legacy", title="t")
    storage.save(session)
    verification.VerificationService(session_storage=storage, actor="t").attach_live_report(
        session, _Report(), target="x", threshold=3.5
    )
    assert session.artifacts.live_execution_report == {"cleaned": True}
    assert calls == ["core", "core"]
    from luna import cli

    assert not hasattr(cli, "_dlp_sanitize_data")


# ---- 11.2: Property 11 ------------------------------------------------------------------



AGENT_TARGETS = ["IntakeAgent", "ReviewerAgent", "PlanningAgent", "PlanningReviewerAgent"]
DIM_KEYS = ("scope_context", "business_flow", "data_validation", "integration_api", "security_nfr", "ui_behavior")


class SecretLLM(BaseLLMProvider):
    """Returns passing structured outputs; the target agent's output carries `secret` in every string field."""

    def __init__(self, target: str, secret: str) -> None:
        self.target = target
        self.secret = secret

    def _s(self, agent: str, text: str) -> str:
        return f"{text} {self.secret}" if agent == self.target else text

    async def generate(self, prompt, system_prompt=None, temperature=0.2, max_tokens=4096) -> str:
        return "ok"

    async def generate_structured(self, prompt, schema, system_prompt=None, temperature=0.1):
        s = self._s
        if schema == IntakeAnalysisResult:
            a = "IntakeAgent"
            return IntakeAnalysisResult(
                topic=s(a, "Refund"),
                dimensions=[
                    DimensionScore(dimension_key=k, dimension_name=s(a, k), score=4.4, captured=[s(a, "ok")], gaps=[s(a, "g")])
                    for k in DIM_KEYS
                ],
                weighted_score=1.0,
                verdict=IntakeVerdict.FAIL,
                follow_up_questions=[],
                next_steps=[s(a, "n")],
            )
        if schema == ReviewVerdict:
            a = "ReviewerAgent"
            return ReviewVerdict(reviewer=s(a, "QA"), target_artifact=s(a, "Intake"), approved=True, score=4.5,
                                 critical_findings=[s(a, "none")], recommendations=[s(a, "r")])
        if schema == PlanningSpec:
            a = "PlanningAgent"
            return PlanningSpec(
                feature_name=s(a, "Refund"),
                architecture_overview=s(a, "Hexagonal"),
                api_contracts=[APIContract(method="POST", endpoint="/api/v1/refund", description=s(a, "d"),
                                           request_fields=[s(a, "id")], response_fields=[s(a, "ok")], error_codes=["400"])],
                data_model_changes=[s(a, "none")],
                tasks_breakdown=[PlanTask(task_id="T1", title=s(a, "Core"), layer="core", dependencies=[],
                                          acceptance_criteria=[s(a, "tests pass")])],
                edge_cases=[s(a, "dup")],
                definition_of_done=[s(a, "green")],
            )
        if schema == PlanningReviewVerdict:
            a = "PlanningReviewerAgent"
            return PlanningReviewVerdict(approved=True, score=4.6, architectural_risks=[s(a, "none")],
                                         missing_edge_cases=[s(a, "none")], recommendations=[s(a, "LGTM")])
        raise ValueError(schema)


def _secret_of(name: str) -> str:
    return next(s for n, _, s in DLP_SAMPLES if n == name)


def _text_of(name: str) -> str:
    return next(t for n, t, _ in DLP_SAMPLES if n == name)


@pytest.mark.parametrize("target", AGENT_TARGETS)
@pytest.mark.parametrize("sample", SAMPLE_IDS)
def test_property11_llm_secret_never_reaches_session_file(target: str, sample: str, tmp_path: Path) -> None:
    import asyncio

    from luna.agents.delivery_manager import DeliveryManager
    from luna.core.persistence import SessionStorage
    from luna.core.watchdog import WatchdogTimer

    storage = SessionStorage(tmp_path / "sessions")
    dm = DeliveryManager(
        llm=SecretLLM(target, _text_of(sample)),
        storage=storage,
        watchdog=WatchdogTimer(default_timeout_seconds=0, allow_disable=True),
    )
    asyncio.run(dm.run_isolated({"requirement": "Xây API hoàn tiền"}, session_id="p11"))
    raw = (tmp_path / "sessions" / "p11.json").read_text(encoding="utf-8")
    assert _secret_of(sample) not in raw
    assert "intake_analysis" in raw  # the agent output did reach the session (filtered)


@pytest.mark.parametrize("sample", SAMPLE_IDS)
def test_property11_direct_analyzer_paths_never_store_secret(sample: str, tmp_path: Path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from luna import cli
    from luna.adapters.mcp.server import LunaMCPService

    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    text, secret = _text_of(sample), _secret_of(sample)
    # 1. luna intake (LLM via provider)
    monkeypatch.setattr(cli, "_resolve_cli_provider", lambda *a, **k: SecretLLM("IntakeAgent", text))
    CliRunner().invoke(cli.app, ["intake", "Xây API", "--session-id", "p11-intake"])
    # 2. luna evaluate (structured payload from an external agent)
    payload = {
        "topic": f"Topic {text}",
        "dimensions": [
            {"dimension_key": k, "dimension_name": k, "score": 4.2, "captured": [f"c {text}"], "gaps": [f"g {text}"]}
            for k in DIM_KEYS
        ],
        "weighted_score": 1.0,
        "verdict": "FAIL",
        "follow_up_questions": [],
        "next_steps": [f"n {text}"],
    }
    pfile = tmp_path / "intake.json"
    pfile.write_text(json.dumps(payload), encoding="utf-8")
    CliRunner().invoke(cli.app, ["evaluate", str(pfile), "--session-id", "p11-eval"])
    # 3. MCP luna_evaluate_intake
    LunaMCPService(workspace_root=tmp_path, sessions_dir=tmp_path / "sessions").evaluate_intake(
        json.dumps(payload), session_id="p11-mcp"
    )
    for sid in ("p11-intake", "p11-eval", "p11-mcp"):
        raw = (tmp_path / "sessions" / f"{sid}.json").read_text(encoding="utf-8")
        assert secret not in raw, sid


# ---- 11.3: --json output of session data passes the DLP ---------------------------------

JSON_COMMANDS = [
    ["show", "json-sess", "--json"],
    ["sessions", "--json"],
    ["task", "list", "json-sess", "--json"],
    ["cr", "show", "CR-001", "--json"],
    ["cr", "list", "--json"],
    ["bug", "show", "BUG-001", "--json"],
]


@pytest.mark.parametrize("args", JSON_COMMANDS, ids=[" ".join(a[:2]) for a in JSON_COMMANDS])
def test_json_session_output_is_dlp_filtered(args: list[str], tmp_path: Path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from luna.cli import app
    from luna.core.state import SessionState
    from luna.core.tickets import BugTicket, ChangeRequest

    secret = _secret_of("github_token")
    sessions = tmp_path / "sessions"
    tickets = tmp_path / "tickets"
    sessions.mkdir()
    tickets.mkdir()
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(sessions))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tickets))
    # Written straight to disk, bypassing every inbound filter.
    raw = SessionState(
        session_id="json-sess",
        title=f"leak {secret}",
        artifacts={"requirement": f"token {secret}"},
        task_executions={"TASK-01": {"task_id": "TASK-01", "title": f"T {secret}"}},
    )
    (sessions / "json-sess.json").write_text(raw.model_dump_json(), encoding="utf-8")
    cr = ChangeRequest(ticket_id="CR-001", title=f"CR {secret}", description=secret, session_id="json-sess")
    (tickets / "CR-001.json").write_text(cr.model_dump_json(), encoding="utf-8")
    bug = BugTicket(ticket_id="BUG-001", title=f"BUG {secret}", description=secret, session_id="json-sess")
    (tickets / "BUG-001.json").write_text(bug.model_dump_json(), encoding="utf-8")
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.stdout
    data = json.loads(result.stdout)
    assert data["ok"] is True
    assert secret not in result.stdout
    assert "REDACTED" in result.stdout


def test_json_emitters_all_use_shared_function() -> None:
    import re

    root = Path(__file__).resolve().parent.parent / "luna"
    for rel in ("cli.py", "adapters/cli/governance_commands.py"):
        src = (root / rel).read_text(encoding="utf-8")
        assert not re.search(r"typer\.echo\(\s*json\.dumps", src), rel
        assert not re.search(r"json\.dumps\(\s*session\.model_dump", src), rel
    # cũ -> mới (task 35.1): cũ governance printed dicts through `emit_json(payload)`; mới every command prints a
    # model through `emit_model`, which sends the dumped model through the same DLP-filtered `emit_json`.
    gov = (root / "adapters/cli/governance_commands.py").read_text(encoding="utf-8")
    assert "emit_model(model)" in gov and "emit_json(" not in gov
    shared = (root / "adapters/cli/json_output.py").read_text(encoding="utf-8")
    assert "emit_json(payload, indent=indent)" in shared and "sanitize_data(payload)" in shared

# ---- 11.4: test-live response body is filtered before the session write (no code change) ---


def test_test_live_response_body_is_sanitized_before_session_write(tmp_path: Path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from luna.cli import app
    from luna.core.state import SessionState
    from tests.cli_fakes import fake_report, patch_test_live

    secret = SECRET
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    env_session_storage().save(SessionState(session_id="live-dlp", title="t"))
    report = fake_report(
        body_snippet='{"token": "' + secret + '", "email": "a.b@example.com"}',
        failure_reason="leaked " + secret,
    )
    patch_test_live(monkeypatch, report)
    target = tmp_path / "svc.py"
    target.write_text("def app():\n    return 1\n", encoding="utf-8")
    result = CliRunner().invoke(app, ["test-live", str(target), "--session-id", "live-dlp"])
    assert result.exit_code == 0, result.stdout
    raw = (tmp_path / "sessions" / "live-dlp.json").read_text(encoding="utf-8")
    assert "live_execution_report" in raw
    assert secret not in raw
    assert "a.b@example.com" not in raw
    stored = env_session_storage().get("live-dlp").artifacts.live_execution_report["scenarios_results"][0]
    assert "REDACTED" in stored["response_body_snippet"]
