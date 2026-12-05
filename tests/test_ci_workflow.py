"""Kiá»ƒm workflow CI báº±ng vÄƒn báº£n (khÃ´ng cáº§n thÆ° viá»‡n YAML) â€” YÃªu cáº§u 12 (D18)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"


def _text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _pos(needle: str) -> int:
    text = _text()
    idx = text.find(needle)
    assert idx >= 0, f"workflow thiáº¿u: {needle!r}"
    return idx


def test_matrix_has_ubuntu_windows_py311_py312():
    text = _text()
    assert "os: [ubuntu-latest, windows-latest]" in text
    assert 'python-version: ["3.11", "3.12"]' in text


def test_triggers_on_push_and_pull_request():
    text = _text()
    on_block = text.split("jobs:")[0]
    assert "push:" in on_block
    assert "pull_request:" in on_block


def test_installs_dev_extra_into_fresh_venv():
    text = _text()
    assert "python -m venv .venv" in text
    assert 'pip install -e ".[dev]"' in text
    assert _pos("python -m venv .venv") < _pos('pip install -e ".[dev]"')


def test_steps_run_in_order_lint_typecheck_tests_smoke():
    order = [
        'pip install -e ".[dev]"',
        "ruff check luna tests",
        "mypy luna",
        "pytest --cov=luna",
        "luna.cli --help",
    ]
    positions = [_pos(item) for item in order]
    assert positions == sorted(positions)
    assert _pos("luna.cli version") > _pos("luna.cli --help")


def test_coverage_gate_is_76():
    assert "--cov=luna --cov-fail-under=76" in _text()


def test_windows_smoke_forces_cp1252():
    text = _text()
    assert "chcp 1252" in text
    assert "PYTHONIOENCODING=cp1252" in text
    win_step = text.split("Smoke test (Windows, code page 1252)")[1]
    assert "shell: cmd" in win_step
    assert "luna.cli --help" in win_step and "luna.cli version" in win_step


def test_help_and_version_exit_zero_under_cp1252():
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "cp1252"
    env.pop("PYTHONUTF8", None)
    for args in (["--help"], ["version"]):
        proc = subprocess.run(
            [sys.executable, "-m", "luna.cli", *args],
            cwd=REPO,
            env=env,
            capture_output=True,
            timeout=120,
            check=False,
        )
        assert proc.returncode == 0, (args, proc.stderr.decode("cp1252", "replace"))

def test_ci_runs_complexity_ratchet():
    text = _text()
    assert 'scripts/complexity_ratchet.py' in text
    assert _pos("ruff check luna tests") < _pos("scripts/complexity_ratchet.py") < _pos("mypy luna")

def test_job_level_env_does_not_use_runner_context():
    """The `runner` context exists only inside steps; at job level GitHub rejects the whole file
    ("Unrecognized named-value: 'runner'"), as seen on run 47305806729 of ci/github-actions."""
    text = _text()
    job_block = text.split("    steps:")[0].split("jobs:")[1]
    env_block = job_block.split("    env:")[1]
    assert "runner." not in env_block
    assert "matrix.os == 'windows-latest'" in env_block


def test_failing_tests_are_reported_as_annotations():
    """Job logs need a sign-in; check-run annotations are readable without one."""
    text = _text()
    step = text.split("Report failing tests as annotations")[1].split("- name:")[0]
    assert "if: failure()" in step
    assert "::error" in step and "pytest-output.txt" in step
    assert "tee pytest-output.txt" in text and "set -o pipefail" in text


def test_ci_runs_import_contract():
    text = _text()
    assert "Import contract (import-linter)" in text
    assert "lint_imports_command" in text
    assert _pos("mypy luna") < _pos("lint_imports_command") < _pos("pytest --cov=luna")
