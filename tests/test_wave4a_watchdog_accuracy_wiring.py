"""Wave 4A Negative & Adversarial Verification Suite (H9 Watchdog + M-01..M-03).

Verifies:
- H9: WatchdogTimer fail-closed on timeout <= 0; hard OS process.kill() on blocking sync infinite loop
- M-01: ErgonomicFuzzer behavioral validator; LiveHTTPDispatcher single-penalty 500, network_errors separation,
        structured mass_assignment detection; BusinessQA & RedTeam zero unused LLM init
- M-02: DeliveryManager drops dead breaker_agent and implicit cwd tests/ hashing
- M-03: Unified SAST scoring (SASTScanner SSoT), fail-closed --session-id on `luna break` / `luna test-live`,
        and standalone `luna verify-tests snapshot/verify` tamper detection
"""

from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from luna.adapters.llm.antigravity import AntigravityNativeProvider
from luna.agents.business_qa_agent import BusinessQAAgent
from luna.agents.delivery_manager import DeliveryManager
from luna.agents.red_team_hacker_agent import RedTeamHackerAgent
from luna.capability.audit.security_scanner import SecurityScanner
from luna.cli import app
from luna.core.persistence import SessionStorage
from luna.core.state import SessionState
from luna.core.watchdog import WatchdogTimeoutError, WatchdogTimer
from luna.execution.dispatcher import LiveHTTPDispatcher
from luna.execution.models import AdversarialPersona, AttackRiskSeverity, HTTPTestScenario
from luna.phases.b5_breaker.fuzzer import ErgonomicFuzzer
from luna.phases.b5_breaker.models import FuzzCase, FuzzType
from luna.phases.b5_breaker.sast import SASTScanner


def _top_level_infinite_loop(val: str) -> str:
    """Top-level pickleable blocking function used to test hard OS process.kill() on Windows."""
    while True:
        pass


def test_h9_watchdog_rejects_non_positive_timeout_by_default():
    """H9: WatchdogTimer must fail closed when timeout <= 0 unless allow_disable=True is explicit."""
    with pytest.raises(ValueError, match="fail-closed"):
        WatchdogTimer(0)

    with pytest.raises(ValueError, match="fail-closed"):
        WatchdogTimer(-10.0)

    wd_ok = WatchdogTimer(5.0)
    with pytest.raises(ValueError, match="fail-closed"):
        wd_ok._resolve_timeout(0)

    wd_test_disabled = WatchdogTimer(0, allow_disable=True)
    assert wd_test_disabled.allow_disable is True


def test_h9_watchdog_kills_blocking_infinite_loop_in_subprocess():
    """H9: WatchdogTimer.run_sync_in_subprocess must forcibly kill a hanging sync function."""
    wd = WatchdogTimer(default_timeout_seconds=0.5)
    with pytest.raises(WatchdogTimeoutError, match="killed by Watchdog"):
        wd.run_sync_in_subprocess(
            _top_level_infinite_loop,
            "hang",
            task_name="InfiniteLoopProbe",
            timeout_seconds=0.5,
        )

    # Also verified via ErgonomicFuzzer per_case_timeout_seconds
    single_case = [
        FuzzCase(
            case_id="hang_case_1",
            target_field="val",
            fuzz_type=FuzzType.BOUNDARY_STRING,
            payload="hang",
            description="Infinite loop probe",
        )
    ]
    results = ErgonomicFuzzer.execute_fuzz_on_callable(
        _top_level_infinite_loop,
        single_case,
        per_case_timeout_seconds=0.5,
    )
    assert len(results) == 1
    assert results[0].passed is False
    assert results[0].status == "WATCHDOG_TIMEOUT"


def test_m01_fuzzer_behavioral_response_validator_catches_silent_sqli():
    """M-01: Fuzzer with response_validator detects unsafe return values even without crashes."""
    def silent_sqli_handler(val: str) -> str:
        return f"SELECT * FROM users WHERE name = '{val}'"

    cases = [
        FuzzCase(
            case_id="sqli_probe",
            target_field="val",
            fuzz_type=FuzzType.MALICIOUS_INJECTION,
            payload="' OR '1'='1",
            description="SQLi",
        )
    ]
    results = ErgonomicFuzzer.execute_fuzz_on_callable(
        silent_sqli_handler,
        cases,
        response_validator=lambda c, out: "' OR '1'='1" not in str(out),
    )
    assert len(results) == 1
    assert results[0].passed is False
    assert results[0].status == "BEHAVIORAL_ASSERTION_FAILED"


def test_m01_dispatcher_single_500_penalty_network_separation_and_structured_mass_assignment():
    """M-01: Single penalty per HTTP 500 (-2.0), network errors != 500, structured mass_assignment detection."""
    # 1. Single HTTP 500 must deduct exactly 2.0 (not 3.0 or 3.5)
    t_500 = httpx.MockTransport(lambda req: httpx.Response(500, text="DB error"))
    d_500 = LiveHTTPDispatcher(client=httpx.Client(transport=t_500))
    rep_500 = d_500.dispatch_suite(
        "http://mock",
        [
            HTTPTestScenario(
                scenario_id="S1",
                persona=AdversarialPersona.BUSINESS_QA,
                method="GET",
                path="/crash",
                expected_status_codes=[200],
                description="Crash",
            )
        ],
    )
    assert rep_500.unhandled_500_errors == 1
    assert rep_500.reputation_disasters == 0
    assert rep_500.network_errors == 0
    assert rep_500.overall_score == 3.0
    assert rep_500.verdict == "FAIL"

    # 2. Network timeout must increment network_errors ONLY (unhandled_500_errors == 0)
    def _raise_timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("connection timed out")

    d_net = LiveHTTPDispatcher(client=httpx.Client(transport=httpx.MockTransport(_raise_timeout)))
    rep_net = d_net.dispatch_suite(
        "http://mock",
        [
            HTTPTestScenario(
                scenario_id="NET1",
                persona=AdversarialPersona.BUSINESS_QA,
                method="GET",
                path="/slow",
                expected_status_codes=[200],
                description="Timeout",
            )
        ],
    )
    assert rep_net.network_errors == 1
    assert rep_net.unhandled_500_errors == 0
    assert rep_net.overall_score == 3.5
    assert rep_net.verdict == "FAIL"

    # 3. Structured attack_category="mass_assignment" catches elevated permissions even with generic scenario_id
    t_ma = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"user": "bob", "permissions": ["*"]})
    )
    d_ma = LiveHTTPDispatcher(client=httpx.Client(transport=t_ma))
    rep_ma = d_ma.dispatch_suite(
        "http://mock",
        [
            HTTPTestScenario(
                scenario_id="CUSTOM_PROBE_99",
                persona=AdversarialPersona.RED_TEAM_HACKER,
                method="POST",
                path="/profile",
                body={"permissions": ["*"]},
                expected_status_codes=[200, 400, 403],
                attack_category="mass_assignment",
                sensitive_fields=["permissions"],
                severity_if_failed=AttackRiskSeverity.CRITICAL_EXPLOIT,
                description="Mass assign permissions",
            )
        ],
    )
    assert rep_ma.critical_exploits == 1
    assert rep_ma.overall_score == 2.5
    assert rep_ma.verdict == "FAIL"

    # 4. Deterministic QA/RedTeam probe suites do not initialize unused LLMs
    assert BusinessQAAgent().llm is None
    assert RedTeamHackerAgent().llm is None


def test_m03_sast_single_source_of_truth_consistency():
    """M-03: SecurityScanner shares canonical SECRET_PATTERNS and scoring math with SASTScanner."""
    assert SecurityScanner.SECRET_PATTERNS is SASTScanner.SECRET_PATTERNS

    findings = SASTScanner.scan_source("import os\nos.system('ls')\n")
    score, verdict, crit, high, _ = SASTScanner.calculate_robustness_score(findings, threshold=3.5)
    assert crit == 1
    assert high == 0
    assert score == 2.5
    assert verdict == "FAIL"


@pytest.mark.asyncio
async def test_m02_delivery_manager_removes_dead_breaker_and_implicit_cwd_test_hash(tmp_path: Path):
    """M-02: DeliveryManager has no unused breaker_agent and does not hash cwd tests/ implicitly."""
    storage = SessionStorage(storage_dir=tmp_path / "sessions")
    demo_llm = AntigravityNativeProvider(allow_demo_fallback=True)
    dm = DeliveryManager(llm=demo_llm, storage=storage)

    assert not hasattr(dm, "breaker_agent")

    session = await dm.run_isolated({"requirement": "Demo requirement"}, session_id="w4a-no-cwd-hash")
    assert session.artifacts.baseline_test_suite_hash is None


def test_m03_cli_session_attachment_and_verify_tests_tamper_detection(tmp_path: Path, monkeypatch):
    """M-03: `luna break --session-id` fails closed on missing session, attaches to existing, and `verify-tests` catches tampering."""
    runner = CliRunner()
    storage_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(storage_dir))

    clean_py = tmp_path / "clean_service.py"
    clean_py.write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")

    # 1. Fail-closed on non-existent session_id
    res_missing = runner.invoke(app, ["break", str(clean_py), "--session-id", "does-not-exist"])
    assert res_missing.exit_code == 1

    # 2. Fail-closed on path traversal session_id
    res_trav = runner.invoke(app, ["break", str(clean_py), "--session-id", "../evil"])
    assert res_trav.exit_code == 1

    # 3. Create valid existing session and attach breaker_report
    storage = SessionStorage(storage_dir=storage_dir)
    storage.save(SessionState(session_id="valid-sess-01", title="Wave 4A Test Session"))

    res_attach = runner.invoke(app, ["break", str(clean_py), "--session-id", "valid-sess-01"])
    assert res_attach.exit_code == 0
    updated = storage.get("valid-sess-01")
    assert updated is not None
    assert updated.artifacts.breaker_report is not None
    assert updated.artifacts.breaker_report["verdict"] == "PASS"

    # 4. Standalone `luna verify-tests snapshot` + `verify` + tamper detection (Q-07)
    test_suite_dir = tmp_path / "target_tests"
    test_suite_dir.mkdir()
    sample_test = test_suite_dir / "test_math.py"
    sample_test.write_text("def test_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8")

    # cũ -> mới (task 9.2): cũ `verify-tests snapshot` không cần khoá, exit 0; mới không có khoá thì
    # exit khác 0 và không ghi Baseline; snapshot dùng khoá từ fixture mới exit 0. Phần verify và
    # phát hiện sửa tệp bên dưới giữ nguyên.
    from luna.adapters.approval import wiring
    from tests.approval_fakes import HmacFakeApprover
    from tests.cli_fakes import patch_verify_tests_signer

    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: HmacFakeApprover(unavailable=True))
    res_no_key = runner.invoke(
        app,
        ["verify-tests", "snapshot", str(test_suite_dir), "--session-id", "valid-sess-01"],
    )
    assert res_no_key.exit_code != 0
    assert storage.get("valid-sess-01").artifacts.baseline_test_suite_hash is None
    patch_verify_tests_signer(monkeypatch, tmp_path)

    res_snap = runner.invoke(
        app,
        ["verify-tests", "snapshot", str(test_suite_dir), "--session-id", "valid-sess-01"],
    )
    assert res_snap.exit_code == 0

    res_verify_ok = runner.invoke(
        app,
        ["verify-tests", "verify", str(test_suite_dir), "--session-id", "valid-sess-01"],
    )
    assert res_verify_ok.exit_code == 0

    # Tamper with test file -> must FAIL (exit 1)
    sample_test.write_text("def test_ok():\n    assert True  # cheated!\n", encoding="utf-8")
    res_verify_tampered = runner.invoke(
        app,
        ["verify-tests", "verify", str(test_suite_dir), "--session-id", "valid-sess-01"],
    )
    assert res_verify_tampered.exit_code == 1
    assert "test_math.py" in res_verify_tampered.output
