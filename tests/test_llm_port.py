"""Requirement 18: LLM_Port lives in luna.core and layering is checked automatically."""

import ast
import inspect
import warnings
from pathlib import Path

import pytest

import luna
from luna.core.ports.llm import BaseLLMProvider

LUNA_ROOT = Path(luna.__file__).parent


def test_llm_port_is_defined_in_core() -> None:
    assert BaseLLMProvider.__module__ == "luna.core.ports.llm"
    assert inspect.isabstract(BaseLLMProvider)
    assert BaseLLMProvider.__abstractmethods__ == {"generate", "generate_structured"}


def test_core_llm_port_imports_nothing_from_luna() -> None:
    tree = ast.parse((LUNA_ROOT / "core" / "ports" / "llm.py").read_text(encoding="utf-8"))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
        elif isinstance(node, ast.Import):
            imported.extend(a.name for a in node.names)
    assert not [m for m in imported if m == "luna" or m.startswith("luna.")]


def test_old_import_path_returns_same_class_and_warns() -> None:
    import luna.adapters.llm.base as old

    with pytest.warns(DeprecationWarning, match="luna.core.ports.llm"):
        old_cls = old.BaseLLMProvider
    assert old_cls is BaseLLMProvider

    with pytest.warns(DeprecationWarning):
        from luna.adapters.llm.base import BaseLLMProvider as imported

    assert imported is BaseLLMProvider


def test_old_import_path_unknown_name_raises_attribute_error() -> None:
    import luna.adapters.llm.base as old

    with pytest.raises(AttributeError):
        old.NoSuchName  # noqa: B018


def test_package_level_import_does_not_warn() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        from luna.adapters.llm import BaseLLMProvider as from_package

    assert from_package is BaseLLMProvider


def _build_intake_agent() -> object:
    from luna.agents.intake_agent import IntakeAgent

    return IntakeAgent()


def _build_planning_agent() -> object:
    from luna.agents.planning_agent import PlanningAgent

    return PlanningAgent()


def _build_reviewer_agent() -> object:
    from luna.agents.reviewer_agent import ReviewerAgent

    return ReviewerAgent()


def _build_planning_reviewer_agent() -> object:
    from luna.agents.planning_reviewer_agent import PlanningReviewerAgent

    return PlanningReviewerAgent()


def _build_delivery_manager() -> object:
    from luna.agents.delivery_manager import DeliveryManager

    return DeliveryManager()


def _build_planning_engine() -> object:
    from luna.phases.b0_planning.planner import PlanningEngine

    return PlanningEngine()


def _call_intake_analyze() -> object:
    import asyncio

    from luna.phases.b0_intake.analyzer import IntakeAnalyzer

    # Owner option A (2026-12-05): construction is allowed; the model call is not.
    return asyncio.run(IntakeAnalyzer().analyze("Build a login page"))


@pytest.mark.parametrize(
    ("component", "build"),
    [
        ("IntakeAgent", _build_intake_agent),
        ("PlanningAgent", _build_planning_agent),
        ("ReviewerAgent", _build_reviewer_agent),
        ("PlanningReviewerAgent", _build_planning_reviewer_agent),
        ("DeliveryManager", _build_delivery_manager),
        ("PlanningEngine", _build_planning_engine),
        ("IntakeAnalyzer", _call_intake_analyze),
    ],
)
def test_agent_or_phase_without_llm_raises_configuration_error(
    component: str, build: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    from luna.core.errors import ConfigurationError, LLMProviderRequiredError

    # A real key in the environment must not bring back the silent GeminiProvider() default.
    monkeypatch.setenv("GEMINI_API_KEY", "AIza" + "x" * 35)
    with pytest.raises(LLMProviderRequiredError) as info:
        build()  # type: ignore[operator]
    assert isinstance(info.value, ConfigurationError)
    assert info.value.code == "LLM_PROVIDER_REQUIRED"
    assert info.value.details["component"] == component


def test_delivery_manager_names_each_role_without_a_provider() -> None:
    from luna.agents.delivery_manager import DeliveryManager
    from luna.core.errors import LLMProviderRequiredError
    from tests.llm_fakes import NoCallLLM

    with pytest.raises(LLMProviderRequiredError) as info:
        DeliveryManager(intake_llm=NoCallLLM(), reviewer_llm=NoCallLLM())
    assert info.value.details["missing_roles"] == ["planning_llm", "planning_reviewer_llm"]


def test_delivery_manager_uses_llm_for_roles_without_their_own_provider() -> None:
    from luna.agents.delivery_manager import DeliveryManager
    from tests.llm_fakes import NoCallLLM

    shared, reviewer = NoCallLLM(), NoCallLLM()
    dm = DeliveryManager(llm=shared, reviewer_llm=reviewer)
    assert dm.reviewer_llm is reviewer
    assert dm.intake_llm is shared
    assert dm.planning_llm is shared
    assert dm.planning_reviewer_llm is shared


@pytest.mark.parametrize("agent_name", ["BusinessQAAgent", "RedTeamHackerAgent", "BreakerAgent"])
def test_agents_without_llm_requirement_still_construct(agent_name: str) -> None:
    # BreakerAgent is deterministic (integrity, SAST, fuzzing, scoring) and never calls a model;
    # before task 23.3 it got a provider from ModelTierRegistry it did not use.
    from luna import agents

    agent = getattr(agents, agent_name)()
    assert agent.llm is None


def test_intake_scaffold_runs_without_llm() -> None:
    import asyncio

    from luna.phases.b0_intake.analyzer import IntakeAnalyzer
    from luna.phases.b0_intake.models import IntakeAnalysisResult

    dims = ["scope_context", "business_flow", "data_validation", "integration_api", "security_nfr", "ui_behavior"]
    result = IntakeAnalysisResult.model_validate(
        {
            "topic": "t",
            "dimensions": [
                {"dimension_key": k, "dimension_name": k, "score": 4.2, "captured": ["c"], "gaps": []} for k in dims
            ],
            "weighted_score": 1.0,
            "verdict": "FAIL",
            "follow_up_questions": [],
            "next_steps": [],
        }
    )
    analyzer = IntakeAnalyzer()
    assert analyzer.llm is None
    scored = asyncio.run(analyzer.evaluate_verdict(result, session_id="no-llm"))
    assert scored.verdict.value == "PASS"
    assert analyzer.evaluate_verdict_sync(result, session_id="no-llm").verdict.value == "PASS"


def test_cli_evaluate_and_mcp_evaluate_intake_run_without_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from typer.testing import CliRunner

    from luna.adapters.mcp.server import LunaMCPService
    from luna.cli import app

    for name in ("GEMINI_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    dims = ["scope_context", "business_flow", "data_validation", "integration_api", "security_nfr", "ui_behavior"]
    payload = {
        "topic": "offline",
        "dimensions": [
            {"dimension_key": k, "dimension_name": k, "score": 4.2, "captured": ["c"], "gaps": []} for k in dims
        ],
        "weighted_score": 1.0,
        "verdict": "FAIL",
        "follow_up_questions": [],
        "next_steps": [],
    }
    pfile = tmp_path / "bridge.json"
    pfile.write_text(json.dumps(payload), encoding="utf-8")

    res = CliRunner().invoke(app, ["evaluate", str(pfile), "--session-id", "offline-eval"])
    assert res.exit_code == 2, res.output  # PASS self-evaluated → HITL_PENDING, no provider error
    assert "LLM_PROVIDER_REQUIRED" not in res.output

    raw = LunaMCPService(workspace_root=tmp_path, sessions_dir=tmp_path / "mcp-sessions").evaluate_intake(
        json.dumps(payload), session_id="offline-mcp"
    )
    assert json.loads(raw)["ok"] is True


def test_every_provider_adapter_implements_the_core_port() -> None:
    from luna.adapters.llm import (
        AntigravityNativeProvider,
        GeminiProvider,
        OpenAICompatibleProvider,
    )

    for provider in (GeminiProvider, OpenAICompatibleProvider, AntigravityNativeProvider):
        assert issubclass(provider, BaseLLMProvider)


def test_antigravity_provider_selects_sample_payload_by_schema_name() -> None:
    import asyncio

    from pydantic import BaseModel, Field

    from luna.adapters.llm.antigravity import AntigravityNativeProvider
    from luna.agents.planning_reviewer_agent import PlanningReviewVerdict
    from luna.agents.reviewer_agent import ReviewVerdict
    from luna.phases.b0_intake.models import IntakeAnalysisResult
    from luna.phases.b0_planning.models import PlanningSpec

    provider = AntigravityNativeProvider(allow_demo_fallback=True)

    def demo(schema: type[BaseModel]) -> BaseModel:
        return asyncio.run(provider.generate_structured("p", schema))

    for real in (IntakeAnalysisResult, PlanningSpec, ReviewVerdict, PlanningReviewVerdict):
        assert isinstance(demo(real), real)

    # Selection is by NAME: a different class called `ReviewVerdict` still gets the sample payload,
    # which proves the adapter does not compare against the class imported from luna.agents.
    class ReviewVerdict_(BaseModel):
        reviewer: str
        target_artifact: str
        approved: bool
        score: float = Field(ge=1.0, le=5.0)
        critical_findings: list[str] = Field(default_factory=list)
        recommendations: list[str] = Field(default_factory=list)

    ReviewVerdict_.__name__ = "ReviewVerdict"
    stand_in = demo(ReviewVerdict_)
    assert type(stand_in) is ReviewVerdict_
    assert stand_in.approved is True  # type: ignore[attr-defined]

    class Unknown(BaseModel):
        x: int = 0

    with pytest.raises(RuntimeError, match="demo fixture"):
        demo(Unknown)


def test_adapters_do_not_import_agents() -> None:
    offenders: list[str] = []
    for path in (LUNA_ROOT / "adapters").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            offenders += [f"{path.relative_to(LUNA_ROOT)}: {n}" for n in names if n == "luna.agents" or n.startswith("luna.agents.")]
    assert offenders == []
