"""SQLite WAL + Contextual BM25 FTS5 implementation of BaseKBStore (CR-003).

Zero-infrastructure, local-first, bi-temporal Knowledge Base storage.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from luna.core.errors import (
    InvalidTargetTierError,
    KBDatabaseCorruptError,
    ProposalAlreadyResolvedError,
    ProposalNotFoundError,
    Tier1CapExceededError,
)
from luna.core.kb.models import (
    MAX_ACTIVE_TIER1_PRINCIPLES,
    CompactReport,
    KBProposal,
    KBStatusReport,
    KBWriteResult,
    KnowledgeDocType,
    KnowledgeStatus,
    KnowledgeTier,
    KnowledgeTrustLevel,
    KnowledgeUnit,
    ProposalStatus,
    WriteDecision,
    validate_tier_trust_invariant,
)
from luna.core.kb.ports import BaseKBStore
from luna.core.security.dlp import ZeroTrustDLP

_MAX_BACKUPS = 5

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS kb_units (
    id TEXT PRIMARY KEY,
    tier INTEGER NOT NULL CHECK(tier IN (1, 2, 3, 4)),
    doc_type TEXT NOT NULL,
    trust_level TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    title TEXT NOT NULL,
    domain TEXT NOT NULL DEFAULT 'general',
    problem TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    tags_json TEXT NOT NULL DEFAULT '[]',
    synonyms_json TEXT NOT NULL DEFAULT '[]',
    chosen TEXT NOT NULL DEFAULT '',
    rejected_alternatives_json TEXT NOT NULL DEFAULT '[]',
    revisit_when TEXT NOT NULL DEFAULT '',
    source_uri TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    linked_paths_json TEXT NOT NULL DEFAULT '[]',
    linked_hash TEXT NOT NULL DEFAULT '',
    valid_from TEXT NOT NULL,
    valid_to TEXT DEFAULT NULL,
    superseded_by TEXT DEFAULT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT DEFAULT NULL,
    contextual_text TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kb_units_active ON kb_units(tier, status, valid_to);
CREATE INDEX IF NOT EXISTS idx_kb_units_source ON kb_units(source_uri, doc_type, valid_to);
CREATE INDEX IF NOT EXISTS idx_kb_units_domain ON kb_units(domain, valid_to);

CREATE VIRTUAL TABLE IF NOT EXISTS kb_units_fts USING fts5(
    unit_id UNINDEXED,
    contextual_text,
    tokenize='unicode61'
);

CREATE TABLE IF NOT EXISTS kb_inbox (
    proposal_id TEXT PRIMARY KEY,
    proposed_tier INTEGER NOT NULL CHECK(proposed_tier IN (1, 2, 3, 4)),
    doc_type TEXT NOT NULL,
    title TEXT NOT NULL,
    domain TEXT NOT NULL DEFAULT 'general',
    problem TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    rationale TEXT NOT NULL DEFAULT '',
    source_event TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    dedup_hash TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    resolved_at TEXT DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS kb_audit_log (
    log_id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL,
    unit_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}'
);
"""


def _dt_to_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def _iso_to_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


class SQLiteKBStore(BaseKBStore):
    """Local-first SQLite WAL + FTS5 Contextual BM25 store with bi-temporal governance."""

    def __init__(
        self,
        db_path: Path | str,
        *,
        dlp: ZeroTrustDLP | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.dlp = dlp or ZeroTrustDLP()
        self._conn = self._open_and_verify()

    def _open_and_verify(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=5.0,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            check_row = conn.execute("PRAGMA quick_check").fetchone()
            if not check_row or str(check_row[0]).lower() != "ok":
                conn.close()
                raise KBDatabaseCorruptError(f"KB_DB_CORRUPT: SQLite quick_check failed for {self.db_path}")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(_SCHEMA_SQL)
            conn.commit()
            return conn
        except sqlite3.DatabaseError as exc:
            if conn is not None:
                conn.close()  # BL-22: a file that is not a database left the connection open until GC
            raise KBDatabaseCorruptError(f"KB_DB_CORRUPT: Failed to open SQLite KB at {self.db_path}: {exc}") from exc

    def __enter__(self) -> SQLiteKBStore:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        if getattr(self, "_conn", None) is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None  # type: ignore[assignment]  # None marks a closed store; _require_conn guards it

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("KB_DB_CLOSED: SQLiteKBStore connection has been closed.")
        return self._conn

    def _sanitize_unit(self, unit: KnowledgeUnit) -> tuple[KnowledgeUnit, int]:
        total_redacted = 0

        def _clean(text: str) -> str:
            nonlocal total_redacted
            if not text:
                return ""
            res = self.dlp.sanitize(text)
            total_redacted += res.redacted_count
            return res.clean_text

        cleaned = unit.model_copy(
            update={
                "title": _clean(unit.title),
                "problem": _clean(unit.problem),
                "content": _clean(unit.content),
                "chosen": _clean(unit.chosen),
                "rejected_alternatives": [_clean(item) for item in unit.rejected_alternatives],
                "revisit_when": _clean(unit.revisit_when),
                "tags": [_clean(t) for t in unit.tags],
                "synonyms": [_clean(s) for s in unit.synonyms],
            }
        )
        cleaned.content_hash = cleaned.compute_content_hash()
        return cleaned, total_redacted

    @staticmethod
    def _row_to_unit(row: sqlite3.Row) -> KnowledgeUnit:
        return KnowledgeUnit(
            id=row["id"],
            tier=KnowledgeTier(int(row["tier"])),
            doc_type=KnowledgeDocType(row["doc_type"]),
            trust_level=KnowledgeTrustLevel(row["trust_level"]),
            status=KnowledgeStatus(row["status"]),
            title=row["title"],
            domain=row["domain"],
            problem=row["problem"],
            content=row["content"],
            tags=json.loads(row["tags_json"] or "[]"),
            synonyms=json.loads(row["synonyms_json"] or "[]"),
            chosen=row["chosen"],
            rejected_alternatives=json.loads(row["rejected_alternatives_json"] or "[]"),
            revisit_when=row["revisit_when"],
            source_uri=row["source_uri"],
            content_hash=row["content_hash"],
            linked_paths=json.loads(row["linked_paths_json"] or "[]"),
            linked_hash=row["linked_hash"],
            valid_from=_iso_to_dt(row["valid_from"]) or datetime.now(UTC),
            valid_to=_iso_to_dt(row["valid_to"]),
            superseded_by=row["superseded_by"],
            created_at=_iso_to_dt(row["created_at"]) or datetime.now(UTC),
            updated_at=_iso_to_dt(row["updated_at"]) or datetime.now(UTC),
            expires_at=_iso_to_dt(row["expires_at"]),
        )

    @staticmethod
    def _row_to_proposal(row: sqlite3.Row) -> KBProposal:
        return KBProposal(
            proposal_id=row["proposal_id"],
            proposed_tier=KnowledgeTier(int(row["proposed_tier"])),
            doc_type=KnowledgeDocType(row["doc_type"]),
            title=row["title"],
            domain=row["domain"],
            problem=row["problem"],
            content=row["content"],
            rationale=row["rationale"],
            source_event=row["source_event"],
            source_ref=row["source_ref"],
            dedup_hash=row["dedup_hash"],
            status=ProposalStatus(row["status"]),
            created_at=_iso_to_dt(row["created_at"]) or datetime.now(UTC),
            resolved_at=_iso_to_dt(row["resolved_at"]),
        )

    def _log_audit(
        self,
        conn: sqlite3.Connection,
        *,
        action: str,
        unit_id: str,
        actor: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO kb_audit_log (log_id, timestamp, action, unit_id, actor, details_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                f"log-{uuid4().hex[:12]}",
                _dt_to_iso(datetime.now(UTC)),
                action,
                unit_id,
                actor,
                json.dumps(details or {}, ensure_ascii=False),
            ),
        )

    def _find_existing_active(self, conn: sqlite3.Connection, unit: KnowledgeUnit) -> KnowledgeUnit | None:
        # 1. Exact ID match if still active/stale
        row = conn.execute(
            "SELECT * FROM kb_units WHERE id = ? AND valid_to IS NULL",
            (unit.id,),
        ).fetchone()
        if row:
            return self._row_to_unit(row)

        # 2. Match by (source_uri, doc_type, title) for active/stale records
        row = conn.execute(
            """
            SELECT * FROM kb_units
            WHERE source_uri = ? AND doc_type = ? AND lower(title) = lower(?) AND valid_to IS NULL
            ORDER BY updated_at DESC LIMIT 1
            """,
            (unit.source_uri, unit.doc_type.value, unit.title),
        ).fetchone()
        if row:
            return self._row_to_unit(row)

        # 3. For ADR / Principles, also match by (doc_type, lower(title)) across sources
        if unit.doc_type in {KnowledgeDocType.DECISION_ADR, KnowledgeDocType.PRINCIPLE}:
            row = conn.execute(
                """
                SELECT * FROM kb_units
                WHERE doc_type = ? AND lower(title) = lower(?) AND valid_to IS NULL
                ORDER BY updated_at DESC LIMIT 1
                """,
                (unit.doc_type.value, unit.title),
            ).fetchone()
            if row:
                return self._row_to_unit(row)

        return None

    def _count_active_tier1(self, conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "SELECT COUNT(*) FROM kb_units WHERE tier = 1 AND status = 'active' AND valid_to IS NULL"
        ).fetchone()
        return int(row[0]) if row else 0

    def _insert_unit_row(self, conn: sqlite3.Connection, unit: KnowledgeUnit) -> None:
        contextual = unit.build_contextual_text()
        conn.execute(
            """
            INSERT INTO kb_units (
                id, tier, doc_type, trust_level, status,
                title, domain, problem, content,
                tags_json, synonyms_json, chosen, rejected_alternatives_json, revisit_when,
                source_uri, content_hash, linked_paths_json, linked_hash,
                valid_from, valid_to, superseded_by, created_at, updated_at, expires_at,
                contextual_text
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                unit.id,
                int(unit.tier),
                unit.doc_type.value,
                unit.trust_level.value,
                unit.status.value,
                unit.title,
                unit.domain,
                unit.problem,
                unit.content,
                json.dumps(unit.tags, ensure_ascii=False),
                json.dumps(unit.synonyms, ensure_ascii=False),
                unit.chosen,
                json.dumps(unit.rejected_alternatives, ensure_ascii=False),
                unit.revisit_when,
                unit.source_uri,
                unit.content_hash,
                json.dumps(unit.linked_paths, ensure_ascii=False),
                unit.linked_hash,
                _dt_to_iso(unit.valid_from),
                _dt_to_iso(unit.valid_to),
                unit.superseded_by,
                _dt_to_iso(unit.created_at),
                _dt_to_iso(unit.updated_at),
                _dt_to_iso(unit.expires_at),
                contextual,
            ),
        )
        conn.execute(
            "INSERT INTO kb_units_fts (unit_id, contextual_text) VALUES (?, ?)",
            (unit.id, contextual),
        )

    def upsert_unit(
        self,
        unit: KnowledgeUnit,
        *,
        actor: str = "worker",
        supersede_on_conflict: bool = False,
    ) -> KBWriteResult:
        validate_tier_trust_invariant(unit.tier, unit.trust_level, actor=actor)
        clean_unit, redacted_count = self._sanitize_unit(unit)
        conn = self._require_conn()
        now = datetime.now(UTC)

        with conn:
            existing = self._find_existing_active(conn, clean_unit)
            if existing is not None:
                validate_tier_trust_invariant(
                    clean_unit.tier,
                    clean_unit.trust_level,
                    previous_tier=existing.tier,
                    previous_trust=existing.trust_level,
                    actor=actor,
                )

                if (
                    existing.content_hash == clean_unit.content_hash
                    and existing.status == KnowledgeStatus.ACTIVE
                    and existing.linked_hash == clean_unit.linked_hash
                ):
                    return KBWriteResult(
                        decision=WriteDecision.NOOP,
                        unit=existing,
                        redacted_count=redacted_count,
                    )

                should_supersede = supersede_on_conflict or clean_unit.doc_type in {
                    KnowledgeDocType.DECISION_ADR,
                    KnowledgeDocType.PRINCIPLE,
                }
                if should_supersede:
                    new_id = clean_unit.id if clean_unit.id != existing.id else f"kb-{uuid4().hex[:12]}"
                    replacement = clean_unit.model_copy(
                        update={
                            "id": new_id,
                            "status": KnowledgeStatus.ACTIVE,
                            "valid_from": now,
                            "valid_to": None,
                            "superseded_by": None,
                            "created_at": now,
                            "updated_at": now,
                        }
                    )
                    conn.execute(
                        """
                        UPDATE kb_units
                        SET status = ?, valid_to = ?, superseded_by = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            KnowledgeStatus.SUPERSEDED.value,
                            _dt_to_iso(now),
                            replacement.id,
                            _dt_to_iso(now),
                            existing.id,
                        ),
                    )
                    conn.execute("DELETE FROM kb_units_fts WHERE unit_id = ?", (existing.id,))
                    self._insert_unit_row(conn, replacement)
                    self._log_audit(
                        conn,
                        action="SUPERSEDE",
                        unit_id=replacement.id,
                        actor=actor,
                        details={"superseded_unit_id": existing.id, "redacted_count": redacted_count},
                    )
                    return KBWriteResult(
                        decision=WriteDecision.SUPERSEDE,
                        unit=replacement,
                        superseded_unit_id=existing.id,
                        redacted_count=redacted_count,
                    )

                # In-place UPDATE for docs / system facts / external refs
                updated = clean_unit.model_copy(
                    update={
                        "id": existing.id,
                        "status": KnowledgeStatus.ACTIVE,
                        "valid_from": existing.valid_from,
                        "valid_to": None,
                        "created_at": existing.created_at,
                        "updated_at": now,
                    }
                )
                contextual = updated.build_contextual_text()
                conn.execute(
                    """
                    UPDATE kb_units SET
                        tier = ?, doc_type = ?, trust_level = ?, status = ?,
                        title = ?, domain = ?, problem = ?, content = ?,
                        tags_json = ?, synonyms_json = ?, chosen = ?,
                        rejected_alternatives_json = ?, revisit_when = ?,
                        source_uri = ?, content_hash = ?, linked_paths_json = ?,
                        linked_hash = ?, updated_at = ?, expires_at = ?, contextual_text = ?
                    WHERE id = ?
                    """,
                    (
                        int(updated.tier),
                        updated.doc_type.value,
                        updated.trust_level.value,
                        updated.status.value,
                        updated.title,
                        updated.domain,
                        updated.problem,
                        updated.content,
                        json.dumps(updated.tags, ensure_ascii=False),
                        json.dumps(updated.synonyms, ensure_ascii=False),
                        updated.chosen,
                        json.dumps(updated.rejected_alternatives, ensure_ascii=False),
                        updated.revisit_when,
                        updated.source_uri,
                        updated.content_hash,
                        json.dumps(updated.linked_paths, ensure_ascii=False),
                        updated.linked_hash,
                        _dt_to_iso(updated.updated_at),
                        _dt_to_iso(updated.expires_at),
                        contextual,
                        updated.id,
                    ),
                )
                conn.execute("DELETE FROM kb_units_fts WHERE unit_id = ?", (updated.id,))
                conn.execute(
                    "INSERT INTO kb_units_fts (unit_id, contextual_text) VALUES (?, ?)",
                    (updated.id, contextual),
                )
                self._log_audit(
                    conn,
                    action="UPDATE",
                    unit_id=updated.id,
                    actor=actor,
                    details={"redacted_count": redacted_count},
                )
                return KBWriteResult(
                    decision=WriteDecision.UPDATE,
                    unit=updated,
                    redacted_count=redacted_count,
                )

            # Brand-new ADD
            if clean_unit.tier == KnowledgeTier.TIER_1_OWNER_PRINCIPLE:
                active_t1 = self._count_active_tier1(conn)
                if active_t1 >= MAX_ACTIVE_TIER1_PRINCIPLES:
                    raise Tier1CapExceededError(
                        f"TIER1_CAP_EXCEEDED: Active Tier 1 Owner Principles limit "
                        f"({MAX_ACTIVE_TIER1_PRINCIPLES}) reached. Supersede an existing principle first."
                    )

            self._insert_unit_row(conn, clean_unit)
            self._log_audit(
                conn,
                action="ADD",
                unit_id=clean_unit.id,
                actor=actor,
                details={"tier": int(clean_unit.tier), "redacted_count": redacted_count},
            )
            return KBWriteResult(
                decision=WriteDecision.ADD,
                unit=clean_unit,
                redacted_count=redacted_count,
            )

    def get_unit(self, unit_id: str) -> KnowledgeUnit | None:
        conn = self._require_conn()
        row = conn.execute("SELECT * FROM kb_units WHERE id = ?", (unit_id,)).fetchone()
        return self._row_to_unit(row) if row else None

    def list_units(
        self,
        *,
        tier: KnowledgeTier | None = None,
        domain: str | None = None,
        status: KnowledgeStatus | None = KnowledgeStatus.ACTIVE,
        active_only: bool = True,
        limit: int = 100,
    ) -> list[KnowledgeUnit]:
        conn = self._require_conn()
        tier_val = int(tier) if tier is not None else None
        domain_val = domain.strip() if domain else None
        status_val = status.value if status is not None else None
        rows = conn.execute(
            """
            SELECT * FROM kb_units
            WHERE (? = 0 OR valid_to IS NULL)
              AND (? IS NULL OR tier = ?)
              AND (? IS NULL OR lower(domain) = lower(?))
              AND (? IS NULL OR status = ?)
            ORDER BY tier ASC, updated_at DESC
            LIMIT ?
            """,
            (
                1 if active_only else 0,
                tier_val,
                tier_val,
                domain_val,
                domain_val,
                status_val,
                status_val,
                max(1, min(500, limit)),
            ),
        ).fetchall()
        return [self._row_to_unit(r) for r in rows]

    def search_fts(
        self,
        fts_query: str,
        *,
        tiers: list[int] | None = None,
        domain: str | None = None,
        include_stale: bool = False,
        limit: int = 25,
    ) -> list[tuple[KnowledgeUnit, float]]:
        if not fts_query.strip():
            return []
        conn = self._require_conn()
        valid_tiers = [int(t) for t in (tiers or [1, 2, 3, 4]) if int(t) in (1, 2, 3, 4)]
        if not valid_tiers:
            valid_tiers = [1, 2, 3, 4]
        while len(valid_tiers) < 4:
            valid_tiers.append(valid_tiers[0])
        domain_val = domain.strip() if domain else None
        inc_flag = 1 if include_stale else 0
        rows = conn.execute(
            """
            SELECT u.*, bm25(kb_units_fts) AS raw_bm25
            FROM kb_units_fts
            JOIN kb_units u ON u.id = kb_units_fts.unit_id
            WHERE kb_units_fts MATCH ?
              AND u.valid_to IS NULL
              AND ((? = 1 AND u.status IN ('active', 'stale')) OR (? = 0 AND u.status = 'active'))
              AND (? IS NULL OR lower(u.domain) = lower(?))
              AND u.tier IN (?, ?, ?, ?)
            ORDER BY raw_bm25 ASC
            LIMIT ?
            """,
            (
                fts_query,
                inc_flag,
                inc_flag,
                domain_val,
                domain_val,
                valid_tiers[0],
                valid_tiers[1],
                valid_tiers[2],
                valid_tiers[3],
                max(1, min(100, limit)),
            ),
        ).fetchall()
        return [(self._row_to_unit(row), float(row["raw_bm25"])) for row in rows]

    def mark_stale(self, unit_id: str, *, reason: str = "", actor: str = "worker") -> bool:
        conn = self._require_conn()
        now = _dt_to_iso(datetime.now(UTC))
        with conn:
            cur = conn.execute(
                """
                UPDATE kb_units
                SET status = ?, updated_at = ?
                WHERE id = ? AND valid_to IS NULL AND status = 'active'
                """,
                (KnowledgeStatus.STALE.value, now, unit_id),
            )
            if cur.rowcount > 0:
                self._log_audit(
                    conn,
                    action="MARK_STALE",
                    unit_id=unit_id,
                    actor=actor,
                    details={"reason": self.dlp.sanitize(reason).clean_text},
                )
                return True
        return False

    def create_proposal(self, proposal: KBProposal) -> tuple[KBProposal, bool]:
        conn = self._require_conn()
        clean = proposal.model_copy(
            update={
                "title": self.dlp.sanitize(proposal.title).clean_text,
                "problem": self.dlp.sanitize(proposal.problem).clean_text,
                "content": self.dlp.sanitize(proposal.content).clean_text,
                "rationale": self.dlp.sanitize(proposal.rationale).clean_text,
            }
        )
        with conn:
            existing = conn.execute(
                "SELECT * FROM kb_inbox WHERE dedup_hash = ?",
                (clean.dedup_hash,),
            ).fetchone()
            if existing:
                return self._row_to_proposal(existing), False

            conn.execute(
                """
                INSERT INTO kb_inbox (
                    proposal_id, proposed_tier, doc_type, title, domain, problem,
                    content, rationale, source_event, source_ref, dedup_hash,
                    status, created_at, resolved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean.proposal_id,
                    int(clean.proposed_tier),
                    clean.doc_type.value,
                    clean.title,
                    clean.domain,
                    clean.problem,
                    clean.content,
                    clean.rationale,
                    clean.source_event,
                    clean.source_ref,
                    clean.dedup_hash,
                    clean.status.value,
                    _dt_to_iso(clean.created_at),
                    _dt_to_iso(clean.resolved_at),
                ),
            )
            self._log_audit(
                conn,
                action="PROPOSAL_CREATED",
                unit_id=clean.proposal_id,
                actor="worker",
                details={"source_event": clean.source_event, "source_ref": clean.source_ref},
            )
            return clean, True

    def list_proposals(
        self,
        *,
        status: ProposalStatus = ProposalStatus.PENDING,
        limit: int = 20,
    ) -> list[KBProposal]:
        conn = self._require_conn()
        rows = conn.execute(
            "SELECT * FROM kb_inbox WHERE status = ? ORDER BY created_at DESC LIMIT ?",
            (status.value, max(1, min(100, limit))),
        ).fetchall()
        return [self._row_to_proposal(r) for r in rows]

    def resolve_proposal(
        self,
        proposal_id: str,
        *,
        accept: bool,
        target_tier: KnowledgeTier = KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
        actor: str = "human",
        reason: str = "",
    ) -> tuple[KBProposal, KBWriteResult | None]:
        conn = self._require_conn()
        row = conn.execute(
            "SELECT * FROM kb_inbox WHERE proposal_id = ?",
            (proposal_id,),
        ).fetchone()
        if not row:
            raise ProposalNotFoundError(f"PROPOSAL_NOT_FOUND: Proposal '{proposal_id}' does not exist.")
        prop = self._row_to_proposal(row)
        if prop.status != ProposalStatus.PENDING:
            raise ProposalAlreadyResolvedError(f"PROPOSAL_ALREADY_RESOLVED: Proposal '{proposal_id}' is '{prop.status.value}'.")

        now = datetime.now(UTC)
        if not accept:
            with conn:
                conn.execute(
                    "UPDATE kb_inbox SET status = ?, resolved_at = ? WHERE proposal_id = ?",
                    (ProposalStatus.DISMISSED.value, _dt_to_iso(now), proposal_id),
                )
                self._log_audit(
                    conn,
                    action="PROPOSAL_DISMISSED",
                    unit_id=proposal_id,
                    actor=actor,
                    details={"reason": self.dlp.sanitize(reason).clean_text},
                )
            return prop.model_copy(update={"status": ProposalStatus.DISMISSED, "resolved_at": now}), None

        # Accepting promotes into human_approved unit (Tier 1 or Tier 2)
        if target_tier not in {KnowledgeTier.TIER_1_OWNER_PRINCIPLE, KnowledgeTier.TIER_2_SYSTEM_REALITY}:
            raise InvalidTargetTierError("INVALID_TARGET_TIER: Accepted proposals must target Tier 1 or Tier 2.")

        new_unit = KnowledgeUnit(
            tier=target_tier,
            doc_type=KnowledgeDocType.PRINCIPLE
            if target_tier == KnowledgeTier.TIER_1_OWNER_PRINCIPLE
            else prop.doc_type,
            trust_level=KnowledgeTrustLevel.HUMAN_APPROVED,
            title=prop.title,
            domain=prop.domain,
            problem=prop.problem,
            content=prop.content,
            source_uri=f"inbox:{prop.proposal_id}:{prop.source_ref}",
        )
        write_res = self.upsert_unit(new_unit, actor=actor, supersede_on_conflict=True)
        with conn:
            conn.execute(
                "UPDATE kb_inbox SET status = ?, resolved_at = ? WHERE proposal_id = ?",
                (ProposalStatus.ACCEPTED.value, _dt_to_iso(now), proposal_id),
            )
            self._log_audit(
                conn,
                action="PROPOSAL_ACCEPTED",
                unit_id=write_res.unit.id,
                actor=actor,
                details={"proposal_id": proposal_id, "tier": int(target_tier)},
            )
        return prop.model_copy(update={"status": ProposalStatus.ACCEPTED, "resolved_at": now}), write_res

    def compact(self, *, now: datetime | None = None) -> CompactReport:
        conn = self._require_conn()
        current = now or datetime.now(UTC)
        backups_dir = self.db_path.parent / "backups"
        backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = current.astimezone(UTC).strftime("%Y%m%d-%H%M%S-%f")
        backup_path = backups_dir / f"kb-{stamp}.sqlite"

        # Online WAL-safe backup snapshot before compaction
        dst = sqlite3.connect(str(backup_path))
        try:
            conn.backup(dst)
        finally:
            dst.close()

        # Prune older backups beyond _MAX_BACKUPS
        existing_backups = sorted(backups_dir.glob("kb-*.sqlite"))
        for old_bk in existing_backups[:-_MAX_BACKUPS]:
            old_bk.unlink(missing_ok=True)

        now_iso = _dt_to_iso(current)
        with conn:
            expired_rows = conn.execute(
                """
                SELECT id FROM kb_units
                WHERE tier = 3 AND valid_to IS NULL
                  AND expires_at IS NOT NULL AND expires_at <= ?
                """,
                (now_iso,),
            ).fetchall()
            archived_count = 0
            for r in expired_rows:
                uid = r["id"]
                conn.execute(
                    "UPDATE kb_units SET status = ?, valid_to = ?, updated_at = ? WHERE id = ?",
                    (KnowledgeStatus.ARCHIVED.value, now_iso, now_iso, uid),
                )
                conn.execute("DELETE FROM kb_units_fts WHERE unit_id = ?", (uid,))
                archived_count += 1

            conn.execute("INSERT INTO kb_units_fts(kb_units_fts) VALUES('optimize')")
            conn.execute("PRAGMA optimize")
            self._log_audit(
                conn,
                action="COMPACT",
                unit_id="kb",
                actor="worker",
                details={"archived_expired_tier3": archived_count, "backup_path": str(backup_path)},
            )

        return CompactReport(
            backup_path=str(backup_path),
            archived_expired_tier3=archived_count,
            optimized_fts=True,
        )

    def status(self) -> KBStatusReport:
        conn = self._require_conn()
        tier_rows = conn.execute(
            "SELECT tier, COUNT(*) AS cnt FROM kb_units WHERE valid_to IS NULL AND status = 'active' GROUP BY tier"
        ).fetchall()
        by_tier = {f"tier_{int(r['tier'])}": int(r["cnt"]) for r in tier_rows}
        total_active = sum(by_tier.values())

        def _count_status(st: str) -> int:
            r = conn.execute("SELECT COUNT(*) FROM kb_units WHERE status = ?", (st,)).fetchone()
            return int(r[0]) if r else 0

        pending_row = conn.execute(
            "SELECT COUNT(*) FROM kb_inbox WHERE status = 'pending'"
        ).fetchone()
        jm_row = conn.execute("PRAGMA journal_mode").fetchone()

        return KBStatusReport(
            db_path=str(self.db_path),
            total_active=total_active,
            by_tier=by_tier,
            stale_count=_count_status(KnowledgeStatus.STALE.value),
            superseded_count=_count_status(KnowledgeStatus.SUPERSEDED.value),
            archived_count=_count_status(KnowledgeStatus.ARCHIVED.value),
            pending_proposals=int(pending_row[0]) if pending_row else 0,
            journal_mode=str(jm_row[0]) if jm_row else "",
        )
