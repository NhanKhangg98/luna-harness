"""Package metadata: runtime dependencies Luna imports are declared with a cap."""
from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def _runtime_dependencies() -> list[str]:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    return list(data["project"]["dependencies"])


def test_cryptography_declared_with_major_cap() -> None:
    """2.12 / D1: cryptography is a declared runtime dependency, pinned `>=42,<52`."""
    specs = [d for d in _runtime_dependencies() if re.match(r"^cryptography\b", d)]
    assert specs == ["cryptography>=42,<52"]


def _dev_extra() -> list[str]:
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    return list(data["project"]["optional-dependencies"]["dev"])


def test_mypy_declared_in_dev_extra() -> None:
    """13.1 / D19: mypy is declared in the dev extra with a major cap and configured."""
    specs = [d for d in _dev_extra() if re.match(r"^mypy\b", d)]
    assert specs == ["mypy>=1.10,<3"]
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    assert data["tool"]["mypy"]["ignore_missing_imports"] is True

def test_hypothesis_declared_in_dev_extra() -> None:
    """16.1 / D22: hypothesis is declared in the dev extra with a major cap."""
    specs = [d for d in _dev_extra() if re.match(r"^hypothesis\b", d)]
    assert specs == ["hypothesis>=6,<7"]

def test_every_runtime_dependency_has_major_cap() -> None:
    """17.1 / D23: every runtime dependency (and the `mcp` extra) is declared with an upper bound."""
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    specs = _runtime_dependencies() + list(data["project"]["optional-dependencies"]["mcp"])
    uncapped = [s for s in specs if not re.search(r"<\s*\d", s)]
    assert uncapped == [], f"no upper bound: {uncapped}"


# ---- 17.2, 17.3: what is declared is what is imported (Option A of the Owner, 2026-12-04) --------
REPO = PYPROJECT.parent
# import name -> distribution name, for the packages whose two names differ
DIST_OF_MODULE = {"yaml": "pyyaml", "dotenv": "python-dotenv", "pydantic_settings": "pydantic-settings"}
# Runtime dependencies that `luna/` does not import, each with the reason it is still declared.
NOT_IMPORTED_BUT_NEEDED = {
    # cũ → mới (task 24.1): cũ có hai ngoại lệ (pydantic-settings, uvicorn); mới còn một, vì
    # luna/settings.py import pydantic_settings (khoảng trống thứ tự (a) đã đóng).
    # `luna test-live main:app` starts the target as `python -m uvicorn`; checked in the test below.
    "uvicorn": "started as a subprocess by luna/execution/lifecycle/runtime.py",
}


def _dist_name(spec: str) -> str:
    return re.split(r"[<>=!~ ;\[]", spec, maxsplit=1)[0].strip().lower().replace("_", "-")


def _top_level_imports(root: Path) -> set[str]:
    import ast

    found: set[str] = set()
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.Import):
                found.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.add(node.module.split(".")[0])
    return found


def _imported_distributions(root: Path) -> set[str]:
    return {DIST_OF_MODULE.get(m, m).lower().replace("_", "-") for m in _top_level_imports(root)}


def test_runtime_dependencies_are_imported_by_luna() -> None:
    imported = _imported_distributions(REPO / "luna")
    unused = {
        _dist_name(spec) for spec in _runtime_dependencies()
    } - imported - set(NOT_IMPORTED_BUT_NEEDED)
    assert unused == set(), f"declared at runtime but never imported by luna/: {sorted(unused)}"


def test_the_exception_is_still_real() -> None:
    """An exception that stopped being true must be removed, not left behind."""
    declared = {_dist_name(spec) for spec in _runtime_dependencies()}
    assert set(NOT_IMPORTED_BUT_NEEDED) <= declared
    imported = _imported_distributions(REPO / "luna")
    assert not (set(NOT_IMPORTED_BUT_NEEDED) & imported), "now imported: drop it from NOT_IMPORTED_BUT_NEEDED"
    runtime = (REPO / "luna" / "execution" / "lifecycle" / "runtime.py").read_text(encoding="utf-8")
    assert '"-m", "uvicorn"' in runtime, "uvicorn is no longer started by test-live"


def test_third_party_imports_of_luna_are_declared() -> None:
    declared = {_dist_name(spec) for spec in _runtime_dependencies()}
    declared |= {_dist_name(s) for s in tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["optional-dependencies"]["mcp"]}
    stdlib = set(sys.stdlib_module_names)
    third_party = {
        m for m in _top_level_imports(REPO / "luna") if m not in stdlib and m != "luna"
    }
    # Names that only appear inside generated training scripts or optional hardware extras are not imports
    # of the package itself; the AST scan only sees real import statements, so none are expected here.
    missing = {DIST_OF_MODULE.get(m, m).lower().replace("_", "-") for m in third_party} - declared
    assert missing == set(), f"imported by luna/ but not declared: {sorted(missing)}"


def test_examples_only_packages_live_in_examples_extra() -> None:
    """17.3: a package that only `examples/` imports goes to an `examples` extra, not to the runtime
    dependencies. Today `examples/` imports nothing outside the standard library and `luna`, so no
    `examples` extra exists; the day an example needs one, this test says where it goes."""
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    extras = data["project"]["optional-dependencies"]
    stdlib = set(sys.stdlib_module_names)
    example_only = {
        DIST_OF_MODULE.get(m, m).lower().replace("_", "-")
        for m in _top_level_imports(REPO / "examples")
        if m not in stdlib and m != "luna"
    } - _imported_distributions(REPO / "luna")
    declared_in_examples = {_dist_name(s) for s in extras.get("examples", [])}
    runtime = {_dist_name(s) for s in _runtime_dependencies()}
    assert example_only <= declared_in_examples, f"add to the `examples` extra: {sorted(example_only)}"
    assert not (example_only & runtime), "examples-only packages must not be runtime dependencies"


def test_fastapi_is_not_declared() -> None:
    """17.2: nothing imports fastapi. `test_live_execution` and `test_quality_guards` mention it only
    inside source-code strings that the scanner under test reads; the live tests use http.server."""
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    everywhere = _runtime_dependencies() + [s for group in data["project"]["optional-dependencies"].values() for s in group]
    assert "fastapi" not in {_dist_name(s) for s in everywhere}
    for root in ("luna", "tests", "scripts", "examples"):
        assert "fastapi" not in _imported_distributions(REPO / root), root


def test_pyyaml_is_not_declared() -> None:
    """17.2: no file imports yaml, so pyyaml is not a dependency."""
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    everywhere = _runtime_dependencies() + [s for group in data["project"]["optional-dependencies"].values() for s in group]
    assert "pyyaml" not in {_dist_name(s) for s in everywhere}
    for root in ("luna", "tests", "scripts", "examples"):
        assert "pyyaml" not in _imported_distributions(REPO / root), root
