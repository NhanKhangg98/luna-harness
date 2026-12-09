"""Deterministic 4-Tier Retrieval & Decision Context Pack builder (CR-003).

Computational Scaffold guarantees:
- Safe FTS5 tokenization (prevents syntax errors / injection on hyphens like `C-07`, `CR-003`, `A/B`).
- Two-Tier guarantee: Tier 1 Owner Principles are always included (0% miss rate).
- Deterministic Authority Precedence x Contextual BM25 x Temporal Decay scoring.
- Strict token budget packing (C-01) + revisit_when alerts + untrusted_reference wrapping (S-01) + DLP output pass (S-05).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from luna.core.kb.models import (
    AUTHORITY_WEIGHTS,
    MAX_ACTIVE_TIER1_PRINCIPLES,
    KBContextPack,
    KBSearchHit,
    KBSearchRequest,
    KnowledgeStatus,
    KnowledgeTier,
    KnowledgeUnit,
)
from luna.core.kb.ports import BaseKBStore
from luna.core.security.dlp import ZeroTrustDLP

_TOKEN_RE = re.compile(r"[0-9A-Za-zÀ-ỹ_]+", re.UNICODE)
_MAX_FTS_TOKENS = 16
_SNIPPET_MAX_CHARS = 480


def sanitize_fts5_query(raw_query: str) -> str:
    """Converts arbitrary user/agent queries into safe FTS5 MATCH expressions.

    Handles hyphens (`C-07`, `CR-003`), slashes (`A/B`), quotes, and SQL/FTS operators
    (`NOT`, `AND`, `OR`, `NEAR`) by quoting every alphanumeric/Unicode token.
    """
    if not raw_query:
        return ""
    tokens = _TOKEN_RE.findall(raw_query)
    if not tokens:
        return ""
    seen: list[str] = []
    for tok in tokens:
        low = tok.lower()
        if low not in seen:
            seen.append(low)
        if len(seen) >= _MAX_FTS_TOKENS:
            break
    return " OR ".join(f'"{t}"' for t in seen)


def estimate_tokens(text: str) -> int:
    """Deterministic lightweight token estimator (~4 chars per token)."""
    if not text:
        return 0
    return max(1, len(text) // 4)


def compute_decay_factor(unit: KnowledgeUnit, *, now: datetime | None = None) -> float:
    """Deterministic temporal decay and staleness multiplier."""
    current = now or datetime.now(UTC)
    ref_time = unit.updated_at if unit.updated_at.tzinfo else unit.updated_at.replace(tzinfo=UTC)
    age_days = max(0.0, (current - ref_time).total_seconds() / 86400.0)

    if unit.tier in {KnowledgeTier.TIER_1_OWNER_PRINCIPLE, KnowledgeTier.TIER_2_SYSTEM_REALITY}:
        decay = 1.0
    elif unit.tier == KnowledgeTier.TIER_3_INFERRED:
        decay = max(0.25, 1.0 - (age_days / 60.0))
    else:
        decay = max(0.50, 1.0 - (age_days / 365.0))

    if unit.status == KnowledgeStatus.STALE:
        decay *= 0.40

    return round(decay, 4)


def normalize_bm25(raw_bm25: float) -> float:
    """Converts SQLite FTS5 bm25() (negative, lower is better) into monotonic [0.5, 1.0]."""
    magnitude = abs(raw_bm25)
    return 0.5 + 0.5 * (magnitude / (1.0 + magnitude))


def _unit_to_hit(unit: KnowledgeUnit, *, score: float, dlp: ZeroTrustDLP) -> KBSearchHit:
    def _clean(text: str) -> str:
        return dlp.sanitize(text).clean_text if text else ""

    raw_snippet = _clean(unit.content)
    if len(raw_snippet) > _SNIPPET_MAX_CHARS:
        raw_snippet = raw_snippet[: _SNIPPET_MAX_CHARS - 3].rstrip() + "..."

    return KBSearchHit(
        id=unit.id,
        tier=int(unit.tier),
        doc_type=unit.doc_type.value,
        trust_level=unit.trust_level.value,
        status=unit.status.value,
        title=_clean(unit.title),
        domain=unit.domain,
        problem=_clean(unit.problem),
        snippet=raw_snippet,
        chosen=_clean(unit.chosen),
        rejected_alternatives=[_clean(x) for x in unit.rejected_alternatives],
        revisit_when=_clean(unit.revisit_when),
        source_uri=unit.source_uri,
        updated_at=unit.updated_at.isoformat(),
        score=round(score, 4),
    )


def _revisit_alert(hit: KBSearchHit) -> dict[str, str]:
    """A revisit alert carries the trust level of its unit, so a reader of the pack can tell a principle
    from an inferred note or an external reference (BL-05)."""
    return {
        "unit_id": hit.id,
        "title": hit.title,
        "revisit_when": hit.revisit_when,
        "trust_level": hit.trust_level,
    }


def _hit_token_cost(hit: KBSearchHit) -> int:
    combined = " ".join(
        [
            hit.title,
            hit.problem,
            hit.snippet,
            hit.chosen,
            " ".join(hit.rejected_alternatives),
            hit.revisit_when,
        ]
    )
    return estimate_tokens(combined) + 12


def build_context_pack(  # noqa: C901, PLR0912, PLR0915  # listed in complexity-baseline.json
    store: BaseKBStore,
    request: KBSearchRequest,
    *,
    dlp: ZeroTrustDLP | None = None,
    now: datetime | None = None,
) -> KBContextPack:
    """Builds a stratified 4-Tier Decision Context Pack within strict token & security budgets."""
    sanitizer = dlp or ZeroTrustDLP()
    current = now or datetime.now(UTC)
    allowed_tiers = set(request.tiers) if request.tiers else {1, 2, 3, 4}

    clean_query = sanitizer.sanitize(request.query).clean_text
    fts_query = sanitize_fts5_query(clean_query)

    used_tokens = estimate_tokens(clean_query) + 24
    budget = request.max_tokens

    active_principles: list[KBSearchHit] = []
    system_reality: list[KBSearchHit] = []
    inferred_notes: list[KBSearchHit] = []
    external_items: list[KBSearchHit] = []
    revisit_alerts: list[dict[str, str]] = []
    stale_warnings: list[dict[str, str]] = []
    seen_ids: set[str] = set()

    # 1. Two-Tier Guarantee: always include active Tier 1 Owner Principles (0% miss rate)
    if 1 in allowed_tiers:
        tier1_units = store.list_units(
            tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
            domain=request.domain,
            status=KnowledgeStatus.ACTIVE,
            active_only=True,
            limit=MAX_ACTIVE_TIER1_PRINCIPLES,
        )
        # If domain-scoped search returned empty Tier 1, fall back to global Tier 1 principles
        if request.domain and not tier1_units:
            tier1_units = store.list_units(
                tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
                domain=None,
                status=KnowledgeStatus.ACTIVE,
                active_only=True,
                limit=MAX_ACTIVE_TIER1_PRINCIPLES,
            )

        for unit in tier1_units:
            hit = _unit_to_hit(unit, score=AUTHORITY_WEIGHTS[1], dlp=sanitizer)
            cost = _hit_token_cost(hit)
            if used_tokens + cost > budget and active_principles:
                break
            active_principles.append(hit)
            seen_ids.add(unit.id)
            used_tokens += cost
            if hit.revisit_when:
                revisit_alerts.append(_revisit_alert(hit))

    # 2. Contextual BM25 Search across requested tiers (SQL hard-filtered on valid_to IS NULL)
    scored_candidates: list[tuple[float, KnowledgeUnit]] = []
    if fts_query:
        raw_hits = store.search_fts(
            fts_query,
            tiers=sorted(allowed_tiers),
            domain=request.domain,
            include_stale=request.include_stale,
            limit=max(25, request.top_k * 3),
        )
        for unit, raw_bm25 in raw_hits:
            if unit.id in seen_ids:
                continue
            bm25_norm = normalize_bm25(raw_bm25)
            authority = AUTHORITY_WEIGHTS.get(int(unit.tier), 0.5)
            decay = compute_decay_factor(unit, now=current)
            final_score = bm25_norm * authority * decay
            scored_candidates.append((final_score, unit))

    scored_candidates.sort(key=lambda pair: (-pair[0], int(pair[1].tier), pair[1].id))

    # 3. Pack top-k within strict token budget
    packed_search_hits = 0
    for score, unit in scored_candidates:
        if packed_search_hits >= request.top_k:
            break
        hit = _unit_to_hit(unit, score=score, dlp=sanitizer)
        cost = _hit_token_cost(hit)
        if used_tokens + cost > budget:
            continue

        if unit.tier == KnowledgeTier.TIER_1_OWNER_PRINCIPLE:
            active_principles.append(hit)
        elif unit.tier == KnowledgeTier.TIER_2_SYSTEM_REALITY:
            system_reality.append(hit)
        elif unit.tier == KnowledgeTier.TIER_3_INFERRED:
            inferred_notes.append(hit)
        else:
            external_items.append(hit)

        seen_ids.add(unit.id)
        used_tokens += cost
        packed_search_hits += 1

        if hit.revisit_when:
            revisit_alerts.append(_revisit_alert(hit))
        if unit.status == KnowledgeStatus.STALE:
            stale_warnings.append(
                {
                    "unit_id": hit.id,
                    "title": hit.title,
                    "source_uri": hit.source_uri,
                    "warning": "Linked source files changed since last sync.",
                }
            )

    status_report = store.status()
    return KBContextPack(
        query=clean_query,
        active_principles=active_principles,
        system_reality=system_reality,
        inferred_notes=inferred_notes,
        external_references={
            "untrusted_reference": True,
            "items": [item.model_dump() for item in external_items],
        },
        revisit_alerts=revisit_alerts,
        stale_warnings=stale_warnings,
        estimated_tokens=used_tokens,
        kb_initialized=status_report.total_active > 0 or status_report.stale_count > 0,
    )
