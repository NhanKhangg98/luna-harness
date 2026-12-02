"""Doc-Sync orchestration (headless): check, dry-run/write sync, and rule-file protection."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from luna.core.docsync.checker import check_files, render_regions
from luna.core.docsync.facts import extract_facts, safe_path
from luna.core.docsync.manifest import (
    DEFAULT_MANIFEST_PATH,
    build_manifest,
    compute_facts_hash,
    serialize_manifest,
    write_manifest,
)
from luna.core.docsync.markers import replace_regions
from luna.core.docsync.models import DocSyncError, DriftItem, DriftReport, Facts
from luna.core.persistence import atomic_write_text

DEFAULT_SYNC_DOCS: tuple[str, ...] = (
    "README.md",
    "docs/ARCHITECTURE.md",
    "docs/ROADMAP.md",
)

# Owner decision (2026-12-02): governance/rule files are read-only for Doc-Sync (never --write).
PROTECTED_RULE_DOCS: frozenset[str] = frozenset(
    {
        "AGENTS.md",
        "GEMINI.md",
        "SKILL.md",
        ".agents/skills/luna/SKILL.md",
    }
)


class CheckOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str  # clean | drift
    facts_hash: str
    drifts: list[DriftItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class SyncOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str  # clean | drift
    dry_run: bool
    facts_hash: str
    changed_files: list[str] = Field(default_factory=list)
    manifest_path: str
    manifest_changed: bool = False
    drifts: list[DriftItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _normalize_rel(rel: str) -> str:
    return rel.replace("\\", "/").lstrip("./")


def _assert_writable(rel: str) -> None:
    norm = _normalize_rel(rel)
    if norm in PROTECTED_RULE_DOCS or Path(norm).name in {"AGENTS.md", "GEMINI.md", "SKILL.md"}:
        raise DocSyncError(
            "protected_file",
            f"refusing to --write governance/rule file '{rel}' (read-only by Owner policy)",
        )


def run_check(
    root: Path,
    rel_files: list[str] | None = None,
    *,
    manifest_path: str = DEFAULT_MANIFEST_PATH,
    check_manifest: bool = True,
) -> CheckOutcome:
    """Read-only verification of doc markers (and optionally manifest freshness)."""
    docs = list(rel_files) if rel_files is not None else list(DEFAULT_SYNC_DOCS)
    facts: Facts = extract_facts(root)
    facts_hash = compute_facts_hash(facts)
    report: DriftReport = check_files(root, docs, facts)

    if check_manifest:
        mpath = safe_path(root, manifest_path)
        expected_manifest = serialize_manifest(build_manifest(facts))
        if not mpath.is_file():
            report.drifts.append(
                DriftItem(
                    file=manifest_path,
                    line=1,
                    marker_id="manifest",
                    kind="content_mismatch",
                    expected=f"facts_hash={facts_hash}",
                    actual="<missing manifest>",
                )
            )
        else:
            actual_manifest = mpath.read_text(encoding="utf-8")
            if actual_manifest.replace("\r\n", "\n") != expected_manifest:
                report.drifts.append(
                    DriftItem(
                        file=manifest_path,
                        line=1,
                        marker_id="manifest",
                        kind="content_mismatch",
                        expected=f"facts_hash={facts_hash}",
                        actual="<stale manifest>",
                    )
                )

    return CheckOutcome(
        status=report.status,
        facts_hash=facts_hash,
        drifts=report.drifts,
        warnings=report.warnings,
    )


def run_sync(
    root: Path,
    rel_files: list[str] | None = None,
    *,
    write: bool = False,
    manifest_out: str = DEFAULT_MANIFEST_PATH,
) -> SyncOutcome:
    """Sync marker regions & public manifest. Defaults to dry-run (`write=False`)."""
    docs = list(rel_files) if rel_files is not None else list(DEFAULT_SYNC_DOCS)
    if write:
        for rel in docs:
            _assert_writable(rel)

    facts = extract_facts(root)
    facts_hash = compute_facts_hash(facts)
    rendered = render_regions(facts)

    changed_files: list[str] = []
    for rel in docs:
        path = safe_path(root, rel)
        if not path.is_file():
            raise DocSyncError("missing_source", f"doc file not found: {rel}")
        original = path.read_text(encoding="utf-8")
        updated = replace_regions(original, rendered)
        if updated != original:
            changed_files.append(rel)
            if write:
                atomic_write_text(path, updated)

    # Check manifest change
    mpath = safe_path(root, manifest_out)
    expected_manifest = serialize_manifest(build_manifest(facts))
    manifest_changed = (
        not mpath.is_file()
        or mpath.read_text(encoding="utf-8").replace("\r\n", "\n") != expected_manifest
    )
    if write and manifest_changed:
        write_manifest(root, facts, manifest_out)

    # Verify post-state (for dry-run, this reports current drifts; for --write, confirms clean)
    post = run_check(root, docs, manifest_path=manifest_out, check_manifest=True)
    return SyncOutcome(
        status=post.status,
        dry_run=not write,
        facts_hash=facts_hash,
        changed_files=changed_files,
        manifest_path=manifest_out,
        manifest_changed=manifest_changed,
        drifts=post.drifts,
        warnings=post.warnings,
    )
