"""BL-21: a canary for the `--json` outputs that are printed without a second DLP pass (`dlp=False`).

`kb`, `docs`, `approver show` and the common error envelope skip the filter at print time because what they print
was filtered when it was stored, or is public (hashes, fingerprints). Nothing else guards that. These tests do:
the set of such outputs is fixed, and none of them carries a secret even when the workspace is full of them.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from typer.testing import CliRunner

import luna
from luna.adapters.approval import wiring
from luna.cli import app
from luna.core.security.dlp import ZeroTrustDLP
from tests.dlp_samples import SECRET

RUNNER = CliRunner()
EMAIL = "a.b@example.com"

#: File (relative to `luna/`) -> number of calls that pass `dlp=False` to `emit_model`. A change here is a decision:
#: add the new output to the canary below, and say in the commit why it does not need the filter.
KNOWN_UNFILTERED_PRINT_SITES = {
    "adapters/cli/approver_commands.py": 2,
    "adapters/cli/docs_commands.py": 1,
    "adapters/cli/errors.py": 1,
    "adapters/cli/kb_commands.py": 1,
}


def _unfiltered_print_sites() -> dict[str, int]:
    root = Path(luna.__file__).parent
    found: dict[str, int] = {}
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        count = sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            for kw in node.keywords
            if kw.arg == "dlp" and isinstance(kw.value, ast.Constant) and kw.value.value is False
        )
        if count:
            found[path.relative_to(root).as_posix()] = count
    return found


def test_the_set_of_outputs_printed_without_dlp_is_the_known_one() -> None:
    assert _unfiltered_print_sites() == KNOWN_UNFILTERED_PRINT_SITES


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    (tmp_path / "AGENTS.md").write_text(
        f"# Principles\n- Keep it local-first. token {SECRET} and mail {EMAIL}\n", encoding="utf-8"
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ADR-1.md").write_text(f"# ADR storage\nWe chose SQLite. key={SECRET}\n", encoding="utf-8")
    return tmp_path


def _assert_clean(stdout: str) -> None:
    assert SECRET not in stdout
    assert EMAIL not in stdout
    assert ZeroTrustDLP().sanitize(stdout).redacted_count == 0, "a second DLP pass would still change this output"


def test_kb_outputs_carry_no_secret_from_a_workspace_full_of_them(workspace: Path) -> None:
    ws = str(workspace)
    sync = RUNNER.invoke(app, ["kb", "sync", "--workspace", ws, "--bootstrap", "--json"])
    assert sync.exit_code == 0, sync.stdout
    for args in (
        ["kb", "search", "storage sqlite local-first", "--workspace", ws, "--json"],
        ["kb", "inbox", "--workspace", ws, "--json"],
        ["kb", "status", "--workspace", ws, "--json"],
    ):
        result = RUNNER.invoke(app, args)
        assert result.exit_code == 0, (args, result.stdout)
        _assert_clean(result.stdout)
    _assert_clean(sync.stdout)


def test_the_kb_search_canary_sees_something_to_protect(workspace: Path) -> None:
    ws = str(workspace)
    RUNNER.invoke(app, ["kb", "sync", "--workspace", ws, "--bootstrap", "--json"])
    out = RUNNER.invoke(app, ["kb", "search", "storage sqlite local-first", "--workspace", ws, "--json"]).stdout
    assert "local-first" in out or "SQLite" in out  # the pack is not empty, so "no secret" means something
    assert "REDACTED" in out  # the secret did reach the KB and was filtered there


def test_docs_check_output_carries_no_secret(workspace: Path) -> None:
    result = RUNNER.invoke(app, ["docs", "check", "--workspace", str(workspace), "--json"])
    assert result.exit_code in (0, 1, 2), result.stdout
    _assert_clean(result.stdout)


def test_approver_show_output_is_not_changed_by_a_dlp_pass(signing_kit, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: signing_kit.approver)
    result = RUNNER.invoke(app, ["approver", "show", "--json"])
    assert result.exit_code == 0, result.stdout
    assert signing_kit.fingerprint in result.stdout  # fingerprints are public and must not be masked
    _assert_clean(result.stdout)


@pytest.mark.parametrize("args", [["cr", "show", SECRET, "--json"], ["show", SECRET, "--json"]])
def test_error_envelope_does_not_echo_a_secret_typed_as_an_argument(workspace: Path, args: list[str]) -> None:
    result = RUNNER.invoke(app, args)
    assert result.exit_code != 0
    assert '"ok": false' in result.stdout.lower() or "error" in result.stdout.lower()
    _assert_clean(result.stdout)
