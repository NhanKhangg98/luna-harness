"""Headless data models and deterministic invariants for Luna KB Layer (CR-003).

Addresses Pain Points:
- C-01: Context Rot (bounded unit size + token budget packing).
- C-02: Cross-session Learning Gap (persistent 4-Tier System Judgment KB).
- C-06 / C-08: Drift & Stale Retrieval (bi-temporal validity + linked file hash).
- C-07: Memory Poisoning (hard Trust Level locks; Tier 3 inferred cannot auto-promote).
- S-01 / S-05: Untrusted External Tagging & DLP sanitization.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from enum import Enum, IntEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

from luna.core.errors import TrustPromotionBlockedError

MAX_UNIT_CONTENT_CHARS = 4000
MAX_ACTIVE_TIER1_PRINCIPLES = 30
DEFAULT_TIER3_TTL_DAYS = 30

AUTHORITY_WEIGHTS: dict[int, float] = {
    1: 2.00,  # Tier 1: Owner Taste & Decision Principles
    2: 1.50,  # Tier 2: System Reality (Codebase AST, Docs, ADR/CR/BUG)
    3: 0.85,  # Tier 3: Synthesized / Inferred Reasoning
    4: 0.60,  # Tier 4: External Reference (Untrusted)
}


class KnowledgeTier(IntEnum):
    """4-Tier Authority Hierarchy for System Judgment KB."""

    TIER_1_OWNER_PRINCIPLE = 1
    TIER_2_SYSTEM_REALITY = 2
    TIER_3_INFERRED = 3
    TIER_4_EXTERNAL_REF = 4


class KnowledgeTrustLevel(str, Enum):
    """Provenance trust level — enforced deterministically in Python."""

    HUMAN_APPROVED = "human_approved"
    VERIFIED_EVIDENCE = "verified_evidence"
    INFERRED = "inferred"
    EXTERNAL = "external"


class KnowledgeDocType(str, Enum):
    """Canonical types of Knowledge Units."""

    PRINCIPLE = "principle"
    DECISION_ADR = "decision_adr"
    SYSTEM_FACT = "system_fact"
    DOC = "doc"
    BUG_LESSON = "bug_lesson"
    INFERRED_NOTE = "inferred_note"
    EXTERNAL_REF = "external_ref"


class KnowledgeStatus(str, Enum):
    """Lifecycle status for bi-temporal knowledge governance."""

    ACTIVE = "active"
    STALE = "stale"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"


class WriteDecision(str, Enum):
    """Search-before-Write state machine outcomes (anti-bloat)."""

    ADD = "ADD"
    UPDATE = "UPDATE"
    SUPERSEDE = "SUPERSEDE"
    NOOP = "NOOP"


class ProposalStatus(str, Enum):
    """Lifecycle status for passive KB inbox proposals."""

    PENDING = "pending"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"


def validate_tier_trust_invariant(
    tier: KnowledgeTier,
    trust_level: KnowledgeTrustLevel,
    *,
    previous_tier: KnowledgeTier | None = None,
    previous_trust: KnowledgeTrustLevel | None = None,
    actor: str = "worker",
) -> None:
    """Enforces hard trust-level invariants against Memory Poisoning (C-07).

    Raises TrustPromotionBlockedError (a ValueError, code TRUST_PROMOTION_BLOCKED) on any violation.
    """
    is_human_actor = actor.strip().lower() in {"human", "owner", "lead", "user"}

    if tier == KnowledgeTier.TIER_1_OWNER_PRINCIPLE and trust_level != KnowledgeTrustLevel.HUMAN_APPROVED:
        raise TrustPromotionBlockedError(
            "TRUST_PROMOTION_BLOCKED: Tier 1 (Owner Principle) requires trust_level='human_approved'."
        )

    if tier == KnowledgeTier.TIER_2_SYSTEM_REALITY and trust_level not in {
        KnowledgeTrustLevel.HUMAN_APPROVED,
        KnowledgeTrustLevel.VERIFIED_EVIDENCE,
    }:
        raise TrustPromotionBlockedError(
            "TRUST_PROMOTION_BLOCKED: Tier 2 (System Reality) requires 'human_approved' or 'verified_evidence'."
        )

    if tier == KnowledgeTier.TIER_3_INFERRED and trust_level != KnowledgeTrustLevel.INFERRED:
        raise TrustPromotionBlockedError(
            "TRUST_PROMOTION_BLOCKED: Tier 3 (Inferred) must have trust_level='inferred'."
        )

    if tier == KnowledgeTier.TIER_4_EXTERNAL_REF and trust_level != KnowledgeTrustLevel.EXTERNAL:
        raise TrustPromotionBlockedError(
            "TRUST_PROMOTION_BLOCKED: Tier 4 (External Ref) must have trust_level='external'."
        )

    # Prevent automated/AI promotion from Tier 3 (inferred) or Tier 4 (external) into Tier 1/2
    if previous_tier in {KnowledgeTier.TIER_3_INFERRED, KnowledgeTier.TIER_4_EXTERNAL_REF} and tier in {
        KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
        KnowledgeTier.TIER_2_SYSTEM_REALITY,
    }:
        if not is_human_actor:
            raise TrustPromotionBlockedError(
                "TRUST_PROMOTION_BLOCKED: Non-human actor cannot promote Tier 3/4 knowledge into Tier 1/2."
            )

    if previous_trust == KnowledgeTrustLevel.INFERRED and trust_level in {
        KnowledgeTrustLevel.HUMAN_APPROVED,
        KnowledgeTrustLevel.VERIFIED_EVIDENCE,
    }:
        if not is_human_actor:
            raise TrustPromotionBlockedError(
                "TRUST_PROMOTION_BLOCKED: Inferred knowledge cannot auto-promote without human approval."
            )


class KnowledgeUnit(BaseModel):
    """Canonical unit stored in Luna's 4-Tier System Judgment KB."""

    id: str = Field(default_factory=lambda: f"kb-{uuid4().hex[:12]}")
    tier: KnowledgeTier
    doc_type: KnowledgeDocType
    trust_level: KnowledgeTrustLevel
    status: KnowledgeStatus = KnowledgeStatus.ACTIVE

    title: str
    domain: str = "general"
    problem: str = ""
    content: str
    tags: list[str] = Field(default_factory=list)
    synonyms: list[str] = Field(default_factory=list)

    # ADR Decision Memory fields (A1 vs A2)
    chosen: str = ""
    rejected_alternatives: list[str] = Field(default_factory=list)
    revisit_when: str = ""

    # Provenance & Drift Anchors
    source_uri: str
    content_hash: str = ""
    linked_paths: list[str] = Field(default_factory=list)
    linked_hash: str = ""

    # Bi-Temporal Governance
    valid_from: datetime = Field(default_factory=lambda: datetime.now(UTC))
    valid_to: datetime | None = None
    superseded_by: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime | None = None

    @field_validator("title", "source_uri")
    @classmethod
    def _non_empty_str(cls, val: str) -> str:
        cleaned = val.strip()
        if not cleaned:
            raise ValueError("Field must not be empty.")
        return cleaned

    @field_validator("content")
    @classmethod
    def _bounded_content(cls, val: str) -> str:
        cleaned = val.strip()
        if not cleaned:
            raise ValueError("Content must not be empty.")
        if len(cleaned) > MAX_UNIT_CONTENT_CHARS:
            return cleaned[:MAX_UNIT_CONTENT_CHARS]
        return cleaned

    @model_validator(mode="after")
    def _enforce_invariants(self) -> KnowledgeUnit:
        validate_tier_trust_invariant(self.tier, self.trust_level, actor="human")
        if self.tier == KnowledgeTier.TIER_3_INFERRED and self.expires_at is None:
            self.expires_at = self.created_at + timedelta(days=DEFAULT_TIER3_TTL_DAYS)
        if not self.content_hash:
            self.content_hash = self.compute_content_hash()
        return self

    def compute_content_hash(self) -> str:
        """Deterministic SHA-256 hash over semantic payload fields."""
        canonical = "\n".join(
            [
                str(int(self.tier)),
                self.doc_type.value,
                self.title.strip(),
                self.domain.strip().lower(),
                self.problem.strip(),
                self.content.strip(),
                self.chosen.strip(),
                "|".join(sorted(x.strip() for x in self.rejected_alternatives if x.strip())),
                self.revisit_when.strip(),
                "|".join(sorted(x.strip().lower() for x in self.tags if x.strip())),
            ]
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def build_contextual_text(self) -> str:
        """Builds Anthropic-style Contextual BM25 text header + body for FTS5 indexing."""
        tags_str = ", ".join(self.tags) if self.tags else "none"
        syn_str = ", ".join(self.synonyms) if self.synonyms else "none"
        rejected_str = "; ".join(self.rejected_alternatives) if self.rejected_alternatives else ""
        header = (
            f"[Tier {int(self.tier)} | {self.doc_type.value} | Domain: {self.domain} | "
            f"Tags: {tags_str} | Problem: {self.problem or 'general'} | Synonyms: {syn_str}]"
        )
        parts = [header, self.title, self.content]
        if self.chosen:
            parts.append(f"Chosen: {self.chosen}")
        if rejected_str:
            parts.append(f"Rejected: {rejected_str}")
        if self.revisit_when:
            parts.append(f"Revisit: {self.revisit_when}")
        return "\n".join(parts)


class KBProposal(BaseModel):
    """Passive proposal queued in kb_inbox awaiting 1-click Owner approval."""

    proposal_id: str = Field(default_factory=lambda: f"prop-{uuid4().hex[:10]}")
    proposed_tier: KnowledgeTier = KnowledgeTier.TIER_1_OWNER_PRINCIPLE
    doc_type: KnowledgeDocType = KnowledgeDocType.PRINCIPLE
    title: str
    domain: str = "general"
    problem: str = ""
    content: str
    rationale: str = ""
    source_event: str
    source_ref: str
    dedup_hash: str = ""
    status: ProposalStatus = ProposalStatus.PENDING
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None

    @model_validator(mode="after")
    def _populate_dedup_hash(self) -> KBProposal:
        if not self.dedup_hash:
            canonical = f"{int(self.proposed_tier)}|{self.title.strip().lower()}|{self.content.strip().lower()}"
            self.dedup_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return self


class KBWriteResult(BaseModel):
    """Outcome of a governed Write Gate operation."""

    decision: WriteDecision
    unit: KnowledgeUnit
    superseded_unit_id: str | None = None
    redacted_count: int = 0


class KBSearchRequest(BaseModel):
    """Structured query parameters for deterministic KB retrieval."""

    query: str
    domain: str | None = None
    tiers: list[int] | None = None
    top_k: int = 8
    include_stale: bool = False
    max_tokens: int = 1800

    @field_validator("top_k")
    @classmethod
    def _clamp_top_k(cls, val: int) -> int:
        return max(1, min(10, val))

    @field_validator("max_tokens")
    @classmethod
    def _clamp_max_tokens(cls, val: int) -> int:
        return max(200, min(4000, val))


class KBSearchHit(BaseModel):
    """A single scored knowledge hit inside a Decision Context Pack."""

    id: str
    tier: int
    doc_type: str
    trust_level: str
    status: str
    title: str
    domain: str
    problem: str = ""
    snippet: str
    chosen: str = ""
    rejected_alternatives: list[str] = Field(default_factory=list)
    revisit_when: str = ""
    source_uri: str
    updated_at: str
    score: float


class KBContextPack(BaseModel):
    """4-Tier Decision Context Pack returned by CLI, MCP, and Pre-Flight Injection."""

    query: str
    active_principles: list[KBSearchHit] = Field(default_factory=list)
    system_reality: list[KBSearchHit] = Field(default_factory=list)
    inferred_notes: list[KBSearchHit] = Field(default_factory=list)
    external_references: dict[str, Any] = Field(
        default_factory=lambda: {"untrusted_reference": True, "items": []}
    )
    revisit_alerts: list[dict[str, str]] = Field(default_factory=list)
    stale_warnings: list[dict[str, str]] = Field(default_factory=list)
    estimated_tokens: int = 0
    kb_initialized: bool = True


class KBStatusReport(BaseModel):
    """Health and inventory summary of the KB store."""

    db_path: str
    total_active: int = 0
    by_tier: dict[str, int] = Field(default_factory=dict)
    stale_count: int = 0
    superseded_count: int = 0
    archived_count: int = 0
    pending_proposals: int = 0
    journal_mode: str = ""


class CompactReport(BaseModel):
    """Audit output of a compaction cycle."""

    backup_path: str
    archived_expired_tier3: int = 0
    optimized_fts: bool = True
