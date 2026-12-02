"""Deterministic Renderer + DriftChecker (pure comparison, no LLM)."""

from __future__ import annotations

from pathlib import Path

from luna.core.docsync.facts import safe_path
from luna.core.docsync.markers import normalize, parse_regions
from luna.core.docsync.models import DocSyncError, DriftItem, DriftReport, Facts


def render_regions(facts: Facts) -> dict[str, str]:
    """Render marker bodies. Deterministic: sorted inputs, LF newlines, no timestamps."""
    return {
        "version": f"`v{facts.luna_version}`",
        "cli-commands": "\n".join(f"- `luna {c}`" for c in facts.cli_commands),
        "mcp-tools": f"{len(facts.mcp_tools)} tools: "
        + ", ".join(f"`{t}`" for t in facts.mcp_tools),
        "event-types": ", ".join(f"`{e}`" for e in facts.event_types),
        "modules": ", ".join(f"`luna/{m}`" for m in facts.modules),
    }


def check_text(label: str, text: str, rendered: dict[str, str]) -> DriftReport:
    """Compare marker regions in `text` against `rendered`. Raises DocSyncError on bad markers."""
    report = DriftReport()
    regions = parse_regions(text)
    if not regions:
        report.warnings.append(f"{label}: no LUNA:SYNC markers (nothing checked, nothing inserted)")
        return report
    for region in regions:
        line = region.start_line + 1
        if region.marker_id not in rendered:
            report.drifts.append(
                DriftItem(
                    file=label, line=line, marker_id=region.marker_id, kind="unknown_marker",
                    expected="<known marker id>", actual=region.marker_id,
                )
            )
            continue
        expected = normalize(rendered[region.marker_id])
        actual = normalize(region.body)
        if expected != actual:
            report.drifts.append(
                DriftItem(
                    file=label, line=line, marker_id=region.marker_id, kind="content_mismatch",
                    expected=expected, actual=actual,
                )
            )
    return report


def check_files(root: Path, rel_files: list[str], facts: Facts) -> DriftReport:
    """Read-only check of doc files (confined to workspace root)."""
    rendered = render_regions(facts)
    total = DriftReport()
    for rel in rel_files:
        path = safe_path(root, rel)
        if not path.is_file():
            raise DocSyncError("missing_source", f"doc file not found: {rel}")
        part = check_text(rel, path.read_text(encoding="utf-8"), rendered)
        total.drifts.extend(part.drifts)
        total.warnings.extend(part.warnings)
    return total
