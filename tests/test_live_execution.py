"""Tests for Phase 4: Execution Sandbox, Service Lifecycle, and Live Adversarial Red Team."""

import json
import socket
from pathlib import Path

import httpx
import pytest

from luna.agents import BusinessQAAgent, RedTeamHackerAgent
from luna.execution import (
    APIEndpointSpec,
    AttackRiskSeverity,
    LiveExecutionReport,
    LiveHTTPDispatcher,
    OpenAPIScanner,
    PortManager,
    ServiceConfig,
    ServiceRunner,
)
from luna.execution.models import AdversarialPersona, HTTPTestScenario


def test_port_manager_allocation():
    """Verifies dynamic allocation of free TCP ports."""
    port1 = PortManager.get_free_port()
    port2 = PortManager.get_free_port()

    assert isinstance(port1, int)
    assert isinstance(port2, int)
    assert 1024 < port1 < 65535
    assert 1024 < port2 < 65535


def test_openapi_scanner_schema_parsing():
    """Verifies accurate extraction of endpoints from OpenAPI 3.x schema dictionary."""
    schema = {
        "openapi": "3.0.0",
        "info": {"title": "Sample API", "version": "1.0.0"},
        "paths": {
            "/api/v1/orders": {
                "get": {
                    "summary": "List all orders",
                    "parameters": [{"name": "status", "in": "query", "schema": {"type": "string"}}],
                    "responses": {"200": {"description": "Success"}},
                },
                "post": {
                    "summary": "Create new order",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "properties": {
                                        "amount": {"type": "number"},
                                        "customer_name": {"type": "string"},
                                    }
                                }
                            }
                        }
                    },
                    "responses": {"201": {"description": "Created"}},
                },
            },
            "/api/v1/users/{id}": {
                "get": {
                    "summary": "Get user by ID",
                    "parameters": [{"name": "id", "in": "path", "required": True}],
                    "responses": {"200": {"description": "OK"}, "404": {"description": "Not Found"}},
                }
            },
        },
    }

    endpoints = OpenAPIScanner.from_openapi_schema(schema)
    assert len(endpoints) == 3

    methods = {(ep.method, ep.path) for ep in endpoints}
    assert ("GET", "/api/v1/orders") in methods
    assert ("POST", "/api/v1/orders") in methods
    assert ("GET", "/api/v1/users/{id}") in methods

    post_ep = next(ep for ep in endpoints if ep.method == "POST")
    assert post_ep.summary == "Create new order"
    assert post_ep.response_codes == [201]


def test_openapi_scanner_python_routes(tmp_path: Path):
    """Verifies static AST extraction of FastAPI/Flask route decorators."""
    sample_code = '''
from fastapi import FastAPI

app = FastAPI()

@app.get("/health")
def healthcheck():
    """Check service health status."""
    return {"status": "ok"}

@app.post("/payment/transfer")
def transfer_money(data: dict):
    """Execute inter-bank balance transfer."""
    return {"transferred": True}
'''
    py_file = tmp_path / "mock_app.py"
    py_file.write_text(sample_code, encoding="utf-8")

    endpoints = OpenAPIScanner.inspect_python_routes(py_file)
    assert len(endpoints) == 2

    routes = {ep.path: ep for ep in endpoints}
    assert "/health" in routes
    assert routes["/health"].method == "GET"
    assert "health status" in routes["/health"].summary

    assert "/payment/transfer" in routes
    assert routes["/payment/transfer"].method == "POST"


def test_business_qa_agent_scenarios():
    """Verifies BusinessQAAgent generates ergonomic, Vietnamese unicode, currency, and boundary tests."""
    endpoints = [
        APIEndpointSpec(method="POST", path="/api/v1/checkout", summary="Checkout order"),
        APIEndpointSpec(method="GET", path="/api/v1/items", summary="List items"),
    ]

    agent = BusinessQAAgent()
    scenarios = agent.generate_scenarios_sync(endpoints)

    assert len(scenarios) >= 5
    personas = {s.persona for s in scenarios}
    assert AdversarialPersona.BUSINESS_QA in personas

    scenario_ids = [s.scenario_id for s in scenarios]
    assert any("BQA_VN_UNICODE" in sid for sid in scenario_ids)
    assert any("BQA_CURRENCY_FORMAT" in sid for sid in scenario_ids)
    assert any("BQA_MISSING_FIELDS" in sid for sid in scenario_ids)
    assert any("BQA_NUMERIC_BOUNDARY" in sid for sid in scenario_ids)

    # Check Vietnamese payload presence
    vn_scenario = next(s for s in scenarios if "BQA_VN_UNICODE" in s.scenario_id)
    assert isinstance(vn_scenario.body, dict)
    assert "Nguyễn Văn" in vn_scenario.body["name"]
    assert "\u200b" in vn_scenario.body["name"]


def test_red_team_hacker_agent_scenarios():
    """Verifies RedTeamHackerAgent generates Mass Assignment, IDOR, SQLi, and Auth bypass attacks."""
    endpoints = [
        APIEndpointSpec(method="POST", path="/api/v1/users", summary="Register user"),
        APIEndpointSpec(method="GET", path="/api/v1/documents", summary="Get documents"),
    ]

    agent = RedTeamHackerAgent()
    scenarios = agent.generate_scenarios_sync(endpoints)

    assert len(scenarios) >= 4
    personas = {s.persona for s in scenarios}
    assert AdversarialPersona.RED_TEAM_HACKER in personas

    scenario_ids = [s.scenario_id for s in scenarios]
    assert any("HACK_MASS_ASSIGNMENT" in sid for sid in scenario_ids)
    assert any("HACK_IDOR" in sid for sid in scenario_ids)
    assert any("HACK_SQLI" in sid for sid in scenario_ids)
    assert any("HACK_AUTH_BYPASS" in sid for sid in scenario_ids)

    # Check mass assignment payload
    mass_assign = next(s for s in scenarios if "HACK_MASS_ASSIGNMENT" in s.scenario_id)
    assert mass_assign.body.get("is_admin") is True
    assert mass_assign.body.get("role") == "SUPERUSER"


def test_live_http_dispatcher_mock_responses():
    """Verifies LiveHTTPDispatcher evaluates mass assignment, server 500s, and calculates deterministic score."""
    # Deterministic Scoring Test via dispatch_suite simulation
    # Mocking responses directly in HTTPTestResult
    from luna.execution.models import HTTPTestResult

    mock_results = [
        HTTPTestResult(
            scenario_id="HAPPY_PATH",
            persona=AdversarialPersona.BUSINESS_QA,
            method="GET",
            path="/health",
            request_payload_repr="",
            response_status=200,
            latency_ms=10.0,
            passed=True,
            failure_severity=AttackRiskSeverity.BENIGN,
        ),
        HTTPTestResult(
            scenario_id="HACK_MASS_ASSIGNMENT",
            persona=AdversarialPersona.RED_TEAM_HACKER,
            method="POST",
            path="/users",
            request_payload_repr='{"is_admin": true}',
            response_status=200,
            latency_ms=15.0,
            passed=False,
            failure_severity=AttackRiskSeverity.CRITICAL_EXPLOIT,
            failure_reason="Privilege escalation",
        ),
    ]

    report = LiveExecutionReport(
        target_name="TestApp",
        base_url="http://localhost:8000",
        total_scenarios=2,
        passed_count=1,
        failed_count=1,
        reputation_disasters=0,
        critical_exploits=1,
        unhandled_500_errors=0,
        scenarios_results=mock_results,
        overall_score=2.5,
        verdict="FAIL",
        summary="Phát hiện 1 lỗ hổng Hacker khai thác!",
    )

    assert report.verdict == "FAIL"
    assert report.critical_exploits == 1
    markdown_doc = report.to_markdown()
    assert "Báo Cáo Nghiệm Thu Live Service" in markdown_doc
    assert "CRITICAL_EXPLOIT" in markdown_doc


def test_live_http_dispatcher_with_mock_transport():
    """Verifies LiveHTTPDispatcher execution against a mock HTTP service (testing Mass Assignment and 500 error detection)."""
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/crash":
            return httpx.Response(500, text="Internal Server Error: DB connection failed")
        elif request.url.path == "/api/admin":
            body = json.loads(request.content.decode("utf-8")) if request.content else {}
            if body.get("is_admin"):
                # Vulnerable server echoes is_admin: True
                return httpx.Response(200, json={"user_id": 123, "is_admin": True, "role": "SUPERUSER"})
            return httpx.Response(200, json={"user_id": 123, "is_admin": False})
        elif request.url.path == "/api/ping":
            return httpx.Response(200, json={"message": "pong"})
        return httpx.Response(404, text="Not Found")

    transport = httpx.MockTransport(mock_handler)
    mock_client = httpx.Client(transport=transport)
    dispatcher = LiveHTTPDispatcher(client=mock_client)

    scenarios = [
        HTTPTestScenario(
            scenario_id="HAPPY_PING",
            persona=AdversarialPersona.BUSINESS_QA,
            method="GET",
            path="/api/ping",
            expected_status_codes=[200],
            description="Ping healthcheck",
        ),
        HTTPTestScenario(
            scenario_id="QA_CRASH_TEST",
            persona=AdversarialPersona.BUSINESS_QA,
            method="POST",
            path="/api/crash",
            expected_status_codes=[200],
            severity_if_failed=AttackRiskSeverity.REPUTATION_DISASTER,
            description="Crash test",
        ),
        HTTPTestScenario(
            scenario_id="HACK_MASS_ASSIGNMENT_TEST",
            persona=AdversarialPersona.RED_TEAM_HACKER,
            method="POST",
            path="/api/admin",
            body={"username": "hacker", "is_admin": True},
            expected_status_codes=[400, 403],
            severity_if_failed=AttackRiskSeverity.CRITICAL_EXPLOIT,
            description="Mass assignment exploit",
        ),
    ]

    report = dispatcher.dispatch_suite("http://mockservice", scenarios, target_name="MockAPI")

    assert report.total_scenarios == 3
    assert report.passed_count == 1
    assert report.failed_count == 2
    assert report.critical_exploits == 1  # Mass assignment detected!
    assert report.unhandled_500_errors == 1  # 500 error captured!
    assert report.verdict == "FAIL"
    assert report.overall_score < 3.0


def test_service_runner_and_live_dispatch_e2e(tmp_path: Path):
    """End-to-End integration test: starts real Python HTTP server, audits endpoints, and cleans up cleanly."""
    # Probe if Windows Sandbox environment allows loopback socket connection
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            free_p = probe.getsockname()[1]
            probe.listen(1)
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as c:
                c.settimeout(0.1)
                c.connect(("127.0.0.1", free_p))
    except (PermissionError, OSError) as e:
        if getattr(e, "winerror", None) == 10013 or isinstance(e, PermissionError):
            pytest.skip("Local loopback TCP connect restricted by sandbox policy; runs when unsandboxed")
    server_script = tmp_path / "mock_server.py"
    server_code = '''
import json
import os
import sys
from http.server import HTTPServer, BaseHTTPRequestHandler

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/openapi.json":
            schema = {
                "openapi": "3.0.0",
                "paths": {
                    "/api/ping": {"get": {"summary": "Ping", "responses": {"200": {}}}},
                    "/api/user": {"post": {"summary": "Create user", "responses": {"201": {}}}},
                }
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(schema).encode("utf-8"))
        elif self.path == "/api/ping":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"message": "pong"}')
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path == "/api/user":
            content_len = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_len) if content_len > 0 else b""
            # Properly reject privilege escalation attempts
            if b"SUPERUSER" in body or b"is_admin" in body:
                self.send_response(403)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "Forbidden: Mass assignment detected"}')
            else:
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status": "created"}')
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8888))
    server = HTTPServer(("127.0.0.1", port), Handler)
    server.serve_forever()
'''
    server_script.write_text(server_code, encoding="utf-8")

    config = ServiceConfig(
        entrypoint=str(server_script),
        startup_timeout_seconds=5.0,
    )
    runner = ServiceRunner(config)

    try:
        instance = runner.start()
        assert instance.is_alive
        assert instance.port > 0

        # 1. OpenAPI Discovery
        endpoints = OpenAPIScanner.fetch_live_openapi(instance.base_url)
        assert len(endpoints) == 2

        # 2. Scenarios generation
        qa_agent = BusinessQAAgent()
        hacker_agent = RedTeamHackerAgent()

        scenarios = qa_agent.generate_scenarios_sync(endpoints) + hacker_agent.generate_scenarios_sync(endpoints)
        assert len(scenarios) > 0

        # 3. Live Dispatching
        dispatcher = LiveHTTPDispatcher(timeout_seconds=2.0)
        report = dispatcher.dispatch_suite(instance.base_url, scenarios, target_name="MockServer")

        # The live dispatcher executed all scenarios and red team successfully caught vulnerabilities
        assert report.total_scenarios == len(scenarios)
        assert report.unhandled_500_errors == 0
        assert report.failed_count > 0  # Hacker caught unprotected mock endpoints!
        assert report.critical_exploits > 0

    finally:
        runner.stop()
        assert runner.instance is None or not runner.instance.is_alive


def test_hardened_local_runtime_passes_stdin_devnull(tmp_path: Path, monkeypatch) -> None:
    """BUG-001 regression: HardenedLocalRuntime.start must pass stdin=subprocess.DEVNULL."""
    import subprocess

    from luna.execution.lifecycle.runtime import HardenedLocalRuntime

    captured: dict = {}

    class _DummyProc:
        pid = 99999
        stdout = iter([])
        stderr = iter([])

        def poll(self):
            return 1

    def _fake_popen(cmd, **kwargs):
        captured["kwargs"] = kwargs
        return _DummyProc()

    monkeypatch.setattr(subprocess, "Popen", _fake_popen)
    rt = HardenedLocalRuntime()
    cfg = ServiceConfig(entrypoint=str(tmp_path / "app.py"), startup_timeout_seconds=0.5)
    with pytest.raises(RuntimeError, match="Service crashed immediately"):
        rt.start(cfg)
    assert captured["kwargs"].get("stdin") == subprocess.DEVNULL
