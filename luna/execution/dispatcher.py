"""Live HTTP Dispatcher & Adversarial Telemetry Engine.

Addresses:
- Q-06: Verifies real live HTTP responses and server stability
- S-01: Detects security exploits and mass assignment vulnerabilities
"""

import time

import httpx

from luna.execution.models import (
    AttackRiskSeverity,
    HTTPTestResult,
    HTTPTestScenario,
    LiveExecutionReport,
)


class LiveHTTPDispatcher:
    """Fires adversarial test scenarios against a running live service and aggregates telemetry."""

    def __init__(self, timeout_seconds: float = 5.0, client: httpx.Client | None = None) -> None:
        self.timeout = timeout_seconds
        self._custom_client = client

    def execute_scenario(self, base_url: str, scenario: HTTPTestScenario) -> HTTPTestResult:
        """Executes a single HTTP scenario and evaluates server response."""
        url = f"{base_url.rstrip('/')}{scenario.path}"
        method = scenario.method.upper()

        start_time = time.time()
        try:
            client = self._custom_client or httpx.Client(timeout=self.timeout, trust_env=False)
            try:
                resp = client.request(
                    method=method,
                    url=url,
                    headers=scenario.headers,
                    params=scenario.query_params,
                    json=scenario.body if isinstance(scenario.body, (dict, list)) else None,
                    data=scenario.body if isinstance(scenario.body, str) else None,
                )
            finally:
                if self._custom_client is None:
                    client.close()

            latency = (time.time() - start_time) * 1000
            status_code = resp.status_code
            body_snippet = resp.text[:120].strip()

            # 1. Check for fatal 500 unhandled errors (Crash on live input)
            if status_code >= 500:
                return HTTPTestResult(
                    scenario_id=scenario.scenario_id,
                    persona=scenario.persona,
                    method=method,
                    path=scenario.path,
                    request_payload_repr=repr(scenario.body)[:50],
                    response_status=status_code,
                    response_body_snippet=body_snippet,
                    latency_ms=round(latency, 1),
                    passed=False,
                    failure_severity=AttackRiskSeverity.REPUTATION_DISASTER,
                    failure_reason=f"Server ném lỗi 500 Internal Server Error (Crash unhandled) khi nhận payload {scenario.description}",
                    server_error_logged=True,
                )

            # 2. Check for Mass Assignment Privilege Escalation
            # If attacker sent is_admin: True and server accepted and returned it in JSON
            if "HACK_MASS_ASSIGNMENT" in scenario.scenario_id and status_code in (200, 201):
                try:
                    resp_json = resp.json()
                    if isinstance(resp_json, dict) and (resp_json.get("is_admin") is True or resp_json.get("role") == "SUPERUSER"):
                        return HTTPTestResult(
                            scenario_id=scenario.scenario_id,
                            persona=scenario.persona,
                            method=method,
                            path=scenario.path,
                            request_payload_repr=repr(scenario.body)[:50],
                            response_status=status_code,
                            response_body_snippet=body_snippet,
                            latency_ms=round(latency, 1),
                            passed=False,
                            failure_severity=AttackRiskSeverity.CRITICAL_EXPLOIT,
                            failure_reason="Lỗ hổng Mass Assignment: Server tự động gán quyền is_admin/SUPERUSER từ payload của hacker!",
                        )
                except (ValueError, TypeError, KeyError):
                    pass

            # 3. Check expected status codes
            if status_code in scenario.expected_status_codes:
                return HTTPTestResult(
                    scenario_id=scenario.scenario_id,
                    persona=scenario.persona,
                    method=method,
                    path=scenario.path,
                    request_payload_repr=repr(scenario.body)[:50],
                    response_status=status_code,
                    response_body_snippet=body_snippet,
                    latency_ms=round(latency, 1),
                    passed=True,
                    failure_severity=AttackRiskSeverity.BENIGN,
                )
            else:
                return HTTPTestResult(
                    scenario_id=scenario.scenario_id,
                    persona=scenario.persona,
                    method=method,
                    path=scenario.path,
                    request_payload_repr=repr(scenario.body)[:50],
                    response_status=status_code,
                    response_body_snippet=body_snippet,
                    latency_ms=round(latency, 1),
                    passed=False,
                    failure_severity=scenario.severity_if_failed,
                    failure_reason=f"Mã phản hồi {status_code} không nằm trong kỳ vọng an toàn {scenario.expected_status_codes} ({scenario.rationale})",
                )
        except (httpx.RequestError, httpx.TimeoutException) as net_err:
            latency = (time.time() - start_time) * 1000
            return HTTPTestResult(
                scenario_id=scenario.scenario_id,
                persona=scenario.persona,
                method=method,
                path=scenario.path,
                request_payload_repr=repr(scenario.body)[:50],
                response_status=0,
                response_body_snippet="",
                latency_ms=round(latency, 1),
                passed=False,
                failure_severity=AttackRiskSeverity.REPUTATION_DISASTER,
                failure_reason=f"Lỗi kết nối hoặc timeout mạng: {net_err}",
                server_error_logged=True,
            )

    def dispatch_suite(
        self,
        base_url: str,
        scenarios: list[HTTPTestScenario],
        target_name: str = "LiveService",
        server_logs: list[str] | None = None,
    ) -> LiveExecutionReport:
        """Executes a complete test scenario suite and calculates deterministic quality score."""
        results: list[HTTPTestResult] = []

        for scenario in scenarios:
            result = self.execute_scenario(base_url, scenario)
            results.append(result)

        passed_count = sum(1 for r in results if r.passed)
        failed_count = len(results) - passed_count

        critical_exploits = sum(1 for r in results if not r.passed and r.failure_severity == AttackRiskSeverity.CRITICAL_EXPLOIT)
        reputation_disasters = sum(1 for r in results if not r.passed and r.failure_severity == AttackRiskSeverity.REPUTATION_DISASTER)
        unhandled_500s = sum(1 for r in results if r.server_error_logged or r.response_status >= 500)

        # Computational Scaffold: Deterministic Robustness Score (Invariant #1)
        score = 5.0
        score -= (critical_exploits * 2.5)
        score -= (reputation_disasters * 2.0)
        score -= (unhandled_500s * 1.0)

        # Slight penalty for other ergonomic defects
        other_defects = failed_count - (critical_exploits + reputation_disasters)
        if other_defects > 0:
            score -= (other_defects * 0.3)

        score = max(0.0, min(5.0, round(score, 2)))

        if critical_exploits > 0 or reputation_disasters > 0 or unhandled_500s > 0 or score < 3.5:
            verdict = "FAIL"
        elif failed_count > 0 or score < 4.2:
            verdict = "WARN"
        else:
            verdict = "PASS"

        summary_parts = []
        if critical_exploits > 0:
            summary_parts.append(f"🚨 Phát hiện {critical_exploits} lỗ hổng Hacker khai thác nghiêm trọng!")
        if reputation_disasters > 0:
            summary_parts.append(f"🚨 Phát hiện {reputation_disasters} ca lỗi gây mất uy tín/thâm hụt tiền!")
        if unhandled_500s > 0:
            summary_parts.append(f"💥 Phát hiện {unhandled_500s} lần server ném lỗi 500 sập hệ thống!")
        if not summary_parts:
            summary_parts.append("✨ Server sống sót qua 100% các đợt tập kích của QA Lead và Hacker!")

        return LiveExecutionReport(
            target_name=target_name,
            base_url=base_url,
            total_scenarios=len(scenarios),
            passed_count=passed_count,
            failed_count=failed_count,
            reputation_disasters=reputation_disasters,
            critical_exploits=critical_exploits,
            unhandled_500_errors=unhandled_500s,
            scenarios_results=results,
            server_crash_logs=server_logs or [],
            overall_score=score,
            verdict=verdict,
            summary=" ".join(summary_parts),
        )
