"""Hotfix Verification Suite (BUG-01..BUG-04 from 6-File Tech Lead Cross-Audit).

Verifies:
- BUG-01: LiveHTTPDispatcher.dispatch_suite honors custom `threshold` parameter
- BUG-02: `luna evaluate` DLP-sanitizes `session.title` before persisting to .luna/sessions
- BUG-03: IntakeAnalyzer caps contradictory high scores when unresolved `gaps` exist
- BUG-04: OpenAICompatibleProvider emits TelemetryRecordedEvent & retries short 429s;
          OpenAPIScanner + RedTeamHackerAgent detect protected endpoints from OpenAPI `security`
"""

import json
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from luna.adapters.llm.openai_compatible import OpenAICompatibleProvider
from luna.agents.red_team_hacker_agent import RedTeamHackerAgent
from luna.cli import app
from luna.core.events import EventBus, EventType, TelemetryRecordedEvent
from luna.core.persistence import SessionStorage
from luna.execution.discovery.openapi_scanner import OpenAPIScanner
from luna.execution.dispatcher import LiveHTTPDispatcher
from luna.execution.models import AdversarialPersona, AttackRiskSeverity, HTTPTestScenario
from luna.phases.b0_intake.analyzer import IntakeAnalyzer
from luna.phases.b0_intake.models import DimensionScore, IntakeAnalysisResult, IntakeVerdict


def test_bug01_dispatcher_honors_custom_threshold():
    """BUG-01: dispatch_suite must enforce the caller's custom threshold instead of hardcoded 3.5."""
    transport = httpx.MockTransport(lambda req: httpx.Response(400, text="Bad Request"))
    dispatcher = LiveHTTPDispatcher(client=httpx.Client(transport=transport))
    scenario = HTTPTestScenario(
        scenario_id="ERG_1",
        persona=AdversarialPersona.BUSINESS_QA,
        method="POST",
        path="/submit",
        expected_status_codes=[200],
        severity_if_failed=AttackRiskSeverity.ERGONOMIC_DEFECT,
        description="Ergonomic check",
    )

    # 1 ergonomic defect -> score = 4.7
    rep_loose = dispatcher.dispatch_suite("http://mock", [scenario], threshold=3.5)
    assert rep_loose.overall_score == 4.7
    assert rep_loose.verdict == "WARN"

    rep_strict = dispatcher.dispatch_suite("http://mock", [scenario], threshold=4.8)
    assert rep_strict.overall_score == 4.7
    assert rep_strict.verdict == "FAIL"


def test_bug02_cli_evaluate_dlp_sanitizes_session_title(tmp_path: Path, monkeypatch):
    """BUG-02: `luna evaluate` must redact PII/secrets in extracted topic before saving session.title."""
    storage_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(storage_dir))

    payload = {
        "topic": "Payment for ceo@corp.vn with key sk-1234567890abcdefghij12345",
        "dimensions": [
            {"dimension_key": "scope_context", "dimension_name": "Scope", "score": 4.0, "captured": ["A"], "gaps": []},
            {"dimension_key": "business_flow", "dimension_name": "Flow", "score": 4.0, "captured": ["B"], "gaps": []},
            {"dimension_key": "data_validation", "dimension_name": "Data", "score": 4.0, "captured": ["C"], "gaps": []},
            {"dimension_key": "integration_api", "dimension_name": "API", "score": 4.0, "captured": ["D"], "gaps": []},
            {"dimension_key": "security_nfr", "dimension_name": "Sec", "score": 4.0, "captured": ["E"], "gaps": []},
            {"dimension_key": "ui_behavior", "dimension_name": "UI", "score": 4.0, "captured": ["F"], "gaps": []},
        ],
        "weighted_score": 1.0,
        "verdict": "FAIL",
        "follow_up_questions": [],
        "next_steps": [],
    }
    payload_file = tmp_path / "intake.json"
    payload_file.write_text(json.dumps(payload), encoding="utf-8")

    runner = CliRunner()
    res = runner.invoke(app, ["evaluate", str(payload_file), "--session-id", "eval-dlp-01"])
    assert res.exit_code == 2  # CR-002: PASS via luna evaluate stops at HITL_PENDING (exit 2)

    saved = SessionStorage(storage_dir=storage_dir).get("eval-dlp-01")
    assert saved is not None
    assert "ceo@corp.vn" not in saved.title
    assert "sk-1234567890abcdefghij12345" not in saved.title
    assert "[REDACTED_" in saved.title


def test_bug03_intake_analyzer_caps_score_gaps_contradiction():
    """BUG-03: High score (>=4.5 with gaps, or >=4.0 with >=3 gaps) must be capped deterministically."""
    bus = EventBus()
    captured_events = []
    bus.subscribe(lambda ev: captured_events.append(ev))
    analyzer = IntakeAnalyzer(event_bus=bus, threshold=3.5)

    contradictory = IntakeAnalysisResult(
        topic="Contradictory Spec",
        dimensions=[
            DimensionScore(
                dimension_key="scope_context",
                dimension_name="Scope",
                score=5.0,
                captured=["Has objective"],
                gaps=["Missing target users"],
            ),
            DimensionScore(
                dimension_key="business_flow",
                dimension_name="Flow",
                score=4.2,
                captured=["Basic happy path"],
                gaps=["Missing timeout", "Missing retry", "Missing rollback"],
            ),
            DimensionScore(dimension_key="data_validation", dimension_name="Data", score=4.0, captured=["Schema"], gaps=[]),
            DimensionScore(dimension_key="integration_api", dimension_name="API", score=4.0, captured=["REST"], gaps=[]),
            DimensionScore(dimension_key="security_nfr", dimension_name="Sec", score=4.0, captured=["JWT"], gaps=[]),
            DimensionScore(dimension_key="ui_behavior", dimension_name="UI", score=4.0, captured=["Loading"], gaps=[]),
        ],
        weighted_score=5.0,
        verdict=IntakeVerdict.PASS,
    )

    evaluated = analyzer.evaluate_verdict_sync(contradictory, session_id="bug03-test")
    scores = {d.dimension_key: d.score for d in evaluated.dimensions}
    assert scores["scope_context"] == 3.5
    assert scores["business_flow"] == 3.0
    warnings = captured_events[-1].evidence["integrity_warnings"]
    assert len(warnings) == 2


@pytest.mark.asyncio
async def test_bug04_openai_compatible_telemetry_retry_and_openapi_security():
    """BUG-04: OpenAICompatibleProvider emits telemetry & retries short 429s; OpenAPI `security` drives auth probes."""
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0.01"}, text="Rate limited")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "DeepSeek OK"}}],
                "usage": {
                    "prompt_tokens": 800,
                    "completion_tokens": 200,
                    "total_tokens": 1000,
                    "completion_tokens_details": {"reasoning_tokens": 120},
                },
            },
        )

    bus = EventBus()
    tel_events: list[TelemetryRecordedEvent] = []
    bus.subscribe(lambda ev: tel_events.append(ev) if isinstance(ev, TelemetryRecordedEvent) else None)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = OpenAICompatibleProvider(
            api_key="sk-test-secret-01234567890123456789",
            model="deepseek-reasoner",
            base_url="https://api.deepseek.com/v1",
            max_retries=2,
            event_bus=bus,
            session_id="bug04-oai",
            client=mock_client,
        )
        reply = await provider.generate("Ping")

    assert reply == "DeepSeek OK"
    assert attempts == 2
    assert len(tel_events) == 1
    assert tel_events[0].event_type == EventType.TELEMETRY_RECORDED
    assert tel_events[0].thought_tokens == 120
    assert tel_events[0].total_tokens == 1000
    assert tel_events[0].estimated_cost_usd > 0.0

    # OpenAPI `security` marks `/api/v1/export` as protected even without 'admin'/'auth' in URL
    openapi_doc = {
        "openapi": "3.0.0",
        "paths": {
            "/api/v1/export": {
                "get": {
                    "summary": "Export financial ledger",
                    "security": [{"bearerAuth": []}],
                    "responses": {"200": {"description": "OK"}},
                }
            },
            "/api/v1/public-ping": {
                "get": {
                    "summary": "Public health",
                    "security": [],
                    "responses": {"200": {"description": "OK"}},
                }
            },
        },
    }
    endpoints = OpenAPIScanner.from_openapi_schema(openapi_doc)
    by_path = {ep.path: ep for ep in endpoints}
    assert by_path["/api/v1/export"].requires_auth is True
    assert by_path["/api/v1/public-ping"].requires_auth is False

    red_team = RedTeamHackerAgent()
    scenarios = red_team.generate_scenarios_sync(endpoints)
    export_auth = next(s for s in scenarios if s.path == "/api/v1/export" and "AUTH_BYPASS" in s.scenario_id)
    assert 200 not in export_auth.expected_status_codes
    assert 401 in export_auth.expected_status_codes
