"""Doc-Sync (CR-001): deterministic docs-vs-code verification & manifest export. Headless core."""

from luna.core.docsync.checker import check_files, check_text, render_regions
from luna.core.docsync.facts import extract_facts, safe_path
from luna.core.docsync.manifest import (
    DEFAULT_MANIFEST_PATH,
    Manifest,
    build_manifest,
    compute_facts_hash,
    serialize_manifest,
    write_manifest,
)
from luna.core.docsync.markers import parse_regions, replace_regions
from luna.core.docsync.models import DocSyncError, DriftItem, DriftReport, Facts
from luna.core.docsync.sync import (
    DEFAULT_SYNC_DOCS,
    PROTECTED_RULE_DOCS,
    CheckOutcome,
    SyncOutcome,
    run_check,
    run_sync,
)

__all__ = [
    "DEFAULT_MANIFEST_PATH",
    "DEFAULT_SYNC_DOCS",
    "PROTECTED_RULE_DOCS",
    "CheckOutcome",
    "DocSyncError",
    "DriftItem",
    "DriftReport",
    "Facts",
    "Manifest",
    "SyncOutcome",
    "build_manifest",
    "check_files",
    "check_text",
    "compute_facts_hash",
    "extract_facts",
    "parse_regions",
    "render_regions",
    "replace_regions",
    "run_check",
    "run_sync",
    "safe_path",
    "serialize_manifest",
    "write_manifest",
]
