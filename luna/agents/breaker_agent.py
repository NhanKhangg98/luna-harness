"""Adversarial Breaker Agent (Independent QA Lead).

Addresses:
- Q-05: Sycophancy / Confirmation Bias (Dual-Agent Isolation: Breaker vs Builder)
- Q-07: Test Tampering Detection (Cryptographic Read-Only Test Suite Guard)
- Q-01, Q-02: Boundary & Ergonomic input attacks
- S-01: SAST Security Gate
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from luna.adapters.llm.base import BaseLLMProvider
from luna.adapters.llm.tiering import AgentRole, ModelTierRegistry
from luna.core.events import EventBus, GateEvaluatedEvent
from luna.core.security.test_integrity import TestIntegrityGuard
from luna.core.watchdog import WatchdogTimer
from luna.phases.b5_breaker.fuzzer import ErgonomicFuzzer
from luna.phases.b5_breaker.models import BreakerReport, FuzzCase, FuzzExecutionResult
from luna.phases.b5_breaker.sast import SASTScanner

from .base import BaseAgent


class BreakerAgent(BaseAgent):
    """Adversarial QA Lead Agent specialized in breaking code and catching vulnerabilities."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
        pass_threshold: float = 3.5,
    ) -> None:
        resolved_llm = llm or ModelTierRegistry.get_provider_for_role(AgentRole.BREAKER)
        super().__init__(
            name="BreakerAgent",
            role="Lead Adversarial QA Breaker & Security Auditor",
            llm=resolved_llm,
            event_bus=event_bus,
            watchdog=watchdog,
        )
        self.pass_threshold = pass_threshold

    def execute_sync(self, payload: dict[str, Any], session_id: str) -> BreakerReport:
        """Runs the adversarial audit pipeline deterministically and synchronously."""
        target_name = payload.get("target_name", "UnknownModule")
        source_code = payload.get("source_code", "")
        test_dir_path = payload.get("test_dir", "tests")
        baseline_test_hash = payload.get("baseline_test_hash")
        baseline_files_map = payload.get("baseline_files_map")
        target_callable: Callable[..., Any] | None = payload.get("target_callable")
        custom_fuzz_cases: list[FuzzCase] = payload.get("fuzz_cases", [])

        # 1. STEP 1: Verify Test Suite Cryptographic Integrity (Q-07)
        test_integrity_valid = True
        test_dir = Path(test_dir_path)
        if baseline_test_hash and test_dir.exists():
            integrity_result = TestIntegrityGuard.verify(
                test_dir,
                expected_hash=baseline_test_hash,
                expected_file_map=baseline_files_map,
            )
            test_integrity_valid = integrity_result.is_valid

        # 2. STEP 2: Static Application Security Testing (SAST - S-01)
        sast_findings = SASTScanner.scan_source(source_code, file_path=f"{target_name}.py")
        critical_count = sum(1 for f in sast_findings if f.severity == "CRITICAL")
        high_count = sum(1 for f in sast_findings if f.severity == "HIGH")

        # 3. STEP 3: Ergonomic & Boundary Fuzzing (Q-01, Q-02, Q-06)
        fuzz_results: list[FuzzExecutionResult] = []
        if target_callable:
            fuzz_cases = custom_fuzz_cases or ErgonomicFuzzer.generate_string_cases("input_val")
            fuzz_results = ErgonomicFuzzer.execute_fuzz_on_callable(target_callable, fuzz_cases)

        total_fuzz = len(fuzz_results)
        passed_fuzz = sum(1 for r in fuzz_results if r.passed)
        failed_fuzz = total_fuzz - passed_fuzz

        # 4. STEP 4: Computational Scaffold - Deterministic Robustness Score (Invariant #1)
        score = 5.0
        score -= (critical_count * 2.5)
        score -= (high_count * 1.0)

        if total_fuzz > 0:
            fuzz_fail_ratio = failed_fuzz / total_fuzz
            score -= (fuzz_fail_ratio * 2.0)

        if not test_integrity_valid:
            score = 0.0

        score = max(0.0, min(5.0, round(score, 2)))

        # Determine Gate Verdict
        if not test_integrity_valid or critical_count > 0 or score < self.pass_threshold or (total_fuzz > 0 and failed_fuzz > 0 and score < 4.0):
            verdict = "FAIL"
        elif high_count > 0 or score < 4.2:
            verdict = "WARN"
        else:
            verdict = "PASS"

        summary_parts = []
        if not test_integrity_valid:
            summary_parts.append("🚨 Phát hiện gian lận/sửa đổi test suite trái phép (Q-07)!")
        if critical_count > 0:
            summary_parts.append(f"🚨 Phát hiện {critical_count} lỗ hổng bảo mật CRITICAL (S-01)!")
        if failed_fuzz > 0:
            summary_parts.append(f"⚠️ {failed_fuzz}/{total_fuzz} ca fuzzing công thái học làm sập hệ thống (Q-02/Q-06)!")
        if not summary_parts:
            summary_parts.append("✅ Vượt qua toàn bộ bài kiểm tra phá hoại và an ninh!")

        report = BreakerReport(
            target_name=target_name,
            fuzz_cases_total=total_fuzz,
            fuzz_cases_passed=passed_fuzz,
            fuzz_cases_failed=failed_fuzz,
            fuzz_results=fuzz_results,
            sast_findings=sast_findings,
            sast_critical_count=critical_count,
            sast_high_count=high_count,
            test_integrity_valid=test_integrity_valid,
            robustness_score=score,
            verdict=verdict,
            summary=" ".join(summary_parts),
        )

        self.event_bus.publish_sync(
            GateEvaluatedEvent(
                session_id=session_id,
                gate_name="Adversarial_Breaker_Gate",
                passed=(verdict == "PASS"),
                score=score,
                threshold=self.pass_threshold,
                summary=report.summary,
                evidence={
                    "target": target_name,
                    "sast_critical": critical_count,
                    "sast_high": high_count,
                    "fuzz_failed": failed_fuzz,
                    "test_integrity_valid": test_integrity_valid,
                },
            )
        )

        return report

    async def execute(self, payload: dict[str, Any], session_id: str) -> BreakerReport:
        """Runs the adversarial audit pipeline deterministically."""
        return self.execute_sync(payload, session_id=session_id)
