"""Hexagonal Ports for Luna Knowledge Base Layer (CR-003).

Keeps `luna/core/kb` strictly decoupled from concrete storage engines and embedding vendors.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from luna.core.kb.models import (
    CompactReport,
    KBProposal,
    KBStatusReport,
    KBWriteResult,
    KnowledgeStatus,
    KnowledgeTier,
    KnowledgeUnit,
    ProposalStatus,
)


class BaseKBStore(ABC):
    """Port for persistent, bi-temporal, 4-Tier Knowledge Base storage."""

    @abstractmethod
    def upsert_unit(
        self,
        unit: KnowledgeUnit,
        *,
        actor: str = "worker",
        supersede_on_conflict: bool = False,
    ) -> KBWriteResult:
        """Executes Search-before-Write (ADD | UPDATE | SUPERSEDE | NOOP) atomically."""

    @abstractmethod
    def get_unit(self, unit_id: str) -> KnowledgeUnit | None:
        """Fetches a single unit by ID."""

    @abstractmethod
    def list_units(
        self,
        *,
        tier: KnowledgeTier | None = None,
        domain: str | None = None,
        status: KnowledgeStatus | None = KnowledgeStatus.ACTIVE,
        active_only: bool = True,
        limit: int = 100,
    ) -> list[KnowledgeUnit]:
        """Lists knowledge units filtered by tier, domain, and bi-temporal validity."""

    @abstractmethod
    def search_fts(
        self,
        fts_query: str,
        *,
        tiers: list[int] | None = None,
        domain: str | None = None,
        include_stale: bool = False,
        limit: int = 25,
    ) -> list[tuple[KnowledgeUnit, float]]:
        """Executes Contextual BM25 search with SQL hard-filters, returning (unit, raw_bm25_score)."""

    @abstractmethod
    def mark_stale(self, unit_id: str, *, reason: str = "", actor: str = "worker") -> bool:
        """Marks an active unit as stale when linked files drift."""

    @abstractmethod
    def create_proposal(self, proposal: KBProposal) -> tuple[KBProposal, bool]:
        """Queues a passive proposal into kb_inbox; returns (proposal, created_new)."""

    @abstractmethod
    def list_proposals(
        self,
        *,
        status: ProposalStatus = ProposalStatus.PENDING,
        limit: int = 20,
    ) -> list[KBProposal]:
        """Lists proposals from kb_inbox."""

    @abstractmethod
    def resolve_proposal(
        self,
        proposal_id: str,
        *,
        accept: bool,
        target_tier: KnowledgeTier = KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
        actor: str = "human",
        reason: str = "",
    ) -> tuple[KBProposal, KBWriteResult | None]:
        """Accepts (promoting to human_approved unit) or dismisses a pending proposal."""

    @abstractmethod
    def compact(self, *, now: datetime | None = None) -> CompactReport:
        """Creates pre-compact snapshot, archives expired Tier 3 units, and optimizes FTS5."""

    @abstractmethod
    def status(self) -> KBStatusReport:
        """Returns health and inventory metrics."""

    @abstractmethod
    def close(self) -> None:
        """Releases underlying database connections cleanly."""


class BaseEmbeddingProvider(ABC):
    """Optional Port reserved for v1.5 Hybrid Search (BM25 + sqlite-vec + RRF)."""

    @property
    @abstractmethod
    def dimensions(self) -> int:
        """Vector dimensionality produced by this provider."""

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Generates dense embedding vectors for the given texts."""
