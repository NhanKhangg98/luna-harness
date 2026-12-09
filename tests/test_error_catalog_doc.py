"""docs/ERRORS.md lists the Error_Catalog exactly (Requirement 22.2, task 27.2)."""

from __future__ import annotations

import re
from pathlib import Path

from tests.test_errors import CLASSES

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "ERRORS.md"
ROW = re.compile(r"^\|\s*`([A-Z][A-Z0-9_]*)`\s*\|\s*(.*?)\s*\|\s*$")


def _sections() -> tuple[dict[str, str], dict[str, str]]:
    """Rows of the domain table and of the adapter-only table, as {code: meaning}."""
    domain: dict[str, str] = {}
    adapter: dict[str, str] = {}
    target = None
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if line.startswith("## Mã miền"):
            target = domain
        elif line.startswith("## Mã do adapter"):
            target = adapter
        elif line.startswith("## "):
            target = None
        match = ROW.match(line)
        if match and target is not None:
            assert match.group(1) not in target, f"{match.group(1)} is listed twice"
            target[match.group(1)] = match.group(2)
    return domain, adapter


def test_documented_codes_match_code_exactly() -> None:
    domain, _ = _sections()
    in_code = {cls.code for cls in CLASSES}
    assert set(domain) == in_code, {
        "in code, not in doc": sorted(in_code - set(domain)),
        "in doc, not in code": sorted(set(domain) - in_code),
    }
    assert list(domain) == sorted(domain), "keep the rows sorted by code"


def test_every_code_has_a_meaning() -> None:
    domain, adapter = _sections()
    for table in (domain, adapter):
        for code, meaning in table.items():
            assert len(meaning) >= 20, f"{code}: the meaning is empty or too short"
            assert not meaning.lower().startswith(("todo", "tbd", "...")), code


def test_adapter_only_codes_are_not_domain_codes() -> None:
    domain, adapter = _sections()
    assert adapter and not set(adapter) & set(domain)


def test_every_literal_code_an_adapter_reports_is_documented() -> None:
    """A code written as a string literal in the CLI or MCP adapters is either a domain code or listed in
    the adapter-only table (so a new literal cannot appear without a line in the document)."""
    domain, adapter = _sections()
    documented = set(domain) | set(adapter)
    literal = re.compile(r'mcp_error\(\s*"([A-Z][A-Z0-9_]+)"|"code":\s*"([A-Z][A-Z0-9_]+)"|\bcode="([A-Z][A-Z0-9_]+)"')
    files = [ROOT / "luna" / "cli.py", *sorted((ROOT / "luna" / "adapters").rglob("*.py")), *sorted((ROOT / "luna" / "application").rglob("*.py"))]
    found: dict[str, str] = {}
    for path in files:
        for match in literal.finditer(path.read_text(encoding="utf-8")):
            code = next(g for g in match.groups() if g)
            found.setdefault(code, path.name)
    assert len(found) >= 8, "the scan found too few codes; the pattern no longer matches the code"
    assert {code: where for code, where in found.items() if code not in documented} == {}


def test_readme_links_to_the_catalog() -> None:
    assert "docs/ERRORS.md" in (ROOT / "README.md").read_text(encoding="utf-8")
