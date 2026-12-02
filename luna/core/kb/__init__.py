"""Headless Knowledge Base Layer for LUNA-HARNESS (CR-003).

4-Tier System Judgment KB:
- Tier 1: Owner Principles & Taste (always-on, human_approved)
- Tier 2: System Reality (Codebase AST, Docs, ADR/CR/BUG)
- Tier 3: Inferred Notes (TTL decay, cannot auto-promote)
- Tier 4: External References (untrusted_reference)
"""

from luna.core.kb.models import (
    AUTHORITY_WEIGHTS,
    DEFAULT_TIER3_TTL_DAYS,
    MAX_ACTIVE_TIER1_PRINCIPLES,
    MAX_UNIT_CONTENT_CHARS,
    CompactReport,
    KBContextPack,
    KBProposal,
    KBSearchHit,
    KBSearchRequest,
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
from luna.core.kb.ports import BaseEmbeddingProvider, BaseKBStore
from luna.core.kb.retrieval import (
    build_context_pack,
    compute_decay_factor,
    estimate_tokens,
    normalize_bm25,
    sanitize_fts5_query,
)
from luna.core.kb.sqlite_store import SQLiteKBStore
from luna.core.kb.worker import DEFAULT_MAX_FILES_PER_SYNC, KBWorker, SyncReport

__all__ = [
    "AUTHORITY_WEIGHTS",
    "DEFAULT_MAX_FILES_PER_SYNC",
    "DEFAULT_TIER3_TTL_DAYS",
    "MAX_ACTIVE_TIER1_PRINCIPLES",
    "MAX_UNIT_CONTENT_CHARS",
    "BaseEmbeddingProvider",
    "BaseKBStore",
    "CompactReport",
    "KBContextPack",
    "KBProposal",
    "KBSearchHit",
    "KBSearchRequest",
    "KBStatusReport",
    "KBWorker",
    "KBWriteResult",
    "KnowledgeDocType",
    "KnowledgeStatus",
    "KnowledgeTier",
    "KnowledgeTrustLevel",
    "KnowledgeUnit",
    "ProposalStatus",
    "SQLiteKBStore",
    "SyncReport",
    "WriteDecision",
    "build_context_pack",
    "compute_decay_factor",
    "estimate_tokens",
    "normalize_bm25",
    "sanitize_fts5_query",
    "validate_tier_trust_invariant",
]
