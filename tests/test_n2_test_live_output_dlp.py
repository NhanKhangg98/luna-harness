"""N2: LiveHTTPDispatcher and `luna test-live` DLP-filter live responses, failure reasons and server logs."""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.core.security.dlp import ZeroTrustDLP
from luna.execution.dispatcher import LiveHTTPDispatcher
from luna.execution.models import (
    AdversarialPersona,
    AttackRiskSeverity,
    HTTPTestScenario,
    LiveExecutionReport,
)
from tests.cli_fakes import fake_report, patch_test_live
from tests.dlp_samples import SECRET

RUNNER = CliRunner()
EMAIL = "a.b@example.com"


def _failing_report() -> LiveExecutionReport:
    report = fake_report(
        body_snippet='{"token": "' + SECRET + '", "email": "' + EMAIL + '"}',
        failure_reason="server leaked " + SECRET + " to " + EMAIL,
    )
    failed = report.scenarios_results[0].model_copy(
        update={"passed": False, "failure_severity": AttackRiskSeverity.CRITICAL_EXPLOIT}
    )
    return report.model_copy(update={"scenarios_results": [failed], "passed_count": 0, "failed_count": 1})


@pytest.fixture
def run_live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    patch_test_live(monkeypatch, _failing_report())
    target = tmp_path / "svc.py"
    target.write_text("def app():\n    return 1\n", encoding="utf-8")
    saved = tmp_path / "out" / "report.md"
    result = RUNNER.invoke(app, ["test-live", str(target), "--save-report", str(saved)])
    return result, saved


def test_saved_markdown_report_holds_no_secret_or_email(run_live) -> None:
    result, saved = run_live
    assert result.exit_code in (0, 1), result.stdout
    text = saved.read_text(encoding="utf-8")
    assert SECRET not in text
    assert EMAIL not in text
    assert "REDACTED" in text


def test_console_defect_table_shows_no_secret_or_email(run_live) -> None:
    result, _ = run_live
    assert "server leaked" in result.stdout  # the defect row is printed, so the check below means something
    assert SECRET not in result.stdout
    assert EMAIL not in result.stdout


def test_report_keeps_its_verdict_and_counts_after_filtering(run_live) -> None:
    result, saved = run_live
    text = saved.read_text(encoding="utf-8")
    expected = _failing_report()
    assert expected.target_name in text
    assert f"{expected.overall_score:.2f}" in text or str(expected.overall_score) in text
    assert expected.verdict in text
    assert "- **Số ca thất bại (Failed):** `1`" in text  # the failed scenario is still counted
    assert "[CRITICAL_EXPLOIT]" in text  # and keeps its severity
    assert result.exit_code == 0  # the gate verdict is unchanged by the filtering


# ---- Dispatcher ingestion boundary (protects every adapter, not only CLI) -----------------------


def test_dispatcher_filters_execute_scenario_and_dispatch_suite_directly() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/crash":
            return httpx.Response(500, text=f"crash key={SECRET} contact={EMAIL}")
        if request.url.path == "/admin":
            return httpx.Response(200, json={"is_admin": True, "token": SECRET, "email": EMAIL})
        if request.url.path == "/neterr":
            raise httpx.ConnectError(f"failed calling https://internal/x?api_key={SECRET}")
        return httpx.Response(200, text=f"ok {SECRET} {EMAIL}")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    dispatcher = LiveHTTPDispatcher(client=client)
    scenarios = [
        HTTPTestScenario(
            scenario_id="S-PASS",
            persona=AdversarialPersona.BUSINESS_QA,
            method="GET",
            path="/ok",
            expected_status_codes=[200],
            description="ok",
        ),
        HTTPTestScenario(
            scenario_id="S-500",
            persona=AdversarialPersona.BUSINESS_QA,
            method="POST",
            path="/crash",
            body={"secret": SECRET},
            expected_status_codes=[200],
            description=f"payload for {EMAIL}",
        ),
        HTTPTestScenario(
            scenario_id="S-MA",
            persona=AdversarialPersona.RED_TEAM_HACKER,
            method="POST",
            path="/admin",
            attack_category="mass_assignment",
            body={"is_admin": True},
            expected_status_codes=[403],
            description="mass assignment",
        ),
        HTTPTestScenario(
            scenario_id="S-NET",
            persona=AdversarialPersona.BUSINESS_QA,
            method="GET",
            path="/neterr",
            expected_status_codes=[200],
            description="network error",
        ),
    ]

    single = dispatcher.execute_scenario("http://mock", scenarios[1])
    assert SECRET not in single.response_body_snippet
    assert SECRET not in single.request_payload_repr
    assert EMAIL not in single.response_body_snippet
    assert EMAIL not in single.failure_reason
    assert "REDACTED" in single.response_body_snippet

    report = dispatcher.dispatch_suite(
        base_url="http://mock",
        scenarios=scenarios,
        target_name="DirectAPI",
        server_logs=[f"TRACEBACK token={SECRET} user={EMAIL}"],
    )
    dumped = report.model_dump_json()
    markdown = report.to_markdown()
    for view in (dumped, markdown):
        assert SECRET not in view
        assert EMAIL not in view
        assert "REDACTED" in view
    # Deterministic scoring and vulnerability classification remain intact.
    assert report.passed_count == 1
    assert report.unhandled_500_errors == 1
    assert report.critical_exploits == 1
    assert report.network_errors == 1
    assert report.verdict == "FAIL"


def test_dispatcher_redacts_secret_straddling_snippet_truncation_boundary() -> None:
    # A secret starting at offset 105 straddles the 120-char response snippet cutoff; DLP must scan
    # before slicing so the first 15 chars of the secret do not leak unredacted.
    prefix_105 = "x" * 105
    body_prefix_35 = "y" * 35

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=f"{prefix_105} {SECRET} tail")

    dispatcher = LiveHTTPDispatcher(client=httpx.Client(transport=httpx.MockTransport(handler)))
    scenario = HTTPTestScenario(
        scenario_id="S-BOUNDARY",
        persona=AdversarialPersona.BUSINESS_QA,
        method="POST",
        path="/boundary",
        body=f"{body_prefix_35} {SECRET} tail",
        expected_status_codes=[200],
        description="boundary truncation",
    )
    res = dispatcher.execute_scenario("http://mock", scenario)
    secret_head = SECRET[:12]
    assert secret_head not in res.response_body_snippet
    assert secret_head not in res.request_payload_repr
    assert "[REDACTED" in res.response_body_snippet
    assert "[REDACTED" in res.request_payload_repr


def test_dispatcher_uses_injected_dlp_instance() -> None:
    custom_dlp = ZeroTrustDLP(custom_patterns={"CORP_TOKEN": re.compile(r"CORP_[A-Z0-9]{10}")})
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, text="tok=CORP_1234567890")))
    dispatcher = LiveHTTPDispatcher(client=client, dlp=custom_dlp)
    scenario = HTTPTestScenario(
        scenario_id="S-CUSTOM",
        persona=AdversarialPersona.BUSINESS_QA,
        method="GET",
        path="/custom",
        expected_status_codes=[200],
        description="custom dlp",
    )
    res = dispatcher.execute_scenario("http://mock", scenario)
    assert "CORP_1234567890" not in res.response_body_snippet
    assert "[REDACTED_CORP_TOKEN]" in res.response_body_snippet
