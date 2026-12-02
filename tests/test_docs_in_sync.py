"""CR-001 Wave 3 (DS-07): Pytest Self-Check Gate for Docs-vs-Code Sync (C-06, C-08, O-05).

Acts as the local & future-CI deterministic gate:
- Fails immediately if README.md, docs/ARCHITECTURE.md, docs/ROADMAP.md, or
  docs/luna-manifest.json drift from the AST ground truth in `luna/`.
- Verifies the gate itself is not a false-green (mutating a synced value in an
  isolated copy must fail with exit code 1).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from typer.testing import CliRunner

from luna.cli import app
from luna.core.docsync import (
    DEFAULT_MANIFEST_PATH,
    Manifest,
    compute_facts_hash,
    extract_facts,
    replace_regions,
    run_check,
)

REPO = Path(__file__).resolve().parent.parent
RUNNER = CliRunner()


def test_docs_in_sync() -> None:
    """Gate: all managed docs and public manifest must match source code."""
    outcome = run_check(REPO)
    assert outcome.status == "clean", (
        "Docs-vs-code drift detected! Run `python -m luna.cli docs sync --write` "
        f"and review `git diff`.\nDrifts: {[d.model_dump() for d in outcome.drifts]}"
    )


def test_public_manifest_schema_and_hash() -> None:
    """Gate: docs/luna-manifest.json must satisfy strict Manifest v1 contract and hash."""
    manifest_file = REPO / DEFAULT_MANIFEST_PATH
    assert manifest_file.is_file(), f"Missing public manifest: {DEFAULT_MANIFEST_PATH}"
    raw = json.loads(manifest_file.read_text(encoding="utf-8"))
    manifest = Manifest.model_validate(raw)
    facts = extract_facts(REPO)
    assert manifest.schema_version == "1"
    assert manifest.facts_hash == compute_facts_hash(facts)
    assert len(manifest.mcp_tools) == 8


def test_docs_gate_detects_tampered_marker_value(tmp_path: Path) -> None:
    """Adversarial (Q-06 / O-05): mutating a synced marker in an isolated copy must exit 1."""
    # Mirror minimal real-repo files into tmp_path
    shutil.copy2(REPO / "pyproject.toml", tmp_path / "pyproject.toml")
    shutil.copytree(REPO / "luna", tmp_path / "luna", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (tmp_path / "docs").mkdir()
    for rel in ("README.md", "docs/ARCHITECTURE.md", "docs/ROADMAP.md", DEFAULT_MANIFEST_PATH):
        shutil.copy2(REPO / rel, tmp_path / rel)

    # Confirm clean copy exits 0
    res_clean = RUNNER.invoke(app, ["docs", "check", "--workspace", str(tmp_path), "--json"])
    assert res_clean.exit_code == 0, res_clean.stdout

    # Tamper a single synced number inside README marker -> must exit 1 (no false-green)
    readme = tmp_path / "README.md"
    original = readme.read_text(encoding="utf-8")
    tampered = replace_regions(original, {"version": "`v0.2.9`"})
    assert tampered != original
    readme.write_text(tampered, encoding="utf-8")

    res_drift = RUNNER.invoke(app, ["docs", "check", "--workspace", str(tmp_path), "--json"])
    assert res_drift.exit_code == 1
    payload = json.loads(res_drift.stdout)
    assert payload["status"] == "drift"
    assert any(d["file"] == "README.md" and d["marker_id"] == "version" for d in payload["drifts"])
