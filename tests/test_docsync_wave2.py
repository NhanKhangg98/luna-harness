"""CR-001 Wave 2: Manifest, Sync Engine, CLI (`luna docs`) & Negative/Adversarial tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from luna.cli import app
from luna.core.docsync import (
    DEFAULT_MANIFEST_PATH,
    DocSyncError,
    Facts,
    Manifest,
    build_manifest,
    compute_facts_hash,
    extract_facts,
    run_check,
    run_sync,
    serialize_manifest,
    write_manifest,
)

REPO = Path(__file__).resolve().parent.parent
RUNNER = CliRunner()

S = "<!-- LUNA:SYNC:START id={0} -->"
E = "<!-- LUNA:SYNC:END id={0} -->"


def _mini_workspace(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").write_text('[project]\nname="x"\nversion = "0.3.0"\n', encoding="utf-8")
    (tmp_path / "luna" / "adapters" / "mcp").mkdir(parents=True)
    (tmp_path / "luna" / "adapters" / "cli").mkdir(parents=True)
    (tmp_path / "luna" / "core").mkdir(parents=True)
    (tmp_path / "docs").mkdir(parents=True)
    (tmp_path / "luna" / "__init__.py").write_text('__version__ = "0.3.0"\n', encoding="utf-8")
    (tmp_path / "luna" / "cli.py").write_text(
        "import typer\napp = typer.Typer()\n@app.command()\ndef ping(): ...\n",
        encoding="utf-8",
    )
    (tmp_path / "luna" / "adapters" / "mcp" / "server.py").write_text(
        '@mcp.tool(name="luna_ping")\nasync def f(): ...\n',
        encoding="utf-8",
    )
    (tmp_path / "luna" / "core" / "events.py").write_text(
        'from enum import Enum\nclass EventType(str, Enum):\n    PING = "ping"\n',
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text(
        f"# Demo\n{S.format('version')}\n`v0.1.0`\n{E.format('version')}\n",
        encoding="utf-8",
    )
    (tmp_path / "docs" / "ARCHITECTURE.md").write_text(
        f"# Arch\n{S.format('event-types')}\n`old`\n{E.format('event-types')}\n",
        encoding="utf-8",
    )
    (tmp_path / "docs" / "ROADMAP.md").write_text(
        f"# Road\n{S.format('cli-commands')}\n- `luna old`\n{E.format('cli-commands')}\n",
        encoding="utf-8",
    )
    (tmp_path / "AGENTS.md").write_text(
        f"# Rules\n{S.format('version')}\n`v0.1.0`\n{E.format('version')}\n",
        encoding="utf-8",
    )
    return tmp_path


# ---------- DS-04: Manifest & DLP / Path Security ----------


def test_manifest_deterministic_and_strict_schema():
    facts = extract_facts(REPO)
    m1 = build_manifest(facts)
    m2 = build_manifest(facts)
    assert serialize_manifest(m1) == serialize_manifest(m2)
    assert m1.schema_version == "1"
    assert m1.facts_hash == compute_facts_hash(facts)
    with pytest.raises(ValidationError):
        Manifest(**m1.model_dump(), unexpected_field="nope")  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "bad_val",
    [
        "sk-1234567890abcdefghijklmnop",
        "owner@company.com",
        r"C:\Users\secret\repo",
        "/home/alice/private",
    ],
)
def test_manifest_blocks_secrets_and_absolute_paths_fail_closed(bad_val):
    poisoned = Facts(
        luna_version="0.3.0",
        cli_commands=[bad_val],
        mcp_tools=["luna_ping"],
        event_types=["ping"],
        modules=["core"],
    )
    with pytest.raises(DocSyncError) as exc:
        build_manifest(poisoned)
    assert exc.value.kind == "dlp_violation"


def test_write_manifest_rejects_path_traversal(tmp_path):
    ws = _mini_workspace(tmp_path)
    facts = extract_facts(ws)
    with pytest.raises(DocSyncError) as exc:
        write_manifest(ws, facts, "../outside-manifest.json")
    assert exc.value.kind == "path_outside_workspace"


# ---------- DS-04: Sync dry-run & Protected rule-file guard ----------


@pytest.mark.parametrize("rule_file", ["AGENTS.md", ".agents/skills/luna/SKILL.md", "GEMINI.md"])
def test_sync_write_blocks_protected_rule_files(tmp_path, rule_file):
    ws = _mini_workspace(tmp_path)
    with pytest.raises(DocSyncError) as exc:
        run_sync(ws, [rule_file], write=True)
    assert exc.value.kind == "protected_file"


def test_sync_dry_run_does_not_mutate_disk_then_write_cleans(tmp_path):
    ws = _mini_workspace(tmp_path)
    before = (ws / "README.md").read_text(encoding="utf-8")

    dry = run_sync(ws, write=False)
    assert dry.dry_run is True
    assert dry.status == "drift"
    assert "README.md" in dry.changed_files
    assert dry.manifest_changed is True
    assert (ws / "README.md").read_text(encoding="utf-8") == before
    assert not (ws / DEFAULT_MANIFEST_PATH).exists()

    written = run_sync(ws, write=True)
    assert written.dry_run is False
    assert written.status == "clean"
    assert (ws / DEFAULT_MANIFEST_PATH).is_file()
    assert run_check(ws).status == "clean"


# ---------- DS-05: CLI `luna docs check | sync | manifest` ----------


def test_cli_docs_check_sync_manifest_exit_codes_and_json(tmp_path):
    ws = _mini_workspace(tmp_path)

    # 1. check on stale workspace -> exit 1 + pure JSON (no banner)
    r_drift = RUNNER.invoke(app, ["docs", "check", "--workspace", str(ws), "--json"])
    assert r_drift.exit_code == 1
    data_drift = json.loads(r_drift.stdout)
    assert data_drift["status"] == "drift"
    assert len(data_drift["drifts"]) >= 1

    # 2. sync dry-run -> exit 1, disk untouched
    r_dry = RUNNER.invoke(app, ["docs", "sync", "--workspace", str(ws), "--json"])
    assert r_dry.exit_code == 1
    assert json.loads(r_dry.stdout)["dry_run"] is True
    assert not (ws / DEFAULT_MANIFEST_PATH).exists()

    # 3. sync --write -> exit 0, creates manifest and updates markers
    r_write = RUNNER.invoke(app, ["docs", "sync", "--write", "--workspace", str(ws), "--json"])
    assert r_write.exit_code == 0
    assert json.loads(r_write.stdout)["status"] == "clean"

    # 4. check after sync -> exit 0
    r_clean = RUNNER.invoke(app, ["docs", "check", "--workspace", str(ws), "--json"])
    assert r_clean.exit_code == 0
    assert json.loads(r_clean.stdout)["status"] == "clean"

    # 5. manifest standalone command -> exit 0
    r_man = RUNNER.invoke(
        app, ["docs", "manifest", "--workspace", str(ws), "--out", "docs/custom.json", "--json"]
    )
    assert r_man.exit_code == 0
    assert (ws / "docs" / "custom.json").is_file()


def test_cli_docs_fail_closed_exit_code_2_on_security_and_config_errors(tmp_path):
    ws = _mini_workspace(tmp_path)

    # Path traversal on manifest -> exit 2
    r_trav = RUNNER.invoke(
        app, ["docs", "manifest", "--workspace", str(ws), "--out", "../escape.json", "--json"]
    )
    assert r_trav.exit_code == 2
    assert json.loads(r_trav.stdout)["error_kind"] == "path_outside_workspace"

    # Protected rule file --write -> exit 2
    r_prot = RUNNER.invoke(
        app, ["docs", "sync", "--write", "--workspace", str(ws), "-f", "AGENTS.md", "--json"]
    )
    assert r_prot.exit_code == 2
    assert json.loads(r_prot.stdout)["error_kind"] == "protected_file"

    # Watchdog fail-closed timeout <= 0 -> exit 2
    r_wd = RUNNER.invoke(
        app, ["docs", "check", "--workspace", str(ws), "--timeout", "0", "--json"]
    )
    assert r_wd.exit_code == 2
    assert json.loads(r_wd.stdout)["status"] == "error"

    # Malformed marker -> exit 2
    (ws / "README.md").write_text(f"{S.format('version')}\nmissing end\n", encoding="utf-8")
    r_bad = RUNNER.invoke(app, ["docs", "check", "--workspace", str(ws), "--json"])
    assert r_bad.exit_code == 2
    assert json.loads(r_bad.stdout)["error_kind"] == "marker_error"


# ---------- DS-06: Real Luna repo is in sync & keeps 7 MCP tools ----------


def test_real_repo_docs_and_manifest_are_in_sync():
    outcome = run_check(REPO)
    assert outcome.status == "clean", f"Real repo docs drifted: {outcome.drifts}"
    facts = extract_facts(REPO)
    assert len(facts.mcp_tools) == 7
    assert {"docs check", "docs manifest", "docs sync"} <= set(facts.cli_commands)
