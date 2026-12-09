"""VerificationService: SAST scan, signed test-baseline integrity, and live-test report attachment.

Requirement 20.1. `luna break` / MCP `luna_sast_scan` and `luna verify-tests verify` / MCP
`luna_verify_tests` used to compute and store their results twice; both now call this service. What
is written to the session is the same in both channels; only the actor label differs (Owner decision
2A, 2026-12-05). Stored text is Vietnamese (1A). For the baseline check both channels now record the
richer CLI variant (decision 5: a rejected baseline is logged; the verified entry carries every key).

`luna test-live` is offered by the CLI only, so its orchestration (start the server, discover, attack)
stays in the CLI; the service owns how its report is stored (`attach_live_report`).

Addresses Pain Points: S-01 (SAST gate), Q-07 (test tampering), Q-06 (green-bar illusion).
"""

from __future__ import annotations

import functools
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from luna.application.sessions import require_session
from luna.core.gates import record_gate_result
from luna.core.persistence import SessionStorage, atomic_write_text
from luna.core.ports.approver import ApprovalRequest, Approver
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.dlp import ZeroTrustDLP, sanitize_data
from luna.core.security.test_integrity import (
    BASELINE_OK,
    BaselineSignatureCheck,
    IntegrityCheckResult,
    TestIntegrityGuard,
    baseline_request,
    check_baseline_signature,
    sign_baseline,
)
from luna.core.session_models import GateResult
from luna.core.state import SessionState
from luna.phases.b5_breaker import BreakerReport, SASTScanner
from luna.phases.b5_breaker.models import SASTFinding

MISSING_BASELINE = "MISSING_BASELINE"


@dataclass(frozen=True)
class SastOutcome:
    report: BreakerReport
    findings: list[SASTFinding]
    session: SessionState | None

    @property
    def verdict(self) -> str:
        return self.report.verdict


@dataclass(frozen=True)
class IntegrityOutcome:
    """`status` is SIGNATURE_OK, MISSING_BASELINE, TAMPERED_BASELINE or APPROVER_KEY_NOT_REGISTERED."""

    status: str
    signature: BaselineSignatureCheck | None
    result: IntegrityCheckResult | None
    session: SessionState | None
    detail: str = ""

    @property
    def passed(self) -> bool:
        return self.status == BASELINE_OK and self.result is not None and self.result.is_valid


@dataclass(frozen=True)
class SignedBaseline:
    suite_hash: str
    files_map: dict[str, str]
    key_fingerprint: str
    session: SessionState | None
    saved_to: Path


def breaker_summary(findings: int, critical: int, high: int) -> str:
    return f"SAST phát hiện {findings} lỗ hổng ({critical} Critical, {high} High)."


class VerificationService:
    def __init__(self, *, session_storage: SessionStorage, dlp: ZeroTrustDLP | None = None, actor: str) -> None:
        self.session_storage = session_storage
        self.dlp = dlp or ZeroTrustDLP()
        self.actor = actor

    def _target_session(self, session_id: str | None) -> SessionState | None:
        return require_session(self.session_storage, session_id) if session_id else None

    def _sink(self, session: SessionState) -> Any:
        return functools.partial(self.session_storage.append_event, session.session_id)

    # ------------------------------------------------------------------ SAST
    def sast_scan(self, file_path: Path, *, threshold: float = 3.5, session_id: str | None = None) -> SastOutcome:
        """Scans one Python file; with `session_id` (which must exist) the report is stored in the session."""
        session = self._target_session(session_id)
        findings = SASTScanner.scan_file(file_path)
        score, verdict, critical, high, _ = SASTScanner.calculate_robustness_score(findings, threshold=threshold)
        report = BreakerReport(
            target_name=file_path.stem,
            fuzz_cases_total=0,
            fuzz_cases_passed=0,
            fuzz_cases_failed=0,
            sast_findings=findings,
            sast_critical_count=critical,
            sast_high_count=high,
            robustness_score=score,
            verdict=verdict,
            summary=breaker_summary(len(findings), critical, high),
        )
        if session is not None:
            session.artifacts.breaker_report = sanitize_data(report.model_dump(mode="json"), self.dlp)
            record_gate_result(
                session,
                "Adversarial_Breaker_Gate",
                GateResult(score=report.robustness_score, threshold=threshold, target=file_path.name),
                verdict=report.verdict,
                score=report.robustness_score,
                threshold=threshold,
                sink=self._sink(session),
            )
            session.log_action(
                self.actor,
                "BREAKER_REPORT_ATTACHED",
                {"target": file_path.name, "score": report.robustness_score, "verdict": report.verdict},
            )
            self.session_storage.save(session)
        return SastOutcome(report=report, findings=findings, session=session)

    # ------------------------------------------------------------------ signed test baseline
    def snapshot_baseline(
        self,
        test_dir: Path,
        test_dir_id: str,
        approver: Approver,
        *,
        session_id: str | None = None,
        baseline_file: Path,
        announce: Callable[[ApprovalRequest], object] | None = None,
    ) -> SignedBaseline:
        """Hashes the suite and has the approver sign it (Requirement 7). Signing errors propagate unchanged
        and nothing is written. `announce` shows the approver what is being signed before the prompt."""
        session = self._target_session(session_id)
        suite_hash = TestIntegrityGuard.compute_suite_hash(test_dir)
        file_map = TestIntegrityGuard.get_test_files_map(test_dir)
        if announce is not None:
            announce(baseline_request(test_dir_id, suite_hash, file_map))
        signature = sign_baseline(approver, test_dir_id, suite_hash, file_map)
        fingerprint = signature.payload.key_fingerprint
        signature_data = signature.model_dump(mode="json")
        if session is not None:
            session.artifacts.baseline_test_dir = test_dir_id
            session.artifacts.baseline_test_suite_hash = suite_hash
            session.artifacts.baseline_test_files_map = file_map
            session.artifacts.baseline_test_signature = signature_data
            session.log_action(
                self.actor,
                "TEST_INTEGRITY_SNAPSHOT_SIGNED",
                {"test_dir": test_dir_id, "suite_hash": suite_hash, "file_count": len(file_map), "key_fingerprint": fingerprint},
            )
            saved_to = self.session_storage.save(session)
        else:
            payload = {
                "test_dir": test_dir_id,
                "suite_hash": suite_hash,
                "files_map": file_map,
                "signature": signature_data,
                "audit": {"key_fingerprint": fingerprint, "signed_at": signature.payload.issued_at},
            }
            atomic_write_text(baseline_file, json.dumps(payload, indent=2, ensure_ascii=False))
            saved_to = baseline_file
        return SignedBaseline(suite_hash, file_map, fingerprint, session, saved_to)

    def verify_baseline(
        self,
        test_dir: Path,
        test_dir_id: str,
        guard: ApprovalGuard,
        *,
        session_id: str | None = None,
        baseline_file: Path,
        entry_point: str = "cli",
    ) -> IntegrityOutcome:
        """Only a baseline signed by a registered key counts (D10); the gate result is stored in the session."""
        session = self._target_session(session_id)
        stored, detail = _load_stored_baseline(session, baseline_file, test_dir_id)
        if not stored or not stored.get("suite_hash"):
            return IntegrityOutcome(MISSING_BASELINE, None, None, session, detail)

        raw_files_map = stored.get("files_map")
        stored_map: dict[str, str] = raw_files_map if isinstance(raw_files_map, dict) else {}
        suite_hash = str(stored.get("suite_hash"))
        check = check_baseline_signature(
            guard, test_dir_id, suite_hash, stored_map, stored.get("signature"), entry_point=entry_point
        )
        if check.status != BASELINE_OK:
            if session is not None:
                self._record_rejected(session, check)
            return IntegrityOutcome(check.status, check, None, session)

        result = TestIntegrityGuard.verify(test_dir=test_dir, expected_hash=suite_hash, expected_file_map=stored_map)
        if session is not None:
            self._record_verified(session, result, check)
        return IntegrityOutcome(BASELINE_OK, check, result, session)

    def _record_rejected(self, session: SessionState, check: BaselineSignatureCheck) -> None:
        record_gate_result(
            session,
            "Test_Integrity_Gate",
            GateResult(passed=False, baseline_status=check.status, denial_reason=check.denial_reason),
            verdict="FAIL",
            sink=self._sink(session),
        )
        session.log_action(
            self.actor, "TEST_INTEGRITY_BASELINE_REJECTED", {"status": check.status, "reason": check.denial_reason}
        )
        self.session_storage.save(session)

    def _record_verified(self, session: SessionState, result: IntegrityCheckResult, check: BaselineSignatureCheck) -> None:
        record_gate_result(
            session,
            "Test_Integrity_Gate",
            GateResult(
                passed=result.is_valid,
                expected_hash=result.expected_hash,
                actual_hash=result.actual_hash,
                tampered_files=list(result.tampered_files),
                key_fingerprint=check.key_fingerprint,
            ),
            verdict="PASS" if result.is_valid else "FAIL",
            sink=self._sink(session),
        )
        session.log_action(
            self.actor,
            "TEST_INTEGRITY_VERIFIED",
            {
                "passed": result.is_valid,
                "is_valid": result.is_valid,
                "actual_hash": result.actual_hash,
                "tampered_count": len(result.tampered_files),
                "key_fingerprint": check.key_fingerprint,
            },
        )
        self.session_storage.save(session)

    # ------------------------------------------------------------------ live test report
    def attach_live_report(self, session: SessionState, report: Any, *, target: str, threshold: float) -> Path:
        """Stores a `LiveExecutionReport` in the session with its gate result (`luna test-live --session-id`)."""
        session.artifacts.live_execution_report = sanitize_data(report.model_dump(mode="json"), self.dlp)
        record_gate_result(
            session,
            "Live_Execution_Gate",
            GateResult(
                score=report.overall_score,
                threshold=threshold,
                target=target,
                unhandled_500_errors=report.unhandled_500_errors,
                network_errors=report.network_errors,
            ),
            verdict=report.verdict,
            score=report.overall_score,
            threshold=threshold,
            sink=self._sink(session),
        )
        session.log_action(
            self.actor,
            "LIVE_EXECUTION_REPORT_ATTACHED",
            {"target": target, "score": report.overall_score, "verdict": report.verdict},
        )
        return self.session_storage.save(session)

    def require_session(self, session_id: str) -> SessionState:
        return require_session(self.session_storage, session_id)


def _load_stored_baseline(
    session: SessionState | None, baseline_file: Path, test_dir_id: str
) -> tuple[dict[str, Any] | None, str]:
    """The signed baseline from the session artifacts, or from `baseline_file` without a session.

    An unreadable file counts as "no signed baseline" in both channels; the reason is returned.
    """
    if session is not None:
        artifacts = session.artifacts
        if not artifacts.baseline_test_suite_hash:
            return None, ""
        return {
            "test_dir": artifacts.baseline_test_dir if artifacts.baseline_test_dir is not None else test_dir_id,
            "suite_hash": artifacts.baseline_test_suite_hash,
            "files_map": artifacts.baseline_test_files_map or {},
            "signature": artifacts.baseline_test_signature,
        }, ""
    if not baseline_file.is_file():
        return None, ""
    try:
        return json.loads(baseline_file.read_text(encoding="utf-8")), ""
    except (json.JSONDecodeError, OSError) as err:
        return None, f"Không đọc được file baseline {baseline_file}: {err}"


__all__ = ["MISSING_BASELINE", "IntegrityOutcome", "SastOutcome", "SignedBaseline", "VerificationService"]
