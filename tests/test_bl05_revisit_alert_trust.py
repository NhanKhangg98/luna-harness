"""BL-05: a Revisit Alert carries the trust level of its unit, in the pack and in the pre-flight prompt text."""

from __future__ import annotations

from pathlib import Path

from luna.agents.delivery_manager import DeliveryManager
from luna.core.kb import (
    KBSearchRequest,
    KnowledgeDocType,
    KnowledgeTier,
    KnowledgeTrustLevel,
    KnowledgeUnit,
    SQLiteKBStore,
    build_context_pack,
)
from luna.core.state import SessionState
from tests.llm_fakes import NoCallLLM

TIER_1 = (KnowledgeTier.TIER_1_OWNER_PRINCIPLE, KnowledgeDocType.PRINCIPLE, KnowledgeTrustLevel.HUMAN_APPROVED)
TIER_3 = (KnowledgeTier.TIER_3_INFERRED, KnowledgeDocType.INFERRED_NOTE, KnowledgeTrustLevel.INFERRED)
TIER_4 = (KnowledgeTier.TIER_4_EXTERNAL_REF, KnowledgeDocType.EXTERNAL_REF, KnowledgeTrustLevel.EXTERNAL)


def _unit(kind: tuple[KnowledgeTier, KnowledgeDocType, KnowledgeTrustLevel], title: str, revisit: str) -> KnowledgeUnit:
    tier, doc_type, trust = kind
    return KnowledgeUnit(
        tier=tier,
        doc_type=doc_type,
        trust_level=trust,
        title=title,
        domain="storage",
        content="Storage engine choice for the local knowledge base with vector indexing.",
        revisit_when=revisit,
        source_uri="https://example.com/x" if tier == KnowledgeTier.TIER_4_EXTERNAL_REF else "AGENTS.md",
    )


def _alerts_by_title(store: SQLiteKBStore) -> dict[str, dict[str, str]]:
    pack = build_context_pack(store, KBSearchRequest(query="storage engine vector indexing"))
    return {a["title"]: a for a in pack.revisit_alerts}


def test_alert_of_always_included_principle_carries_its_trust(tmp_path: Path) -> None:
    with SQLiteKBStore(tmp_path / "kb.sqlite") as store:
        store.upsert_unit(_unit(TIER_1, "Principle P", "scale grows"), actor="human")
        alerts = _alerts_by_title(store)
    assert alerts["Principle P"]["trust_level"] == "human_approved"
    assert alerts["Principle P"]["revisit_when"] == "scale grows"


def test_alert_of_searched_inferred_and_external_units_carry_their_trust(tmp_path: Path) -> None:
    with SQLiteKBStore(tmp_path / "kb.sqlite") as store:
        store.upsert_unit(_unit(TIER_3, "Inferred note I", "guess fails"), actor="worker")
        store.upsert_unit(_unit(TIER_4, "External ref E", "vendor changes"), actor="worker")
        alerts = _alerts_by_title(store)
    assert alerts["Inferred note I"]["trust_level"] == "inferred"
    assert alerts["External ref E"]["trust_level"] == "external"


def test_preflight_text_labels_every_revisit_alert_with_its_trust(tmp_path: Path) -> None:
    with SQLiteKBStore(tmp_path / "kb.sqlite") as store:
        store.upsert_unit(_unit(TIER_1, "Principle P", "scale grows"), actor="human")
        store.upsert_unit(_unit(TIER_3, "Inferred note I", "guess fails"), actor="worker")
        dm = DeliveryManager(llm=NoCallLLM(), kb_store=store)
        text = dm._build_preflight_kb_context("storage engine vector indexing", SessionState(session_id="s-bl05", title="t"))
    alert_lines = [ln for ln in text.splitlines() if "revisit when" in ln]
    assert "- [trust=human_approved] Principle P: revisit when scale grows" in alert_lines
    assert "- [trust=inferred] Inferred note I: revisit when guess fails" in alert_lines
    assert all(ln.startswith("- [trust=") for ln in alert_lines)
