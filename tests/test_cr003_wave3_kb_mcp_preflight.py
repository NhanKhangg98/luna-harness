"""Wave 3 tests for CR-003: Read-Only MCP `luna_kb_search` & DeliveryManager Pre-Flight KB Injection.

Includes both Positive and Negative/Adversarial test coverage (Anti-Green-Bar-Illusion Q-06).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from luna.adapters.mcp.server import LunaMCPService, create_mcp_server
from luna.agents.delivery_manager import DeliveryManager
from luna.core.kb import (
    KBWorker,
    KnowledgeDocType,
    KnowledgeTier,
    KnowledgeTrustLevel,
    KnowledgeUnit,
    SQLiteKBStore,
)
from luna.core.state import SessionState
from tests.llm_fakes import NoCallLLM


def _extract_mcp_json(raw_result: Any) -> dict[str, Any]:
    if isinstance(raw_result, tuple):
        raw_result = raw_result[0]
    if isinstance(raw_result, list) and raw_result:
        first = raw_result[0]
        return json.loads(getattr(first, "text", first))
    if isinstance(raw_result, str):
        return json.loads(raw_result)
    raise AssertionError(f"Unexpected MCP result: {raw_result!r}")


# ---------------------------------------------------------------------------
# Positive Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_exposes_readonly_kb_search_and_no_kb_write_tools(tmp_path: Path) -> None:
    mcp = create_mcp_server(workspace_root=tmp_path)
    tools = await mcp.list_tools()
    names = {t.name for t in tools}

    assert len(names) == 8
    assert "luna_kb_search" in names
    # Strict CQRS read-only guarantee: NO write/delete/upsert KB tools on MCP (C-07 / A-02)
    for forbidden in ("luna_kb_write", "luna_kb_upsert", "luna_kb_delete", "luna_kb_sync", "luna_kb_accept"):
        assert forbidden not in names


@pytest.mark.asyncio
async def test_mcp_kb_search_uninitialized_does_not_mutate_disk(tmp_path: Path) -> None:
    mcp = create_mcp_server(workspace_root=tmp_path)
    res = _extract_mcp_json(await mcp.call_tool("luna_kb_search", {"query": "SQLite"}))
    assert res["ok"] is True
    assert res["data"]["kb_initialized"] is False
    assert res["data"]["active_principles"] == []
    # Strictly read-only: must NOT create kb.sqlite on disk
    assert not (tmp_path / ".luna" / "kb" / "kb.sqlite").exists()


@pytest.mark.asyncio
async def test_mcp_kb_search_returns_four_tier_pack_with_zero_stdout(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    kb_file = tmp_path / ".luna" / "kb" / "kb.sqlite"
    with SQLiteKBStore(kb_file) as store:
        worker = KBWorker(tmp_path, store)
        store.upsert_unit(
            KnowledgeUnit(
                tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
                doc_type=KnowledgeDocType.PRINCIPLE,
                trust_level=KnowledgeTrustLevel.HUMAN_APPROVED,
                title="Zero Infra Local First",
                domain="architecture",
                content="Always prefer zero-infra local-first SQLite over heavy external DBs for v1.",
                source_uri="AGENTS.md",
            ),
            actor="human",
        )
        worker.add_decision(
            title="KB Storage Engine",
            problem="Select KB backend",
            chosen="SQLite WAL + FTS5",
            rejected_alternatives=["Milvus + Postgres (too heavy)"],
            revisit_when="KB > 100k chunks",
        )
        worker.add_external_ref(
            title="Cloud Vector DB Benchmark",
            content="Managed vector DBs support billion-scale SQLite alternatives.",
            source_uri="https://example.com/bench",
        )

    mcp = create_mcp_server(workspace_root=tmp_path)
    res = _extract_mcp_json(await mcp.call_tool("luna_kb_search", {"query": "SQLite WAL", "top_k": 5}))

    assert res["ok"] is True
    data = res["data"]
    assert data["kb_initialized"] is True
    assert len(data["active_principles"]) == 1
    assert any(h["chosen"] == "SQLite WAL + FTS5" for h in data["system_reality"])
    assert data["external_references"]["untrusted_reference"] is True
    assert any("100k chunks" in a["revisit_when"] for a in data["revisit_alerts"])
    assert capsys.readouterr().out == ""


def test_delivery_manager_preflight_kb_injection_preserves_raw_requirement(tmp_path: Path) -> None:
    kb_file = tmp_path / ".luna" / "kb" / "kb.sqlite"
    with SQLiteKBStore(kb_file) as store:
        worker = KBWorker(tmp_path, store)
        store.upsert_unit(
            KnowledgeUnit(
                tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
                doc_type=KnowledgeDocType.PRINCIPLE,
                trust_level=KnowledgeTrustLevel.HUMAN_APPROVED,
                title="Infrastructure Over Prompt",
                content="Enforce all quality gates in Python code.",
                source_uri="AGENTS.md",
            ),
            actor="human",
        )
        worker.add_decision(
            title="Storage Choice",
            problem="Storage for KB",
            chosen="SQLite WAL",
            rejected_alternatives=["Postgres"],
            revisit_when="Multi-tenant SaaS scale",
        )

        # cũ → mới (task 23.3): cũ dựa vào GeminiProvider() mặc định; mới truyền provider tường minh (NoCallLLM: pre-flight KB không gọi model)
        dm = DeliveryManager(llm=NoCallLLM(), kb_store=store)
        session = SessionState(session_id="s-preflight", title="Test")
        original_req = "Design KB storage"

        kb_ctx = dm._build_preflight_kb_context(original_req, session)
        assert "Infrastructure Over Prompt" in kb_ctx
        assert "Chosen: SQLite WAL" in kb_ctx
        assert "Multi-tenant SaaS scale" in kb_ctx
        assert session.artifacts.kb_preflight_context.active_principles_count == 1
        # mở rộng (task 10.2): mỗi mục của pack mang nhãn mức tin cậy
        item_lines = [ln for ln in kb_ctx.splitlines() if ln.startswith("- ") and "revisit when" not in ln]
        assert item_lines
        assert all(ln.startswith("- [trust=") for ln in item_lines)
        assert "- [trust=human_approved] Infrastructure Over Prompt" in kb_ctx
        # Blind review invariant: original requirement string remains untouched
        assert original_req == "Design KB storage"


# ---------------------------------------------------------------------------
# Negative & Adversarial Tests (Anti-Green-Bar-Illusion Q-06)
# ---------------------------------------------------------------------------


def test_adversarial_mcp_kb_workspace_confinement_blocked(tmp_path: Path) -> None:
    outside_kb = tmp_path.parent / "outside.sqlite"
    with pytest.raises(ValueError):
        LunaMCPService(workspace_root=tmp_path, kb_path=outside_kb)


@pytest.mark.asyncio
async def test_adversarial_mcp_kb_dlp_and_corrupt_fail_closed(tmp_path: Path) -> None:
    kb_file = tmp_path / ".luna" / "kb" / "kb.sqlite"
    kb_file.parent.mkdir(parents=True, exist_ok=True)
    kb_file.write_bytes(b"CORRUPT_NOT_SQLITE" * 40)

    mcp = create_mcp_server(workspace_root=tmp_path)
    secret = "sk-proj-9876543210abcdefghijklmnop"
    res = _extract_mcp_json(
        await mcp.call_tool("luna_kb_search", {"query": f"leak {secret}", "top_k": 999, "max_tokens": 99999})
    )
    assert res["ok"] is False
    # cũ → mới (task 27.4): cũ mã tự đặt KB_SEARCH_ERROR cho mọi lỗi KB; mới tool dùng chung ánh xạ lỗi với CLI,
    # nên KB hỏng báo mã miền KB_DB_CORRUPT (cùng mã `luna kb status` báo).
    assert res["error"]["code"] == "KB_DB_CORRUPT"
    assert secret not in json.dumps(res)


def test_adversarial_delivery_manager_preflight_noop_when_kb_missing_or_broken() -> None:
    class _BrokenKBStore:
        def list_units(self, **kwargs: Any) -> Any:
            raise RuntimeError("Simulated DB crash")

    session = SessionState(session_id="s-noop", title="Test")
    # cũ → mới (task 23.3): cũ dựa vào GeminiProvider() mặc định; mới truyền provider tường minh
    dm_none = DeliveryManager(llm=NoCallLLM(), kb_store=None)
    assert dm_none._build_preflight_kb_context("Build API", session) == ""

    # cũ -> mới (task 10.2): cũ KB hỏng trả chuỗi rỗng, không dấu vết; mới vẫn trả chuỗi rỗng và có
    # một event KB_QUERY_FAILED kèm lý do.
    dm_broken = DeliveryManager(llm=NoCallLLM(), kb_store=_BrokenKBStore())  # type: ignore[arg-type]
    assert dm_broken._build_preflight_kb_context("Build API", session) == ""
    failed = [e for e in dm_broken.event_bus.history if e.event_type.value == "kb_query_failed"]
    assert len(failed) == 1
    assert "Simulated DB crash" in failed[0].payload["reason"]
    assert [e for e in dm_none.event_bus.history if e.event_type.value == "kb_query_failed"] == []
