"""Public Manifest contract (`docs/luna-manifest.json`) with SHA-256 facts hash & DLP guard.

Headless core (CR-001 / DS-04). No UI, no LLM, atomic writes via `atomic_write_text`.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from luna.core.docsync.facts import safe_path
from luna.core.docsync.models import DocSyncError, Facts
from luna.core.persistence import atomic_write_text
from luna.core.security.dlp import ZeroTrustDLP

DEFAULT_MANIFEST_PATH = "docs/luna-manifest.json"

_ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:\\|/(?:Users|home|root|etc|var|tmp|opt)/)")


class Manifest(BaseModel):
    """Public machine-readable contract for remote/integration consumers (Type-1)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1"] = "1"
    luna_version: str
    cli_commands: list[str]
    mcp_tools: list[str]
    event_types: list[str]
    modules: list[str]
    facts_hash: str


def compute_facts_hash(facts: Facts) -> str:
    """Deterministic SHA-256 hex digest of canonical Facts JSON (no timestamps)."""
    canonical = json.dumps(
        facts.model_dump(),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _assert_manifest_safe(serialized: str) -> None:
    """Fail-closed DLP + absolute-path guard so public manifest never leaks secrets or host paths."""
    dlp_result = ZeroTrustDLP().sanitize(serialized)
    if dlp_result.has_violations:
        kinds = sorted({item.entity_type for item in dlp_result.items})
        raise DocSyncError(
            "dlp_violation",
            f"manifest contains sensitive data blocked by DLP: {', '.join(kinds)}",
        )
    if _ABS_PATH_RE.search(serialized):
        raise DocSyncError(
            "dlp_violation",
            "manifest contains an absolute host path (not allowed in public contract)",
        )


def build_manifest(facts: Facts) -> Manifest:
    """Build and validate a deterministic public Manifest from extracted Facts."""
    manifest = Manifest(
        schema_version="1",
        luna_version=facts.luna_version,
        cli_commands=sorted(facts.cli_commands),
        mcp_tools=sorted(facts.mcp_tools),
        event_types=sorted(facts.event_types),
        modules=sorted(facts.modules),
        facts_hash=compute_facts_hash(facts),
    )
    _assert_manifest_safe(serialize_manifest(manifest))
    return manifest


def serialize_manifest(manifest: Manifest) -> str:
    """Canonical pretty-printed JSON (sorted keys, LF newline) for deterministic byte output."""
    return json.dumps(manifest.model_dump(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_manifest(
    root: Path,
    facts: Facts,
    out_rel: str = DEFAULT_MANIFEST_PATH,
) -> tuple[Manifest, Path]:
    """Build and atomically write manifest inside `root`. Rejects traversal/symlink escape."""
    target = safe_path(root, out_rel)
    manifest = build_manifest(facts)
    content = serialize_manifest(manifest)
    _assert_manifest_safe(content)
    atomic_write_text(target, content)
    return manifest, target
