"""Fakes for running CLI commands without real servers (Wave A tests)."""
from __future__ import annotations

from typing import Any

from luna.execution import APIEndpointSpec, LiveExecutionReport, ServiceInstance


class FakeServiceRunner:
    """Stands in for ServiceRunner in `luna test-live`: no process is started."""

    last: FakeServiceRunner | None = None

    def __init__(self, config: Any, sandbox_mode: str = "local") -> None:
        self.config = config
        self.sandbox_mode = sandbox_mode
        self.server_logs: list[str] = []
        self.stopped = False
        FakeServiceRunner.last = self

    def start(self) -> ServiceInstance:
        return ServiceInstance(pid=4242, host="127.0.0.1", port=65000, base_url="http://127.0.0.1:65000")

    def stop(self) -> None:
        self.stopped = True


def fake_report(*, body_snippet: str = "", failure_reason: str = "", verdict: str = "PASS") -> LiveExecutionReport:
    from luna.execution.models import AdversarialPersona, HTTPTestResult

    results = []
    if body_snippet or failure_reason:
        results.append(
            HTTPTestResult(
                scenario_id="S-1",
                persona=next(iter(AdversarialPersona)),
                method="GET",
                path="/",
                response_status=200,
                response_body_snippet=body_snippet,
                passed=True,
                failure_reason=failure_reason,
            )
        )
    return LiveExecutionReport(
        target_name="fake",
        base_url="http://127.0.0.1:65000",
        total_scenarios=1,
        passed_count=1,
        failed_count=0,
        scenarios_results=results,
        overall_score=5.0,
        verdict=verdict,
        summary="fake live run",
    )


def patch_test_live(monkeypatch, report: LiveExecutionReport | None = None) -> None:
    from luna import cli

    monkeypatch.setattr(cli, "ServiceRunner", FakeServiceRunner)
    monkeypatch.setattr(
        cli.OpenAPIScanner, "fetch_live_openapi", staticmethod(lambda url: [APIEndpointSpec(method="GET", path="/")])
    )
    chosen = report or fake_report()
    monkeypatch.setattr(cli.LiveHTTPDispatcher, "dispatch_suite", lambda self, **kwargs: chosen)


def patch_verify_tests_signer(monkeypatch, tmp) -> object:
    """Registers a throw-away signing key and makes the CLI use it (for `verify-tests snapshot`)."""
    from luna.adapters.approval import wiring
    from luna.adapters.approval.signing_key import SigningKeyApprover
    from tests.approval_fakes import ConstantSecretReader
    from tests.conftest import TEST_PASSPHRASE, TEST_SCRYPT_N

    approver = SigningKeyApprover(
        secret_reader=ConstantSecretReader(TEST_PASSPHRASE),
        key_file=tmp / "keys" / "approver.key.json",
        approvers_file=tmp / "luna-approvers.json",
        passphrase_env_present=lambda: False,
        scrypt_n=TEST_SCRYPT_N,
    )
    if not approver.key_file.exists():
        approver.generate_key("lukas")
        approver.register()
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: approver)
    return approver


def seed_signed_baseline(storage, session_id: str, test_dir, workspace, approver) -> str:
    """Stores a Baseline signed by `approver` in a session, as `luna verify-tests snapshot` would."""
    from luna.core.security.test_integrity import (
        TestIntegrityGuard,
        baseline_object_id,
        sign_baseline,
    )

    session = storage.get(session_id)
    test_dir_id = baseline_object_id(test_dir, workspace)
    suite_hash = TestIntegrityGuard.compute_suite_hash(test_dir)
    files_map = TestIntegrityGuard.get_test_files_map(test_dir)
    signature = sign_baseline(approver, test_dir_id, suite_hash, files_map)
    session.artifacts["baseline_test_dir"] = test_dir_id
    session.artifacts["baseline_test_suite_hash"] = suite_hash
    session.artifacts["baseline_test_files_map"] = files_map
    session.artifacts["baseline_test_signature"] = signature.model_dump(mode="json")
    storage.save(session)
    return suite_hash
