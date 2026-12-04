"""Req 13.4: every `# type: ignore` in luna/ names an error code and gives a reason."""

from __future__ import annotations

import io
import re
import tokenize
from pathlib import Path

LUNA = Path(__file__).resolve().parent.parent / "luna"
IGNORE = re.compile(r"#\s*type:\s*ignore\b")
WELL_FORMED = re.compile(r"#\s*type:\s*ignore\[[a-z][a-z0-9-]*(?:,\s*[a-z][a-z0-9-]*)*\]\s+#\s*\S.{3,}")


def _ignore_comments() -> list[tuple[str, int, str]]:
    found: list[tuple[str, int, str]] = []
    for path in sorted(LUNA.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT and IGNORE.search(tok.string):
                found.append((path.relative_to(LUNA.parent).as_posix(), tok.start[0], tok.string))
    return found


def test_every_type_ignore_has_error_code_and_reason() -> None:
    bad = [(f, n, c) for f, n, c in _ignore_comments() if not WELL_FORMED.search(c)]
    assert bad == [], f"type: ignore thiếu mã lỗi hoặc lý do: {bad}"


def test_checker_recognises_malformed_comments() -> None:
    assert not WELL_FORMED.search("# type: ignore")
    assert not WELL_FORMED.search("# type: ignore[attr-defined]")
    assert not WELL_FORMED.search("# type: ignore  # because")
    assert WELL_FORMED.search("# type: ignore[attr-defined]  # POSIX-only API")
