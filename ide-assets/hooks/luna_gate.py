#!/usr/bin/env python3
"""Turns a failing Luna command into the blocking signal of an IDE hook (Requirement 28.4).

Luna exits 1 when a gate fails. Claude Code only blocks on exit code 2, so a hook cannot call Luna directly.
This script, standard library only and the same on Windows, macOS and Linux:

1. reads the hook payload (JSON) from stdin;
2. decides whether the check applies (a test-directory path for `--check tests`; changed `.py` files for
   `--check break`);
3. runs the Luna command;
4. if it exits non-zero, writes the reason to stderr and exits with the code that blocks in that IDE and event.

Usage in a hook:  python ide-assets/hooks/luna_gate.py --ide claude --event PreToolUse --check tests --test-dir tests

Samples only: whether a hook takes effect depends on the IDE that runs it (see ide-assets/README.md).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from typing import Any, TextIO

#: Exit code that blocks the agent action, per (IDE, event). Kiro `Stop`: 1 keeps the agent working (design V7);
#: the Kiro codes are confirmed by running the sample hooks in Kiro IDE (task 34.6).
BLOCKING_EXIT: dict[tuple[str, str], int] = {
    ("claude", "PreToolUse"): 2,
    ("claude", "PostToolUse"): 2,
    ("claude", "Stop"): 2,
    ("kiro", "PreToolUse"): 2,
    ("kiro", "PostFileSave"): 2,
    ("kiro", "Stop"): 1,
}
_PATH_KEYS = ("file_path", "filePath", "path", "file")
LUNA_CMD_ENV = "LUNA_GATE_LUNA_CMD"  # JSON list that replaces the `luna` executable (used by the tests)

Runner = Callable[..., Any]


def iter_paths(value: object) -> Iterator[str]:
    """Every string stored under a path-like key anywhere in the hook payload."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in _PATH_KEYS and isinstance(item, str):
                yield item
            else:
                yield from iter_paths(item)
    elif isinstance(value, list):
        for item in value:
            yield from iter_paths(item)


def in_test_dir(path: str, test_dir: str) -> bool:
    """True when `path` sits under a directory named like the last part of `test_dir` (either slash accepted)."""
    parts = path.replace("\\", "/").split("/")
    wanted = test_dir.replace("\\", "/").strip("/").split("/")[-1]
    return wanted in parts[:-1]


def luna_command() -> list[str]:
    override = os.environ.get(LUNA_CMD_ENV)
    if override:
        command = json.loads(override)
        return [str(part) for part in command]
    found = shutil.which("luna")
    return [found] if found else [sys.executable, "-m", "luna.cli"]


def _capture(run: Runner, command: list[str]) -> Any:
    """Runs `command` and decodes its output as UTF-8 (never the console code page).

    Found in the Kiro IDE trial (task 34.6): on Windows `text=True` alone decodes with cp1252, and Luna's Vietnamese
    output raised UnicodeDecodeError in the reader thread. The child is also told to write UTF-8.
    """
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    return run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, check=False)


def changed_python_files(run: Runner) -> list[str]:
    """`.py` files changed since HEAD, from `git diff`; empty when git is unavailable or nothing changed."""
    try:
        done = _capture(run, ["git", "-c", "core.quotepath=off", "diff", "--name-only", "HEAD"])
    except OSError:
        return []
    if done.returncode != 0:
        return []
    return [name for name in done.stdout.splitlines() if name.endswith(".py") and os.path.isfile(name)]


def _commands(ns: argparse.Namespace, payload: object, run: Runner) -> list[list[str]]:
    base = luna_command()
    if ns.check == "tests":
        paths = list(iter_paths(payload))
        # No path in the payload: cannot prove the edit is outside the test tree, so the check still runs.
        if paths and not any(in_test_dir(path, ns.test_dir) for path in paths):
            return []
        return [[*base, "verify-tests", "verify", ns.test_dir]]
    return [[*base, "break", name] for name in changed_python_files(run)]


def run_gate(
    argv: Sequence[str],
    stdin_text: str,
    *,
    run: Runner = subprocess.run,
    stderr: TextIO | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--ide", choices=("claude", "kiro"), required=True)
    parser.add_argument("--event", required=True, help="Hook event name, e.g. PreToolUse, PostToolUse, PostFileSave, Stop")
    parser.add_argument("--check", choices=("tests", "break"), default="tests")
    parser.add_argument("--test-dir", default="tests")
    ns = parser.parse_args(list(argv))
    err = stderr if stderr is not None else sys.stderr
    try:
        payload = json.loads(stdin_text) if stdin_text.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    if isinstance(payload, dict) and payload.get("stop_hook_active"):
        return 0  # the agent is already continuing because of this hook: never loop
    block = BLOCKING_EXIT.get((ns.ide, ns.event), 2)
    for command in _commands(ns, payload, run):
        try:
            done = _capture(run, command)
        except OSError as exc:
            err.write(f"Luna gate: cannot start {' '.join(command)}: {exc}\n")
            return block
        if done.returncode != 0:
            tail = (done.stdout or "")[-1500:] + (done.stderr or "")[-1500:]
            err.write(f"Luna gate blocked: `{' '.join(command)}` exited with {done.returncode}.\n{tail}\n")
            return block
    return 0


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):  # the IDE payload and our reason text are UTF-8
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    return run_gate(sys.argv[1:], sys.stdin.read())


if __name__ == "__main__":
    sys.exit(main())
