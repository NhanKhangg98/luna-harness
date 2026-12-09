"""Complexity ratchet (Requirement 14.3, 14.4, 23.1; design D20).

Ruff has no per-function baseline, so this script adds one. It runs ruff with
`--ignore-noqa` (a `# noqa` can therefore never hide a function from it) and compares the
functions over a threshold with `complexity-baseline.json`:

* a function over a threshold that is not in the baseline fails;
* a function in the baseline whose C901 complexity, branch count or statement count is now
  larger than the baseline value fails;
* equal or lower values pass.

The baseline lists the functions that were over a threshold at the commit where the work
started (9ed70d2), for the rules C901, PLR0912 and PLR0915.

Usage:
    python scripts/complexity_ratchet.py                       # check the working tree
    python scripts/complexity_ratchet.py --generate <root>     # print a baseline for <root>/luna
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BASELINE = REPO / "complexity-baseline.json"
SCAN_DIRS = ("luna",)  # test code is exempt from these rules (see per-file-ignores in pyproject.toml)
RULES = ("C901", "PLR0912", "PLR0915")
DEFAULT_LIMITS = {"PLR0912": 12, "PLR0915": 50}  # ruff's own defaults
FIELD = {"C901": "complexity", "PLR0912": "branches", "PLR0915": "statements"}
_NUMBERS = re.compile(r"\((\d+) > (\d+)\)")

Key = tuple[str, str]  # (posix path relative to the root, qualified function name)


def configured_max_complexity() -> int:
    data = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    return int(data["tool"]["ruff"]["lint"]["mccabe"]["max-complexity"])


def _run_ruff(root: Path, select: str, max_complexity: int) -> list[dict]:
    dirs = [d for d in SCAN_DIRS if (root / d).is_dir()]
    cmd = [
        sys.executable, "-m", "ruff", "check", *dirs,
        "--isolated", "--ignore-noqa", "--select", select,
        "--config", f"lint.mccabe.max-complexity={max_complexity}",
        "--target-version", "py311", "--output-format", "json", "--no-cache",
    ]  # fmt: skip
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, check=False, encoding="utf-8")
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"ruff failed ({proc.returncode}): {proc.stderr.strip()}")
    return json.loads(proc.stdout or "[]")


def _qualified_names(path: Path) -> dict[int, str]:
    """Map the line of every `def` to its qualified name (Class.method, outer.inner)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: dict[int, str] = {}

    def walk(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = f"{prefix}{child.name}"
                names[child.lineno] = qual
                walk(child, qual + ".")
            elif isinstance(child, ast.ClassDef):
                walk(child, f"{prefix}{child.name}.")
            else:
                walk(child, prefix)

    walk(tree, "")
    return names


def measure(root: Path, max_complexity: int | None = None) -> dict[Key, dict[str, int]]:
    """Functions over a threshold under `root`, with their measured values (noqa ignored)."""
    limit = max_complexity if max_complexity is not None else configured_max_complexity()
    found: dict[Key, dict[str, int]] = {}
    cache: dict[Path, dict[int, str]] = {}
    for diag in _run_ruff(root, ",".join(RULES), limit):
        file = Path(diag["filename"])
        names = cache.setdefault(file, _qualified_names(file))
        row = diag["location"]["row"]
        name = names.get(row)
        if name is None:
            raise RuntimeError(f"no function starts at {file}:{row} for {diag['code']}")
        match = _NUMBERS.search(diag["message"])
        if match is None:
            raise RuntimeError(f"cannot read the measured value from: {diag['message']}")
        key = (file.relative_to(root).as_posix(), name)
        found.setdefault(key, {})[diag["code"]] = int(match.group(1))
    return found


def _complexity_of(root: Path, keys: set[Key]) -> dict[Key, int]:
    """McCabe complexity for the given functions, whatever the threshold."""
    result: dict[Key, int] = {}
    cache: dict[Path, dict[int, str]] = {}
    for diag in _run_ruff(root, "C901", 0):
        file = Path(diag["filename"])
        names = cache.setdefault(file, _qualified_names(file))
        key = (file.relative_to(root).as_posix(), names.get(diag["location"]["row"], ""))
        if key in keys:
            result[key] = int(_NUMBERS.search(diag["message"]).group(1))  # type: ignore[union-attr]  # message format is fixed by ruff
    return result


def generate(root: Path) -> dict:
    limit = configured_max_complexity()
    over = measure(root, limit)
    complexity = _complexity_of(root, set(over))
    functions = []
    for (file, name), values in sorted(over.items()):
        entry: dict[str, object] = {"file": file, "function": name, "complexity": complexity[(file, name)]}
        for rule in ("PLR0912", "PLR0915"):
            entry[FIELD[rule]] = values.get(rule)
        functions.append(entry)
    return {
        "thresholds": {"C901": limit, **DEFAULT_LIMITS},
        "functions": functions,
    }


def load_baseline(path: Path = BASELINE) -> dict[Key, dict[str, int | None]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {(e["file"], e["function"]): e for e in data["functions"]}


def compare(current: dict[Key, dict[str, int]], baseline: dict[Key, dict], limit: int) -> list[str]:
    """Return one message per violation; empty list means the ratchet passes."""
    problems: list[str] = []
    for (file, name), values in sorted(current.items()):
        base = baseline.get((file, name))
        if base is None:
            shown = ", ".join(f"{FIELD[r]}={v}" for r, v in sorted(values.items()))
            problems.append(f"{file}::{name}: new function over the threshold ({shown})")
            continue
        for rule, value in sorted(values.items()):
            recorded = base.get(FIELD[rule])
            floor = limit if rule == "C901" else DEFAULT_LIMITS[rule]
            # A value recorded for the baseline commit is the ceiling; a function that was within
            # the limit then (value None, or complexity at or below the limit) may not exceed it now.
            allowed = max(int(recorded), floor) if recorded is not None else floor
            if value > allowed:
                problems.append(f"{file}::{name}: {FIELD[rule]} grew to {value} (baseline {allowed})")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--generate", metavar="ROOT", help="print a baseline for ROOT/luna")
    parser.add_argument("--output", metavar="FILE", help="with --generate: write the baseline to FILE (UTF-8) instead of stdout")
    args = parser.parse_args(argv)
    if args.generate:
        text = json.dumps(generate(Path(args.generate).resolve()), indent=2, ensure_ascii=False) + "\n"
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8", newline="\n")
        else:
            sys.stdout.write(text)
        return 0
    limit = configured_max_complexity()
    problems = compare(measure(REPO, limit), load_baseline(), limit)
    if problems:
        print(f"complexity ratchet: {len(problems)} violation(s)")
        for line in problems:
            print(f"  {line}")
        return 1
    print("complexity ratchet: ok (no function over a threshold outside the baseline, none grew)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
