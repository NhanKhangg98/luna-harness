"""Doc-Sync (CR-001): deterministic docs-vs-code verification. Headless core."""

from luna.core.docsync.checker import check_files, check_text, render_regions
from luna.core.docsync.facts import extract_facts, safe_path
from luna.core.docsync.markers import parse_regions, replace_regions
from luna.core.docsync.models import DocSyncError, DriftItem, DriftReport, Facts

__all__ = [
    "DocSyncError", "DriftItem", "DriftReport", "Facts",
    "check_files", "check_text", "extract_facts", "parse_regions",
    "render_regions", "replace_regions", "safe_path",
]
