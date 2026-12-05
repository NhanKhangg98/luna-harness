"""Requirement 18.2 to 18.5: the Import_Contract is declared, holds on the repo, and fails on a violation."""

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
LUNA = REPO / "luna"
LINT_CODE = "from importlinter.cli import lint_imports_command; lint_imports_command()"


def _config() -> dict:
    return tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))


def _contracts() -> dict[str, dict]:
    contracts = _config()["tool"]["importlinter"]["contracts"]
    return {c["name"]: c for c in contracts}


def _other_top_level_names() -> set[str]:
    names = {p.name for p in LUNA.iterdir() if p.is_dir() and (p / "__init__.py").is_file()}
    names |= {p.stem for p in LUNA.glob("*.py") if p.stem != "__init__"}
    return {f"luna.{n}" for n in names}


def _run_lint(cwd: Path, package_root: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    if package_root is not None:
        env["PYTHONPATH"] = str(package_root)
    return subprocess.run(
        [sys.executable, "-c", LINT_CODE],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )


def test_contracts_are_declared() -> None:
    config = _config()
    assert config["tool"]["importlinter"]["root_package"] == "luna"
    contracts = _contracts()
    assert len(contracts) == 3
    assert all(c["type"] == "forbidden" for c in contracts.values())

    core = next(c for n, c in contracts.items() if "18.2" in n)
    assert core["source_modules"] == ["luna.core"]
    # Every other top-level package or module must be forbidden: a new package cannot slip past.
    assert set(core["forbidden_modules"]) == _other_top_level_names() - {"luna.core"}

    layers = next(c for n, c in contracts.items() if "18.3" in n)
    assert set(layers["source_modules"]) == {"luna.phases", "luna.agents"}
    assert layers["forbidden_modules"] == ["luna.adapters"]

    adapters = next(c for n, c in contracts.items() if "18.4" in n)
    assert adapters["source_modules"] == ["luna.adapters"]
    assert adapters["forbidden_modules"] == ["luna.agents"]


def test_import_linter_is_a_capped_dev_dependency() -> None:
    dev = _config()["project"]["optional-dependencies"]["dev"]
    entry = next(d for d in dev if d.startswith("import-linter"))
    assert "<3" in entry


def test_lint_imports_passes_on_repo() -> None:
    proc = _run_lint(REPO)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "3 kept, 0 broken" in proc.stdout


# (contract marker, package directory that gets the violating module, violating import line)
_VIOLATIONS = [
    ("18.2", "core", "from luna.agents import base  # noqa: F401"),
    ("18.2", "core", "import luna.cli  # noqa: F401"),
    ("18.3", "phases", "from luna.adapters.llm import gemini  # noqa: F401"),
    ("18.3", "agents", "from luna.adapters.llm.gemini import GeminiProvider  # noqa: F401"),
    ("18.4", "adapters", "from luna.agents.base import BaseAgent  # noqa: F401"),
]


@pytest.mark.parametrize(("marker", "package", "line"), _VIOLATIONS)
def test_violating_import_makes_lint_imports_fail(
    tmp_path: Path, marker: str, package: str, line: str
) -> None:
    shutil.copytree(LUNA, tmp_path / "luna", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(REPO / "pyproject.toml", tmp_path / "pyproject.toml")
    (tmp_path / "luna" / package / "_violation.py").write_text(line + "\n", encoding="utf-8")

    proc = _run_lint(tmp_path, package_root=tmp_path)
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, out
    broken = [ln for ln in out.splitlines() if marker in ln and "BROKEN" in ln]
    assert broken, out
    assert f"luna.{package}._violation" in out


def test_indirect_path_through_another_package_is_also_caught(tmp_path: Path) -> None:
    """`forbidden` contracts follow chains: agents -> capability -> adapters still fails (18.3, 18.5)."""
    shutil.copytree(LUNA, tmp_path / "luna", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(REPO / "pyproject.toml", tmp_path / "pyproject.toml")
    (tmp_path / "luna" / "capability" / "_hop.py").write_text(
        "from luna.adapters.llm import gemini  # noqa: F401\n", encoding="utf-8"
    )
    (tmp_path / "luna" / "agents" / "_via_capability.py").write_text(
        "from luna.capability import _hop  # noqa: F401\n", encoding="utf-8"
    )
    proc = _run_lint(tmp_path, package_root=tmp_path)
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0, out
    assert any("18.3" in ln and "BROKEN" in ln for ln in out.splitlines()), out
