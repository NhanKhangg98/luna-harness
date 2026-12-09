"""Adversarial Breaker Agent (Independent QA Lead).

Addresses:
- Q-05: Sycophancy / Confirmation Bias (Dual-Agent Isolation: Breaker vs Builder)
- Q-07: Test Tampering Detection (Cryptographic Read-Only Test Suite Guard)
- Q-01, Q-02: Boundary & Ergonomic input attacks
- S-01: SAST Security Gate
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

from luna.core.events import EventBus, GateEvaluatedEvent
from luna.core.ports.llm import BaseLLMProvider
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
        # The breaker pipeline (integrity, SAST, fuzzing, scoring) is deterministic and never
        # calls a model, so no provider is required (D24 removes the tier-registry default).
        super().__init__(
            name="BreakerAgent",
            role="Lead Adversarial QA Breaker & Security Auditor",
            llm=llm,
            event_bus=event_bus,
            watchdog=watchdog,
            require_llm=False,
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

        # 3. STEP 3: Ergonomic & Boundary Fuzzing (Q-01, Q-02, Q-06, H9 Watchdog)
        fuzz_results: list[FuzzExecutionResult] = []
        if target_callable:
            fuzz_cases = custom_fuzz_cases or ErgonomicFuzzer.generate_string_cases("input_val")
            fuzz_results = ErgonomicFuzzer.execute_fuzz_on_callable(
                target_callable,
                fuzz_cases,
                response_validator=payload.get("response_validator"),
                per_case_timeout_seconds=payload.get("per_case_timeout_seconds"),
            )

        total_fuzz = len(fuzz_results)
        passed_fuzz = sum(1 for r in fuzz_results if r.passed)
        failed_fuzz = total_fuzz - passed_fuzz

        # 4. STEP 4: Single Source of Truth Deterministic Robustness Score (M-03 / Invariant #1)
        score, verdict, critical_count, high_count, _ = SASTScanner.calculate_robustness_score(
            sast_findings,
            threshold=self.pass_threshold,
            total_fuzz=total_fuzz,
            failed_fuzz=failed_fuzz,
            test_integrity_valid=test_integrity_valid,
        )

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
        """Runs the adversarial audit pipeline off the event loop (non-blocking H9)."""
        return await asyncio.to_thread(self.execute_sync, payload, session_id)
