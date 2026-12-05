"""Wave 1 Negative & Adversarial Verification Suite (P0 Security & Fail-Closed).

Directly reproduces and verifies remediation for Tech Lead Critical/High findings:
- C1/C2: AntigravityNativeProvider fail-closed default & anti-cheat demo mode
- C6: Gemini x-goog-api-key header (zero key in URL), DLP URL/error/Luhn checks, BaseAgent TASK_FAILED redaction
- C7: SessionStorage path traversal blocking ('../escaped', slashes, empty)
- H8: GoldenDataHarvester synthetic, missing-requirement, and missing-execution rejection
- H11: GitHubHarvester fail-closed UNKNOWN license & max_age_days filtering
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from luna.adapters.llm.antigravity import AntigravityNativeProvider
from luna.adapters.llm.gemini import GeminiProvider
from luna.agents.base import BaseAgent
from luna.capability.harvester.github_harvester import GitHubHarvester
from luna.core.events import EventBus, EventType
from luna.core.persistence import SessionStorage
from luna.core.security.dlp import ZeroTrustDLP
from luna.core.state import PipelineStatus, SessionState
from luna.core.watchdog import WatchdogTimer
from luna.flywheel.benchmark import PainBenchmarkRunner
from luna.flywheel.harvester import GoldenDataHarvester
from luna.phases.b0_intake.models import IntakeAnalysisResult


@pytest.mark.asyncio
async def test_c1_antigravity_provider_fail_closed_by_default(tmp_path: Path):
    """C1: Without bridge file or env payload, default AntigravityNativeProvider must fail closed."""
    provider = AntigravityNativeProvider(bridge_file=tmp_path / "missing_bridge.json")
    assert provider.is_synthetic is False

    with pytest.raises(RuntimeError, match="fail-closed"):
        provider.generate_sync("Test prompt")

    with pytest.raises(RuntimeError, match="fail-closed"):
        await provider.generate_structured("Build a pet-grooming app", IntakeAnalysisResult)


def test_c2_antigravity_demo_mode_cannot_cheat_benchmark(tmp_path: Path):
    """C2: Explicit demo mode must be labeled synthetic and must NOT pass the keyword benchmark."""
    demo_provider = AntigravityNativeProvider(
        bridge_file=tmp_path / "missing_bridge.json",
        allow_demo_fallback=True,
    )
    assert demo_provider.is_synthetic is True

    runner = PainBenchmarkRunner()
    report = runner.run_benchmark_sync(demo_provider)
    assert report.passed_cases == 0
    assert report.verdict == "FAILED"


def test_c6_gemini_uses_header_not_query_param_and_redacts_errors():
    """C6: API key must be sent via x-goog-api-key header, never in URL query string."""
    secret_key = "AIzaSyA12345678901234567890123456789012"
    provider = GeminiProvider(api_key=secret_key)

    endpoint = provider._build_endpoint()
    headers = provider._build_headers()

    assert "?key=" not in endpoint
    assert secret_key not in endpoint
    assert headers["x-goog-api-key"] == secret_key

    safe_err = provider._safe_http_error(RuntimeError(f"403 for https://example.com/v1?key={secret_key}"))
    assert secret_key not in str(safe_err)
    assert "[REDACTED" in str(safe_err)


def test_c6_dlp_luhn_avoids_order_id_false_positive_and_masks_url_secrets():
    """C6/DLP: Non-Luhn 16-digit order IDs stay intact; Luhn cards & URL secrets are redacted."""
    dlp = ZeroTrustDLP()
    order_text = "Mã đơn hàng: 1234567812345678 đã xác nhận."
    assert dlp.sanitize(order_text).has_violations is False

    card_res = dlp.sanitize("Thẻ: 4111-1111-1111-1111")
    assert card_res.has_violations is True
    assert "[REDACTED_CREDIT_CARD]" in card_res.clean_text

    url_res = dlp.sanitize("POST https://api.example.com/v1?api_key=supersecret999&foo=bar")
    assert "supersecret999" not in url_res.clean_text
    assert "[REDACTED_URL_SECRET]" in url_res.clean_text


@pytest.mark.asyncio
async def test_c6_base_agent_redacts_secret_in_task_failed_event():
    """C6: BaseAgent.run_isolated must sanitize secrets before publishing TASK_FAILED."""
    secret_key = "AIzaSyA12345678901234567890123456789012"
    bus = EventBus()
    captured = []
    bus.subscribe(lambda ev: captured.append(ev))

    class CrashingAgent(BaseAgent):
        async def execute(self, payload, session_id: str):
            raise RuntimeError(f"Upstream 403 at https://api.google.com?key={secret_key}")

    # cũ → mới (task 23.3): cũ nhận GeminiProvider() mặc định dù không gọi model; mới require_llm=False
    agent = CrashingAgent(
        name="Crash", role="Test", event_bus=bus, watchdog=WatchdogTimer(0, allow_disable=True), require_llm=False
    )
    with pytest.raises(RuntimeError):
        await agent.run_isolated({}, session_id="s-c6")

    failed_events = [e for e in captured if e.event_type == EventType.TASK_FAILED]
    assert len(failed_events) == 1
    assert secret_key not in failed_events[0].payload["error"]
    assert "[REDACTED" in failed_events[0].payload["error"]


@pytest.mark.parametrize("bad_id", ["../escaped", "..\\escaped", "a/b", "a\\b", "", "a" * 65, "id with spaces"])
def test_c7_session_storage_blocks_path_traversal(tmp_path: Path, bad_id: str):
    """C7: Reproduces Tech Lead Probe #7 — invalid/traversal session_id must raise ValueError."""
    storage = SessionStorage(storage_dir=tmp_path / "sessions")
    bad_session = SessionState(session_id=bad_id, title="Evil")

    with pytest.raises(ValueError, match="Invalid session_id"):
        storage.save(bad_session)

    with pytest.raises(ValueError, match="Invalid session_id"):
        storage.get(bad_id)

    assert not (tmp_path / "escaped.json").exists()


def test_h8_golden_harvester_rejects_synthetic_short_req_and_no_exec(tmp_path: Path):
    """H8: Prevents Model Collapse by rejecting synthetic, short-title, and LLM-only sessions."""
    storage = SessionStorage(storage_dir=tmp_path / "sessions")
    harvester = GoldenDataHarvester(storage=storage, output_dir=tmp_path / "golden")

    synthetic_sess = SessionState(
        session_id="synth-01",
        title="Demo",
        status=PipelineStatus.COMPLETED,
        artifacts={"synthetic": True, "requirement": "Full requirement text exceeding twenty chars."},
    )
    ok, reason = harvester.is_session_golden(synthetic_sess)
    assert ok is False
    assert "synthetic" in reason.lower()

    short_req_sess = SessionState(
        session_id="short-01",
        title="Thanh toán QR Long Châu",
        status=PipelineStatus.COMPLETED,
        artifacts={},
    )
    ok2, reason2 = harvester.is_session_golden(short_req_sess)
    assert ok2 is False
    assert "requirement" in reason2.lower()

    no_exec_sess = SessionState(
        session_id="no-exec-01",
        title="LLM Only",
        status=PipelineStatus.COMPLETED,
        artifacts={
            "requirement": "Full requirement text exceeding twenty characters for validation.",
            "intake_analysis": {
                "topic": "T",
                "dimensions": [],
                "weighted_score": 4.5,
                "verdict": "PASS",
                "follow_up_questions": [],
                "next_steps": [],
            },
        },
    )
    ok3, reason3 = harvester.is_session_golden(no_exec_sess)
    assert ok3 is False
    assert "thực thi" in reason3.lower()


def test_h11_github_harvester_rejects_unknown_license_and_stale_repos():
    """H11: Fail-closed license (UNKNOWN rejected) and max_age_days enforcement."""
    harvester = GitHubHarvester(max_age_days=365)
    recent_iso = datetime.now(UTC).isoformat()
    stale_iso = (datetime.now(UTC) - timedelta(days=500)).isoformat()

    items = [
        {"full_name": "org/unknown-lic", "html_url": "https://github.com/org/a", "license": {"spdx_id": "UNKNOWN"}, "pushed_at": recent_iso, "stargazers_count": 1000},
        {"full_name": "org/stale-mit", "html_url": "https://github.com/org/b", "license": {"spdx_id": "MIT"}, "pushed_at": stale_iso, "stargazers_count": 1000},
        {"full_name": "org/good-mit", "html_url": "https://github.com/org/c", "license": {"spdx_id": "MIT"}, "pushed_at": recent_iso, "stargazers_count": 1000},
    ]
    filtered = harvester._filter_items(items, language="python")
    assert len(filtered) == 1
    assert filtered[0].full_name == "org/good-mit"
