"""Requirement 5.4 / 5.7 (D12): `luna kb sync` proposes, it never writes Tier 1 or human_approved."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.core.kb import (
    KBSearchRequest,
    KBWorker,
    KnowledgeStatus,
    KnowledgeTier,
    ProposalStatus,
    SQLiteKBStore,
    build_context_pack,
)
from luna.core.kb.models import KnowledgeDocType, KnowledgeTrustLevel, KnowledgeUnit

AGENTS = (
    "# AGENTS\n\n"
    "1. **Computational Scaffold**: Never trust LLM self-computed scores; use pure Python.\n"
    "2. **Infrastructure Over Prompt**: Enforce safety with WatchdogTimer and Fail-Closed gates.\n"
)
CR_APPROVED = {
    "ticket_id": "CR-001",
    "ticket_type": "cr",
    "title": "DocSync Mechanism",
    "description": "Deterministic docs-vs-code gate.",
    "status": "APPROVED",
    "door_type": "type_1",
    "impact_summary": "Added luna/core/docsync.",
    "decision_reason": "Owner approved.",
}


def _workspace(root: Path, *, agents: bool = True, cr: bool = True, docs: bool = True) -> Path:
    if agents:
        (root / "AGENTS.md").write_text(AGENTS, encoding="utf-8")
    if docs:
        (root / "docs").mkdir(parents=True, exist_ok=True)
        (root / "docs" / "ARCHITECTURE.md").write_text("# Arch\n\n## Storage\nSQLite WAL.\n", encoding="utf-8")
    if cr:
        tickets = root / ".luna" / "tickets"
        tickets.mkdir(parents=True, exist_ok=True)
        (tickets / "CR-001.json").write_text(json.dumps(CR_APPROVED), encoding="utf-8")
    return root


def _store(root: Path) -> SQLiteKBStore:
    return SQLiteKBStore(root / ".luna" / "kb" / "kb.sqlite")


def _legacy_unit(title: str, content: str, *, source_uri: str = "AGENTS.md", tags: list[str] | None = None) -> KnowledgeUnit:
    """A Tier 1 unit exactly as the bootstrap at 9ed70d2 wrote it."""
    return KnowledgeUnit(
        tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
        doc_type=KnowledgeDocType.PRINCIPLE,
        trust_level=KnowledgeTrustLevel.HUMAN_APPROVED,
        title=title,
        domain="architecture",
        problem="Core architectural invariant from AGENTS.md",
        content=content,
        tags=tags if tags is not None else ["invariant", "agents-md", "bootstrap"],
        source_uri=source_uri,
        linked_paths=[source_uri] if source_uri == "AGENTS.md" else [],
    )


# ---- 10.3 -------------------------------------------------------------------------------


def test_accepting_proposal_promotes_content_to_tier1(tmp_path: Path) -> None:
    _workspace(tmp_path)
    with _store(tmp_path) as store:
        KBWorker(tmp_path, store).sync(bootstrap=True)
        assert store.list_units(tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE) == []
        proposal = store.list_proposals(status=ProposalStatus.PENDING)[0]
        store.resolve_proposal(proposal.proposal_id, accept=True)
        t1 = store.list_units(tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE)
        assert [u.title for u in t1] == [proposal.title]
        assert t1[0].trust_level == KnowledgeTrustLevel.HUMAN_APPROVED


def test_dismissed_proposal_is_not_proposed_again(tmp_path: Path) -> None:
    _workspace(tmp_path)
    with _store(tmp_path) as store:
        worker = KBWorker(tmp_path, store)
        worker.sync(bootstrap=True)
        for prop in store.list_proposals(status=ProposalStatus.PENDING):
            store.resolve_proposal(prop.proposal_id, accept=False)
        again = worker.sync(bootstrap=True)
        assert again.proposals_created == 0
        assert store.list_proposals(status=ProposalStatus.PENDING) == []


def test_cr_ticket_ingested_as_verified_evidence(tmp_path: Path) -> None:
    _workspace(tmp_path, agents=False, docs=False)
    with _store(tmp_path) as store:
        KBWorker(tmp_path, store).sync()
        crs = [u for u in store.list_units(tier=KnowledgeTier.TIER_2_SYSTEM_REALITY) if u.title.startswith("CR-001")]
        assert len(crs) == 1
        assert crs[0].trust_level == KnowledgeTrustLevel.VERIFIED_EVIDENCE


def test_sync_prints_pending_proposal_count(tmp_path: Path) -> None:
    _workspace(tmp_path)
    result = CliRunner().invoke(app, ["kb", "sync", "--workspace", str(tmp_path), "--bootstrap"])
    assert result.exit_code == 0, result.stdout
    flat = " ".join(result.stdout.split())
    assert "Proposal đang chờ duyệt: 2" in flat
    assert "luna kb inbox" in flat


@pytest.mark.parametrize(
    ("agents", "cr", "docs"),
    [(True, True, True), (False, True, True), (True, False, False), (False, False, False), (True, True, False)],
    ids=["all", "no-agents", "agents-only", "empty", "agents+cr"],
)
def test_property7_sync_on_fresh_kb_creates_no_tier1_and_no_human_approved(tmp_path: Path, agents, cr, docs) -> None:
    _workspace(tmp_path, agents=agents, cr=cr, docs=docs)
    with _store(tmp_path) as store:
        KBWorker(tmp_path, store).sync(bootstrap=True)
        units = store.list_units(status=None, active_only=False, limit=1000)
        assert [u for u in units if u.tier == KnowledgeTier.TIER_1_OWNER_PRINCIPLE] == []
        assert [u for u in units if u.trust_level == KnowledgeTrustLevel.HUMAN_APPROVED] == []


# ---- 10.4 -------------------------------------------------------------------------------


def _legacy_kb(root: Path, store: SQLiteKBStore) -> list[str]:
    ids = []
    for title, body in (
        ("Computational Scaffold", "Never trust LLM self-computed scores; use pure Python."),
        ("Infrastructure Over Prompt", "Enforce safety with WatchdogTimer and Fail-Closed gates."),
    ):
        ids.append(store.upsert_unit(_legacy_unit(title, body), actor="human").unit.id)
    return ids


def test_legacy_bootstrap_tier1_units_become_stale_with_proposals(tmp_path: Path) -> None:
    _workspace(tmp_path)
    with _store(tmp_path) as store:
        ids = _legacy_kb(tmp_path, store)
        report = KBWorker(tmp_path, store).sync()  # plain sync, KB not empty
        assert report.legacy_tier1_staled == 2
        stale = {u.id for u in store.list_units(status=KnowledgeStatus.STALE, active_only=True)}
        assert set(ids) <= stale
        refs = {p.source_ref for p in store.list_proposals(status=ProposalStatus.PENDING)}
        assert any(ref.startswith("AGENTS.md#legacy:") for ref in refs)
        titles = {p.title for p in store.list_proposals(status=ProposalStatus.PENDING)}
        assert {"Computational Scaffold", "Infrastructure Over Prompt"} <= titles


def test_stale_units_are_not_in_always_loaded_tier1(tmp_path: Path) -> None:
    _workspace(tmp_path)
    with _store(tmp_path) as store:
        _legacy_kb(tmp_path, store)
        before = build_context_pack(store, KBSearchRequest(query="Python scores"))
        assert len(before.active_principles) == 2
        KBWorker(tmp_path, store).sync()
        after = build_context_pack(store, KBSearchRequest(query="Python scores"))
        assert after.active_principles == []


def test_human_created_tier1_units_are_untouched(tmp_path: Path) -> None:
    _workspace(tmp_path)
    with _store(tmp_path) as store:
        manual = store.upsert_unit(
            _legacy_unit("Owner rule", "Ship small changes.", source_uri="manual:owner", tags=["owner"]), actor="human"
        ).unit.id
        agents_no_tag = store.upsert_unit(
            _legacy_unit("Hand-written from AGENTS.md", "Keep core headless.", tags=["owner"]), actor="human"
        ).unit.id
        KBWorker(tmp_path, store).sync()
        active = {u.id for u in store.list_units(tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE)}
        assert {manual, agents_no_tag} <= active


def test_legacy_migration_is_idempotent(tmp_path: Path) -> None:
    _workspace(tmp_path)
    with _store(tmp_path) as store:
        _legacy_kb(tmp_path, store)
        worker = KBWorker(tmp_path, store)
        first = worker.sync()
        pending = len(store.list_proposals(status=ProposalStatus.PENDING))
        second = worker.sync()
        third = worker.sync(bootstrap=True)
        assert first.legacy_tier1_staled == 2
        assert second.legacy_tier1_staled == 0 and third.legacy_tier1_staled == 0
        assert second.proposals_created == 0
        assert len(store.list_proposals(status=ProposalStatus.PENDING)) >= pending
        assert len(store.list_units(status=KnowledgeStatus.STALE, active_only=True)) == 2
