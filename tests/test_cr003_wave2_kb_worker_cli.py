"""Wave 2 tests for CR-003: KBWorker (Bootstrap, Sync, Passive Inbox, Drift, Compact) & CLI `luna kb`.

Includes both Positive and Negative/Adversarial test coverage (Anti-Green-Bar-Illusion Q-06).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.core.events import BaseEvent, EventBus, EventType, HITLResolvedEvent
from luna.core.kb import (
    KBWorker,
    KnowledgeStatus,
    KnowledgeTier,
    ProposalStatus,
    SQLiteKBStore,
)
from luna.core.kb.worker import _confine_path

RUNNER = CliRunner()


def _seed_workspace(root: Path) -> None:
    (root / "AGENTS.md").write_text(
        "# AGENTS\n\n"
        "1. **Computational Scaffold**: Never trust LLM self-computed scores; use pure Python.\n"
        "2. **Infrastructure Over Prompt**: Enforce safety with WatchdogTimer and Fail-Closed gates.\n",
        encoding="utf-8",
    )
    docs_dir = root / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / "ARCHITECTURE.md").write_text(
        "# Architecture\n\n## Storage Layer\nLuna prefers local-first SQLite WAL over heavy cloud databases.\n",
        encoding="utf-8",
    )
    plans_dir = root / ".luna" / "plans"
    plans_dir.mkdir(parents=True, exist_ok=True)
    (plans_dir / "CR-001-plan.md").write_text(
        "# Plan\n\n## DocSync\nDeterministic AST checks prevent documentation drift.\n",
        encoding="utf-8",
    )
    tickets_dir = root / ".luna" / "tickets"
    tickets_dir.mkdir(parents=True, exist_ok=True)
    (tickets_dir / "CR-001.json").write_text(
        json.dumps(
            {
                "ticket_id": "CR-001",
                "ticket_type": "cr",
                "title": "DocSync Mechanism",
                "description": "Deterministic docs-vs-code gate.",
                "status": "APPLIED",
                "door_type": "type_1",
                "impact_summary": "Added luna/core/docsync and luna docs CLI.",
                "decision_reason": "Owner approved all 3 waves.",
            }
        ),
        encoding="utf-8",
    )
    (tickets_dir / "BUG-001.json").write_text(
        json.dumps(
            {
                "ticket_id": "BUG-001",
                "ticket_type": "bug",
                "title": "Fix FTS5 hyphen query crash",
                "description": "Hyphen in C-07 parsed as NOT operator.",
                "status": "CLOSED",
                "root_cause": "Unescaped FTS5 MATCH string",
                "fix_summary": "Quote alphanumeric tokens in sanitize_fts5_query",
                "evidence_refs": ["pytest: 100% pass"],
            }
        ),
        encoding="utf-8",
    )
    sessions_dir = root / ".luna" / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    (sessions_dir / "s-verified.json").write_text(
        json.dumps(
            {
                "session_id": "s-verified",
                "trust_level": "human_verified",
                "status": "completed",
                "raw_requirement": "Build deterministic KB layer.",
            }
        ),
        encoding="utf-8",
    )
    (sessions_dir / "s-unverified.json").write_text(
        json.dumps(
            {
                "session_id": "s-unverified",
                "trust_level": "self_evaluated",
                "status": "hitl_pending",
                "raw_requirement": "Unverified self-evaluated draft that must NOT enter KB.",
            }
        ),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Positive Tests
# ---------------------------------------------------------------------------


def test_worker_bootstrap_sync_idempotent_and_skips_unverified(tmp_path: Path) -> None:
    _seed_workspace(tmp_path)
    with SQLiteKBStore(tmp_path / ".luna" / "kb" / "kb.sqlite") as store:
        worker = KBWorker(tmp_path, store)
        rep1 = worker.sync(bootstrap=True)
        # cũ -> mới (task 10.3): cũ sync tạo 2 đơn vị Tier 1 từ AGENTS.md và added >= 5;
        # mới 0 đơn vị Tier 1, 2 proposal đang chờ, added >= 3 (chỉ Tier 2).
        assert rep1.added >= 3
        assert rep1.skipped_unverified == 1
        assert rep1.proposals_created == 2
        assert rep1.proposals_pending == 2

        assert store.list_units(tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE) == []
        proposals = store.list_proposals(status=ProposalStatus.PENDING)
        assert len(proposals) == 2
        assert any("Computational Scaffold" in pr.title for pr in proposals)
        assert {pr.source_ref for pr in proposals} == {"AGENTS.md#1", "AGENTS.md#2"}
        assert all(pr.source_event == "kb_sync" for pr in proposals)

        # Unverified session must NOT be stored
        all_units = store.list_units(status=None, active_only=False)
        assert all("s-unverified" not in u.title for u in all_units)
        assert any("s-verified" in u.title for u in all_units)

        # Second sync with no changes must produce 0 ADDs and all NOOPs
        rep2 = worker.sync(bootstrap=False)
        assert rep2.added == 0
        assert rep2.updated == 0
        assert rep2.noop >= 3
        # A third sync with --bootstrap must not duplicate the AGENTS.md proposals
        rep3 = worker.sync(bootstrap=True)
        assert rep3.proposals_created == 0
        assert len(store.list_proposals(status=ProposalStatus.PENDING)) == 2


def test_worker_drift_detection_marks_modified_and_deleted_files_stale(tmp_path: Path) -> None:
    _seed_workspace(tmp_path)
    bus = EventBus()
    drift_events: list[BaseEvent] = []
    bus.subscribe(lambda ev: drift_events.append(ev) if ev.event_type == EventType.KB_DRIFT_DETECTED else None)

    with SQLiteKBStore(tmp_path / ".luna" / "kb" / "kb.sqlite") as store:
        worker = KBWorker(tmp_path, store, event_bus=bus)
        worker.sync(bootstrap=True)

        # Modify docs/ARCHITECTURE.md without re-syncing -> check_drift detects hash change
        (tmp_path / "docs" / "ARCHITECTURE.md").write_text(
            "# Architecture\n\n## Storage Layer\nChanged content causing drift.\n",
            encoding="utf-8",
        )
        drifted = worker.check_drift()
        assert drifted >= 1
        assert len(drift_events) >= 1

        stale_units = store.list_units(status=KnowledgeStatus.STALE, active_only=True)
        assert any(u.source_uri == "docs/ARCHITECTURE.md" for u in stale_units)


def test_worker_passive_event_capture_and_no_silent_tier1_write(tmp_path: Path) -> None:
    bus = EventBus()
    with SQLiteKBStore(tmp_path / ".luna" / "kb" / "kb.sqlite") as store:
        worker = KBWorker(tmp_path, store, event_bus=bus, max_proposals_per_batch=3)
        worker.attach(bus)

        # Fire 5 distinct HITL_RESOLVED events -> capped at 3 proposals, 0 silent Tier-1 writes
        for i in range(5):
            bus.publish_sync(
                HITLResolvedEvent(
                    session_id=f"sess-{i}",
                    checkpoint_id=f"cp-{i}",
                    action="reject",
                    reason=f"Always prefer local-first zero-infra option #{i}",
                )
            )

        assert len(store.list_units(tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE)) == 0
        proposals = store.list_proposals(status=ProposalStatus.PENDING)
        assert len(proposals) == 3

        # Ticket CR APPROVED writes Tier 2 ADR
        bus.publish_sync(
            BaseEvent(
                session_id="sess-cr",
                event_type=EventType.TICKET_TRANSITIONED,
                payload={
                    "ticket_id": "CR-010",
                    "to_status": "APPROVED",
                    "title": "Adopt WAL SQLite",
                    "reason": "Fits zero-infra constraint",
                },
            )
        )
        t2 = store.list_units(tier=KnowledgeTier.TIER_2_SYSTEM_REALITY)
        assert any("CR-010" in u.title for u in t2)


def test_cli_kb_end_to_end_json(tmp_path: Path) -> None:
    _seed_workspace(tmp_path)
    ws = str(tmp_path)

    # 1. sync --bootstrap
    r_sync = RUNNER.invoke(app, ["kb", "sync", "--workspace", ws, "--bootstrap", "--json"])
    assert r_sync.exit_code == 0, r_sync.stdout
    sync_data = json.loads(r_sync.stdout)
    assert sync_data["ok"] is True
    # cũ -> mới (task 10.3): cũ added >= 5 gồm 2 Tier 1; mới added >= 3, Tier 1 chỉ có sau `kb accept`.
    assert sync_data["report"]["added"] >= 3
    assert sync_data["report"]["proposals_pending"] == 2

    # 2. add-decision (A2 vs A1)
    r_adr = RUNNER.invoke(
        app,
        [
            "kb",
            "add-decision",
            "--workspace",
            ws,
            "--title",
            "KB Storage Choice",
            "--problem",
            "Select KB storage engine",
            "--chosen",
            "SQLite WAL + FTS5",
            "--rejected",
            "Milvus + Postgres (too heavy)",
            "--revisit-when",
            "KB exceeds 100k chunks",
            "--json",
        ],
    )
    assert r_adr.exit_code == 0, r_adr.stdout
    assert json.loads(r_adr.stdout)["ok"] is True

    # 3. add-ref (Tier 4 external)
    r_ref = RUNNER.invoke(
        app,
        [
            "kb",
            "add-ref",
            "--workspace",
            ws,
            "--title",
            "External Vector DB Benchmark",
            "--content",
            "Cloud vector DBs scale to billions of embeddings.",
            "--source",
            "https://example.com/vector-bench",
            "--json",
        ],
    )
    assert r_ref.exit_code == 0, r_ref.stdout
    assert json.loads(r_ref.stdout)["ok"] is True

    # 4. search
    r_search0 = RUNNER.invoke(app, ["kb", "search", "SQLite WAL", "--workspace", ws, "--json"])
    assert json.loads(r_search0.stdout)["pack"]["active_principles"] == []
    r_inbox = RUNNER.invoke(app, ["kb", "inbox", "--workspace", ws, "--json"])
    for prop in json.loads(r_inbox.stdout)["proposals"]:
        r_acc = RUNNER.invoke(app, ["kb", "accept", prop["proposal_id"], "--workspace", ws, "--json"])
        assert r_acc.exit_code == 0, r_acc.stdout
    r_search = RUNNER.invoke(app, ["kb", "search", "SQLite WAL", "--workspace", ws, "--json"])
    assert r_search.exit_code == 0, r_search.stdout
    pack = json.loads(r_search.stdout)["pack"]
    assert len(pack["active_principles"]) == 2
    assert any(h["chosen"] == "SQLite WAL + FTS5" for h in pack["system_reality"])
    assert pack["external_references"]["untrusted_reference"] is True

    # 5. status & compact
    r_status = RUNNER.invoke(app, ["kb", "status", "--workspace", ws, "--json"])
    assert r_status.exit_code == 0, r_status.stdout
    assert json.loads(r_status.stdout)["status"]["total_active"] >= 7

    r_compact = RUNNER.invoke(app, ["kb", "compact", "--workspace", ws, "--json"])
    assert r_compact.exit_code == 0, r_compact.stdout
    compact_data = json.loads(r_compact.stdout)
    assert compact_data["ok"] is True
    assert Path(compact_data["report"]["backup_path"]).exists()


# ---------------------------------------------------------------------------
# Negative & Adversarial Tests (Anti-Green-Bar-Illusion Q-06)
# ---------------------------------------------------------------------------


def test_adversarial_phase_completed_self_evaluated_blocked(tmp_path: Path) -> None:
    bus = EventBus()
    with SQLiteKBStore(tmp_path / ".luna" / "kb" / "kb.sqlite") as store:
        worker = KBWorker(tmp_path, store, event_bus=bus)
        worker.attach(bus)

        bus.publish_sync(
            BaseEvent(
                session_id="s-self",
                event_type=EventType.PHASE_COMPLETED,
                payload={"phase": "b0_intake", "trust_level": "self_evaluated", "summary": "Should be blocked"},
            )
        )
        assert store.status().total_active == 0

        # Verified phase IS allowed
        bus.publish_sync(
            BaseEvent(
                session_id="s-blind",
                event_type=EventType.PHASE_COMPLETED,
                payload={"phase": "b0_intake", "trust_level": "blind_reviewed", "summary": "Verified intake summary"},
            )
        )
        assert store.status().total_active == 1


def test_adversarial_dlp_redacts_secret_in_synced_doc_and_batch_limit(tmp_path: Path) -> None:
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    secret = "sk-live-secret1234567890abcdefghij"
    for i in range(4):
        (docs_dir / f"doc_{i}.md").write_text(f"## Sec {i}\nLeaked key {secret} in file {i}.\n", encoding="utf-8")

    with SQLiteKBStore(tmp_path / ".luna" / "kb" / "kb.sqlite") as store:
        worker = KBWorker(tmp_path, store, max_files_per_sync=2)
        rep = worker.sync(bootstrap=False)
        assert rep.files_scanned == 2
        assert any("BATCH_LIMIT_REACHED" in w for w in rep.warnings)
        assert rep.redacted_count >= 2

        for unit in store.list_units(status=None, active_only=False):
            assert secret not in unit.content


def test_adversarial_path_escape_blocked(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside_secret.md"
    with pytest.raises(ValueError, match="PATH_ESCAPE_BLOCKED"):
        _confine_path(tmp_path, outside)
