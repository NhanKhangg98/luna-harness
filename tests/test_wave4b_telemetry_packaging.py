"""Wave 4B Negative & Adversarial Verification Suite (M-04 Telemetry/429/Pooling + M-05 Packaging).

Verifies:
- M-04: GeminiProvider extracts usageMetadata -> emits TelemetryRecordedEvent (zero key leak),
        retries transient 429 with short Retry-After (<= 10s), fails fast on FreeTier limit: 0
        or long Retry-After (> 10s), reuses AsyncClient loop-safely, and `luna show` displays Telemetry.
- M-05: pyproject.toml has PEP 517 [build-system], synced version 0.2.0 matching luna.__version__,
        and consistent requires-python >= 3.11.
"""

import asyncio
import tomllib
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

import luna
from luna.adapters.llm.gemini import GeminiProvider
from luna.cli import app
from luna.core.events import EventBus, EventType, TelemetryRecordedEvent
from luna.core.persistence import SessionStorage
from luna.core.state import SessionState


@pytest.mark.asyncio
async def test_m04_gemini_emits_telemetry_event_from_usage_metadata():
    """M-04: Successful Gemini response extracts usageMetadata and publishes TelemetryRecordedEvent."""
    secret_key = "AIzaSySecretKey1234567890123456789012345"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-goog-api-key") == secret_key
        assert "?key=" not in str(request.url)
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Hello from Gemini 4"}]}}],
                "usageMetadata": {
                    "promptTokenCount": 1200,
                    "candidatesTokenCount": 300,
                    "thoughtsTokenCount": 500,
                    "totalTokenCount": 2000,
                },
            },
        )

    bus = EventBus()
    captured: list[TelemetryRecordedEvent] = []
    bus.subscribe(lambda ev: captured.append(ev) if isinstance(ev, TelemetryRecordedEvent) else None)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        provider = GeminiProvider(
            api_key=secret_key,
            model="gemini-4-hydrogen",
            event_bus=bus,
            session_id="w4b-tel-01",
            client=mock_client,
        )
        text = await provider.generate("Test prompt")

    assert text == "Hello from Gemini 4"
    assert len(captured) == 1
    ev = captured[0]
    assert ev.event_type == EventType.TELEMETRY_RECORDED
    assert ev.model == "gemini-4-hydrogen"
    assert ev.prompt_tokens == 1200
    assert ev.output_tokens == 300
    assert ev.thought_tokens == 500
    assert ev.total_tokens == 2000
    assert ev.estimated_cost_usd > 0.0
    assert secret_key not in ev.model_dump_json()


@pytest.mark.asyncio
async def test_m04_gemini_429_short_retry_succeeds_and_hard_quota_fails_fast():
    """M-04 & Risk R5: Retry short 429 (Retry-After <= 10s); fail-fast on FreeTier limit: 0 or Retry-After > 10s."""
    # 1. Transient 429 with short Retry-After: 0.01 succeeds on 2nd attempt
    attempts_short = 0

    def short_429_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_short
        attempts_short += 1
        if attempts_short == 1:
            return httpx.Response(429, headers={"Retry-After": "0.01"}, text="Rate limit temporary")
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Recovered"}]}}],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "totalTokenCount": 15},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(short_429_handler)) as c1:
        p1 = GeminiProvider(api_key="test-key", model="gemini-4-hydrogen", max_retries=2, client=c1)
        out = await p1.generate("Ping")
        assert out == "Recovered"
        assert attempts_short == 2

    # 2. FreeTier limit: 0 must fail-fast on attempt 1 (NO wasted retries)
    attempts_free = 0

    def free_tier_429_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_free
        attempts_free += 1
        return httpx.Response(
            429,
            headers={"Retry-After": "1"},
            text='{"error":{"message":"Quota exceeded: GenerateRequestsPerDayPerProjectPerModel-FreeTier, limit: 0"}}',
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(free_tier_429_handler)) as c2:
        p2 = GeminiProvider(api_key="test-key", model="gemini-4-neon", max_retries=2, client=c2)
        with pytest.raises(RuntimeError, match="Gemini API request failed"):
            await p2.generate("Ping")
        assert attempts_free == 1

    # 3. Retry-After > 10s must fail-fast on attempt 1 (prevent Watchdog hang)
    attempts_long = 0

    def long_429_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts_long
        attempts_long += 1
        return httpx.Response(429, headers={"Retry-After": "60"}, text="Too many requests")

    async with httpx.AsyncClient(transport=httpx.MockTransport(long_429_handler)) as c3:
        p3 = GeminiProvider(api_key="test-key", model="gemini-4-neon", max_retries=2, client=c3)
        with pytest.raises(RuntimeError, match="Gemini API request failed"):
            await p3.generate("Ping")
        assert attempts_long == 1


def test_m04_gemini_loop_safe_client_pooling():
    """M-04 & Risk R4: Pooled AsyncClient is reused within one loop and safely recreated across asyncio.run() calls."""
    provider = GeminiProvider(api_key="test-key", model="gemini-4-hydrogen")

    async def _loop_one() -> tuple[int, int]:
        c1 = provider._get_client()
        c2 = provider._get_client()
        id1, id2 = id(c1), id(c2)
        await provider.aclose()
        return id1, id2

    async def _loop_two() -> bool:
        c3 = provider._get_client()
        is_open = not c3.is_closed
        await provider.aclose()
        return is_open

    id1, id2 = asyncio.run(_loop_one())
    assert id1 == id2
    assert asyncio.run(_loop_two()) is True


def test_m04_cli_show_renders_aggregated_telemetry(tmp_path: Path, monkeypatch):
    """M-04: `luna show <id>` aggregates TELEMETRY_RECORDED events from .events.jsonl."""
    storage_dir = tmp_path / "sessions"
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(storage_dir))

    storage = SessionStorage(storage_dir=storage_dir)
    storage.save(SessionState(session_id="tel-show-01", title="Telemetry Demo"))
    storage.append_event(
        "tel-show-01",
        TelemetryRecordedEvent(
            session_id="tel-show-01",
            provider="gemini",
            model="gemini-4-hydrogen",
            prompt_tokens=1000,
            output_tokens=250,
            thought_tokens=150,
            total_tokens=1400,
            estimated_cost_usd=0.00039,
            latency_ms=420.0,
        ),
    )
    storage.append_event(
        "tel-show-01",
        TelemetryRecordedEvent(
            session_id="tel-show-01",
            provider="gemini",
            model="gemini-4-neon",
            prompt_tokens=500,
            output_tokens=100,
            thought_tokens=50,
            total_tokens=650,
            estimated_cost_usd=0.00055,
            latency_ms=680.0,
        ),
    )

    runner = CliRunner()
    res = runner.invoke(app, ["show", "tel-show-01"])
    assert res.exit_code == 0
    normalized = " ".join(res.output.split())
    assert "Telemetry" in normalized
    assert "2 LLM call(s)" in normalized
    assert "2,050 tokens" in normalized


def test_m05_packaging_build_system_and_version_sync():
    """M-05 / v0.3.0: pyproject.toml defines PEP 517 [build-system], >=3.11, [mcp] extra, and synced version."""
    pyproject_path = Path(__file__).resolve().parent.parent / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    assert "build-system" in data
    assert data["build-system"]["build-backend"] == "setuptools.build_meta"
    assert data["project"]["version"] == luna.__version__
    # cũ -> mới (release 0.4.0, 2026-12-07): cũ "0.3.0"; mới "0.4.0"
    assert luna.__version__ == "0.4.0"
    assert data["project"]["requires-python"] == ">=3.11"
    assert "mcp" in data["project"]["optional-dependencies"]
