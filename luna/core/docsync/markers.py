"""Marker parser for `<!-- LUNA:SYNC:START id=x -->` ... `<!-- LUNA:SYNC:END id=x -->` regions.

Fail-closed: missing/nested/duplicate/mismatched markers raise DocSyncError.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from luna.core.docsync.models import DocSyncError

_ID = r"[A-Za-z0-9_.-]+"
_START = re.compile(rf"^\s*<!--\s*LUNA:SYNC:START\s+id=({_ID})\s*-->\s*$")
_END = re.compile(rf"^\s*<!--\s*LUNA:SYNC:END\s+id=({_ID})\s*-->\s*$")
_LOOSE = re.compile(r"LUNA:SYNC:(START|END)")


@dataclass(frozen=True)
class Region:
    marker_id: str
    start_line: int  # 1-based line of START marker
    end_line: int  # 1-based line of END marker
    body_start: int  # char offset right after START line
    body_end: int  # char offset at beginning of END line
    body: str


def parse_regions(text: str) -> list[Region]:
    """Parse all marker regions. Raises DocSyncError(kind='marker_error') on any malformation."""
    regions: list[Region] = []
    seen: set[str] = set()
    open_id: str | None = None
    open_line = 0
    open_offset = 0
    offset = 0

    for lineno, raw in enumerate(text.splitlines(keepends=True), start=1):
        line = raw.rstrip("\r\n")
        start_m = _START.match(line)
        end_m = _END.match(line)

        if _LOOSE.search(line) and not (start_m or end_m):
            raise DocSyncError("marker_error", f"line {lineno}: malformed LUNA:SYNC marker")

        if start_m:
            if open_id is not None:
                raise DocSyncError(
                    "marker_error", f"line {lineno}: nested START '{start_m.group(1)}' inside '{open_id}'"
                )
            if start_m.group(1) in seen:
                raise DocSyncError("marker_error", f"line {lineno}: duplicate marker id '{start_m.group(1)}'")
            open_id, open_line, open_offset = start_m.group(1), lineno, offset + len(raw)
        elif end_m:
            if open_id is None:
                raise DocSyncError("marker_error", f"line {lineno}: END '{end_m.group(1)}' without START")
            if end_m.group(1) != open_id:
                raise DocSyncError(
                    "marker_error", f"line {lineno}: END '{end_m.group(1)}' does not match START '{open_id}'"
                )
            regions.append(
                Region(open_id, open_line, lineno, open_offset, offset, text[open_offset:offset])
            )
            seen.add(open_id)
            open_id = None
        offset += len(raw)

    if open_id is not None:
        raise DocSyncError("marker_error", f"line {open_line}: START '{open_id}' has no END")
    return regions


def normalize(body: str) -> str:
    """Normalize EOL/trailing whitespace/outer blank lines for comparison only."""
    lines = [ln.rstrip() for ln in body.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(lines).strip("\n")


def replace_regions(text: str, rendered: dict[str, str]) -> str:
    """Return text with ONLY marker bodies for ids in `rendered` replaced. Bytes outside untouched.

    Preserves the file's dominant EOL style.
    """
    eol = "\r\n" if "\r\n" in text else "\n"
    out: list[str] = []
    cursor = 0
    for region in parse_regions(text):
        if region.marker_id not in rendered:
            continue
        new_body = normalize(rendered[region.marker_id]).replace("\n", eol) + eol
        out.append(text[cursor : region.body_start])
        out.append(new_body)
        cursor = region.body_end
    out.append(text[cursor:])
    return "".join(out)
