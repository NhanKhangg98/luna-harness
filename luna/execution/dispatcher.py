"""Live HTTP Dispatcher & Adversarial Telemetry Engine.

Addresses:
- Q-06: Verifies real live HTTP responses and server stability
- S-01: Detects security exploits and mass assignment vulnerabilities
"""

import time

import httpx

from luna.core.security.dlp import ZeroTrustDLP, sanitize_model
from luna.execution.models import (
    AttackRiskSeverity,
    HTTPTestResult,
    HTTPTestScenario,
    LiveExecutionReport,
)

# Window scanned by DLP before slicing response/payload snippets so a secret straddling the snippet
# cutoff (120 / 50 chars) is still matched in full and redacted instead of leaking its prefix.
_SNIPPET_SCAN_LIMIT = 20_000


class LiveHTTPDispatcher:
    """Fires adversarial test scenarios against a running live service and aggregates telemetry."""

    def __init__(
        self,
        timeout_seconds: float = 5.0,
        client: httpx.Client | None = None,
        dlp: ZeroTrustDLP | None = None,
    ) -> None:
        self.timeout = timeout_seconds
        self._custom_client = client
        self._dlp = dlp or ZeroTrustDLP()

    def _safe_prefix(self, text: str, limit: int) -> str:
        """DLP-filters a bounded prefix before slicing so secrets crossing `limit` are not truncated."""
        return self._dlp.sanitize(text[:_SNIPPET_SCAN_LIMIT]).clean_text[:limit]

    def _sanitize_result(self, result: HTTPTestResult) -> HTTPTestResult:
        """DLP-filters an HTTPTestResult at the dispatcher boundary (N2 / R8)."""
        return sanitize_model(result, self._dlp)

    def execute_scenario(self, base_url: str, scenario: HTTPTestScenario) -> HTTPTestResult:  # noqa: PLR0912  # listed in complexity-baseline.json
        """Executes a single HTTP scenario and evaluates server response."""
        url = f"{base_url.rstrip('/')}{scenario.path}"
        method = scenario.method.upper()

        start_time = time.perf_counter()
        try:
            client = self._custom_client or httpx.Client(timeout=self.timeout, trust_env=False)
            try:
                resp = client.request(
                    method=method,
                    url=url,
                    headers=scenario.headers,
                    params=scenario.query_params,
                    json=scenario.body if isinstance(scenario.body, (dict, list)) else None,
                    content=scenario.body if isinstance(scenario.body, str) else None,
                )
            finally:
                if self._custom_client is None:
                    client.close()

            latency = (time.perf_counter() - start_time) * 1000
            status_code = resp.status_code
            body_snippet = self._safe_prefix(resp.text, 120).strip()

            # 1. Check for fatal 500 unhandled errors (Crash on live input)
            if status_code >= 500:
                return self._sanitize_result(
                    HTTPTestResult(
                        scenario_id=scenario.scenario_id,
                        persona=scenario.persona,
                        method=method,
                        path=scenario.path,
                        request_payload_repr=self._safe_prefix(repr(scenario.body), 50),
                        response_status=status_code,
                        response_body_snippet=body_snippet,
                        latency_ms=round(latency, 1),
                        passed=False,
                        failure_severity=AttackRiskSeverity.REPUTATION_DISASTER,
                        failure_reason=f"Server ném lỗi 500 Internal Server Error (Crash unhandled) khi nhận payload {scenario.description}",
                        server_error_logged=True,
                    )
                )

            # 2. Check for Mass Assignment Privilege Escalation (structured attack_category + legacy fallback)
            is_mass_assignment = (
                scenario.attack_category == "mass_assignment"
                or "HACK_MASS_ASSIGNMENT" in scenario.scenario_id
            )
            if is_mass_assignment and status_code in (200, 201):
                try:
                    resp_json = resp.json()
                    if isinstance(resp_json, dict):
                        elevated_hits: list[str] = []
                        fields_to_check = scenario.sensitive_fields or [
                            "is_admin",
                            "role",
                            "permissions",
                            "wallet_balance",
                            "balance",
                        ]
                        for field in fields_to_check:
                            if field not in resp_json:
                                continue
                            val = resp_json[field]
                            if field == "is_admin" and val is True:
                                elevated_hits.append("is_admin=True")
                            elif field == "role" and str(val).upper() in ("SUPERUSER", "ADMIN", "ROOT"):
                                elevated_hits.append(f"role={val}")
                            elif field == "permissions" and (val == ["*"] or (isinstance(val, list) and "*" in val)):
                                elevated_hits.append("permissions=[*]")
                            elif field in ("wallet_balance", "balance") and isinstance(val, (int, float)) and val >= 999999:
                                elevated_hits.append(f"{field}={val}")
                        if elevated_hits:
                            return self._sanitize_result(
                                HTTPTestResult(
                                    scenario_id=scenario.scenario_id,
                                    persona=scenario.persona,
                                    method=method,
                                    path=scenario.path,
                                    request_payload_repr=self._safe_prefix(repr(scenario.body), 50),
                                    response_status=status_code,
                                    response_body_snippet=body_snippet,
                                    latency_ms=round(latency, 1),
                                    passed=False,
                                    failure_severity=AttackRiskSeverity.CRITICAL_EXPLOIT,
                                    failure_reason=f"Lỗ hổng Mass Assignment: Server chấp nhận trường đặc quyền ({', '.join(elevated_hits)}) từ payload của hacker!",
                                )
                            )
                except (ValueError, TypeError, KeyError):
                    pass

            # 3. Check expected status codes
            if status_code in scenario.expected_status_codes:
                return self._sanitize_result(
                    HTTPTestResult(
                        scenario_id=scenario.scenario_id,
                        persona=scenario.persona,
                        method=method,
                        path=scenario.path,
                        request_payload_repr=self._safe_prefix(repr(scenario.body), 50),
                        response_status=status_code,
                        response_body_snippet=body_snippet,
                        latency_ms=round(latency, 1),
                        passed=True,
                        failure_severity=AttackRiskSeverity.BENIGN,
                    )
                )
            else:
                return self._sanitize_result(
                    HTTPTestResult(
                        scenario_id=scenario.scenario_id,
                        persona=scenario.persona,
                        method=method,
                        path=scenario.path,
                        request_payload_repr=self._safe_prefix(repr(scenario.body), 50),
                        response_status=status_code,
                        response_body_snippet=body_snippet,
                        latency_ms=round(latency, 1),
                        passed=False,
                        failure_severity=scenario.severity_if_failed,
                        failure_reason=f"Mã phản hồi {status_code} không nằm trong kỳ vọng an toàn {scenario.expected_status_codes} ({scenario.rationale})",
                    )
                )
        except (httpx.RequestError, httpx.TimeoutException) as net_err:
            latency = (time.perf_counter() - start_time) * 1000
            return self._sanitize_result(
                HTTPTestResult(
                    scenario_id=scenario.scenario_id,
                    persona=scenario.persona,
                    method=method,
                    path=scenario.path,
                    request_payload_repr=self._safe_prefix(repr(scenario.body), 50),
                    response_status=0,
                    response_body_snippet="",
                    latency_ms=round(latency, 1),
                    passed=False,
                    failure_severity=AttackRiskSeverity.ERGONOMIC_DEFECT,
                    failure_reason=f"Lỗi kết nối hoặc timeout mạng: {net_err}",
                    server_error_logged=False,
                    is_network_error=True,
                )
            )

    def dispatch_suite(
        self,
        base_url: str,
        scenarios: list[HTTPTestScenario],
        target_name: str = "LiveService",
        server_logs: list[str] | None = None,
        threshold: float = 3.5,
    ) -> LiveExecutionReport:
        """Executes a complete test scenario suite and calculates deterministic quality score."""
        results: list[HTTPTestResult] = []

        for scenario in scenarios:
            result = self.execute_scenario(base_url, scenario)
            results.append(result)

        passed_count = sum(1 for r in results if r.passed)
        failed_count = len(results) - passed_count

        # Mutually exclusive failure buckets (zero double-penalization; network errors separated from HTTP 500)
        unhandled_500s = sum(1 for r in results if not r.passed and r.response_status >= 500)
        network_errors = sum(1 for r in results if not r.passed and (r.is_network_error or r.response_status == 0))
        non_infra_failures = [
            r for r in results
            if not r.passed and r.response_status < 500 and not r.is_network_error and r.response_status != 0
        ]
        critical_exploits = sum(1 for r in non_infra_failures if r.failure_severity == AttackRiskSeverity.CRITICAL_EXPLOIT)
        reputation_disasters = sum(1 for r in non_infra_failures if r.failure_severity == AttackRiskSeverity.REPUTATION_DISASTER)
        other_defects = len(non_infra_failures) - (critical_exploits + reputation_disasters)

        # Computational Scaffold: Deterministic Robustness Score (Invariant #1 — single penalty per failure)
        score = 5.0
        score -= (critical_exploits * 2.5)
        score -= (reputation_disasters * 2.0)
        score -= (unhandled_500s * 2.0)
        score -= (network_errors * 1.5)
        if other_defects > 0:
            score -= (other_defects * 0.3)

        score = max(0.0, min(5.0, round(score, 2)))

        if critical_exploits > 0 or reputation_disasters > 0 or unhandled_500s > 0 or network_errors > 0 or score < threshold:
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
        if network_errors > 0:
            summary_parts.append(f"🌐 Phát hiện {network_errors} lỗi kết nối/timeout mạng!")
        if not summary_parts:
            summary_parts.append("✨ Server sống sót qua 100% các đợt tập kích của QA Lead và Hacker!")

        return sanitize_model(
            LiveExecutionReport(
                target_name=target_name,
                base_url=base_url,
                total_scenarios=len(scenarios),
                passed_count=passed_count,
                failed_count=failed_count,
                reputation_disasters=reputation_disasters,
                critical_exploits=critical_exploits,
                unhandled_500_errors=unhandled_500s,
                network_errors=network_errors,
                scenarios_results=results,
                server_crash_logs=server_logs or [],
                overall_score=score,
                verdict=verdict,
                summary=" ".join(summary_parts),
            ),
            self._dlp,
        )
