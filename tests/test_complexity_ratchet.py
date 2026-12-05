"""Req 14.3, 14.4, 23.1: the complexity ratchet and its baseline (design D20)."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "complexity_ratchet.py"

_spec = importlib.util.spec_from_file_location("complexity_ratchet", SCRIPT)
assert _spec is not None and _spec.loader is not None
ratchet = importlib.util.module_from_spec(_spec)
sys.modules["complexity_ratchet"] = ratchet
_spec.loader.exec_module(ratchet)

LIMIT = 15
BASE = {
    ("luna/a.py", "big"): {"file": "luna/a.py", "function": "big", "complexity": 21, "branches": 20, "statements": None},
    ("luna/a.py", "wide"): {"file": "luna/a.py", "function": "wide", "complexity": 9, "branches": None, "statements": 59},
}


def test_new_function_over_threshold_fails() -> None:
    problems = ratchet.compare({("luna/b.py", "fresh"): {"C901": 16}}, BASE, LIMIT)
    assert len(problems) == 1
    assert "luna/b.py::fresh" in problems[0]
    assert "new function" in problems[0]


def test_baseline_function_increase_fails() -> None:
    assert ratchet.compare({("luna/a.py", "big"): {"C901": 22}}, BASE, LIMIT)
    assert ratchet.compare({("luna/a.py", "big"): {"PLR0912": 21}}, BASE, LIMIT)
    assert ratchet.compare({("luna/a.py", "wide"): {"PLR0915": 60}}, BASE, LIMIT)


def test_baseline_function_may_not_start_exceeding_a_metric_it_met_at_baseline() -> None:
    # `big` had no statement count over the limit at the baseline commit; 51 > 50 is a new breach.
    assert ratchet.compare({("luna/a.py", "big"): {"PLR0915": 51}}, BASE, LIMIT)
    # `wide` was within the complexity limit (9); 16 > 15 is a new breach.
    assert ratchet.compare({("luna/a.py", "wide"): {"C901": 16}}, BASE, LIMIT)


@pytest.mark.parametrize(
    "current",
    [
        {},
        {("luna/a.py", "big"): {"C901": 21, "PLR0912": 20}},
        {("luna/a.py", "big"): {"C901": 18, "PLR0912": 14}},
        {("luna/a.py", "wide"): {"PLR0915": 59}},
    ],
    ids=["nothing", "equal", "lower", "equal_statements"],
)
def test_equal_or_lower_complexity_passes(current) -> None:
    assert ratchet.compare(current, BASE, LIMIT) == []


def test_ruff_is_run_with_ignore_noqa() -> None:
    assert '"--ignore-noqa"' in SCRIPT.read_text(encoding="utf-8")


def test_noqa_on_new_function_does_not_hide_it(tmp_path: Path) -> None:
    branches = "\n".join(f"    if x == {i}:\n        return {i}" for i in range(17))
    source = f"def hidden(x):  # noqa: C901, PLR0912\n{branches}\n    return -1\n"
    (tmp_path / "luna").mkdir()
    (tmp_path / "luna" / "mod.py").write_text(source, encoding="utf-8")
    found = ratchet.measure(tmp_path, LIMIT)
    assert ("luna/mod.py", "hidden") in found
    assert found[("luna/mod.py", "hidden")]["C901"] > LIMIT
    assert ratchet.compare(found, BASE, LIMIT), "a `# noqa` must not let a new function through"


def test_repo_passes_ratchet_against_committed_baseline() -> None:
    # cũ → mới (task 28.1): cũ tên `test_script_passes_on_the_repository_tree`; nội dung giữ nguyên, đổi tên theo tasks.md.
    # Chạy script bằng tiến trình con trên cây làm việc: không hàm nào trong complexity-baseline.json tăng so với 9ed70d2.
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=REPO, capture_output=True, text=True, check=False, encoding="utf-8"
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "complexity ratchet: ok" in proc.stdout


# ---- baseline file (18.2) ---------------------------------------------------------------


def _baseline() -> dict:
    return json.loads((REPO / "complexity-baseline.json").read_text(encoding="utf-8"))


def test_baseline_lists_function_file_and_complexity() -> None:
    data = _baseline()
    assert data["thresholds"]["C901"] == 15
    assert data["functions"], "baseline must not be empty"
    for entry in data["functions"]:
        assert entry["file"].startswith("luna/")
        assert entry["function"]
        assert isinstance(entry["complexity"], int)
    # The C901 offenders at 9ed70d2 are all present.
    over = {(e["file"], e["function"]) for e in data["functions"] if e["complexity"] > 15}
    assert ("luna/cli.py", "show") in over
    assert ("luna/core/kb/retrieval.py", "build_context_pack") in over
    assert len(over) == 7


def test_every_c901_noqa_is_in_baseline() -> None:
    baseline = ratchet.load_baseline()
    pattern = re.compile(r"#\s*noqa:[^#\n]*\b(C901|PLR0912|PLR0915)\b")
    offenders = []
    for path in sorted((REPO / "luna").rglob("*.py")):
        names = ratchet._qualified_names(path)
        rel = path.relative_to(REPO).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if pattern.search(line) and (rel, names.get(lineno)) not in baseline:
                offenders.append(f"{rel}:{lineno}")
    assert offenders == [], f"noqa for a complexity rule on a function that is not in the baseline: {offenders}"
