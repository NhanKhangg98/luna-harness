"""Security boundaries and structured response helpers for Luna MCP Server.

Addresses Pain Points:
- T-03: MCP server path traversal, symlink escape, and SSRF/scheme confusion.
- S-02: Tool poisoning mitigation via static descriptions and structured envelopes.
- S-05 / D-01: ZeroTrustDLP redaction of secrets/PII before returning any MCP response.
- V-02: Eliminate silent failures by returning structured JSON error codes & hints.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from luna.core.errors import REASON_OUTSIDE_WORKSPACE, InvalidInputError, WorkspaceAccessDeniedError
from luna.core.security.dlp import ZeroTrustDLP, sanitize_data

URI_SCHEME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


class WorkspaceGuard:
    """Enforces strict workspace_root confinement on all filesystem inputs (T-03)."""

    def __init__(self, workspace_root: Path | str) -> None:
        root = Path(workspace_root).resolve()
        if not root.is_dir():
            raise InvalidInputError(f"Workspace root does not exist or is not a directory: {root}")
        self.workspace_root = root

    def resolve_path(
        self,
        user_path: str,
        *,
        must_exist: bool = True,
        allowed_suffixes: tuple[str, ...] | None = None,
        expect_dir: bool = False,
    ) -> Path:
        """Resolves a path strictly within workspace_root, rejecting traversal and symlink escapes."""
        if not user_path or not user_path.strip():
            raise WorkspaceAccessDeniedError("Path cannot be empty.")

        cleaned = user_path.strip()
        if "\x00" in cleaned:
            raise WorkspaceAccessDeniedError("Path contains null byte.")
        if URI_SCHEME_PATTERN.match(cleaned):
            raise WorkspaceAccessDeniedError(f"URI schemes are forbidden in local workspace paths: '{cleaned}'.")

        raw_path = Path(cleaned)
        candidate = raw_path if raw_path.is_absolute() else (self.workspace_root / raw_path)

        # Resolve symlinks and relative segments (.., .)
        resolved = candidate.resolve()
        if not resolved.is_relative_to(self.workspace_root):
            raise WorkspaceAccessDeniedError(
                f"Access denied (T-03): Path '{user_path}' resolves outside workspace_root '{self.workspace_root}'.",
                details={
                    "reason": REASON_OUTSIDE_WORKSPACE,
                    "path": user_path,
                    "workspace_root": str(self.workspace_root),
                },
            )

        if must_exist and not resolved.exists():
            raise WorkspaceAccessDeniedError(f"Target path does not exist inside workspace: '{user_path}'.")

        if expect_dir:
            if must_exist and not resolved.is_dir():
                raise WorkspaceAccessDeniedError(f"Expected a directory inside workspace: '{user_path}'.")
        else:
            if must_exist and not resolved.is_file():
                raise WorkspaceAccessDeniedError(f"Expected a file inside workspace: '{user_path}'.")

        if allowed_suffixes is not None and resolved.suffix.lower() not in allowed_suffixes:
            allowed_str = ", ".join(allowed_suffixes)
            raise WorkspaceAccessDeniedError(
                f"Unsupported file type '{resolved.suffix or '(none)'}'. Allowed: {allowed_str}."
            )

        return resolved


def sanitize_for_mcp(value: Any, dlp: ZeroTrustDLP) -> Any:
    """Recursively sanitizes strings with ZeroTrustDLP before leaving the MCP server.

    Kept as a name for existing callers; delegates to the core `sanitize_data` (D14)."""
    return sanitize_data(value, dlp)


def mcp_ok(data: Any, dlp: ZeroTrustDLP | None = None) -> str:
    """Builds a DLP-sanitized structured JSON success envelope."""
    active_dlp = dlp or ZeroTrustDLP()
    clean_data = sanitize_for_mcp(data, active_dlp)
    return json.dumps({"ok": True, "data": clean_data, "error": None}, ensure_ascii=False)


def mcp_error(
    code: str,
    message: str,
    *,
    hint: str = "",
    dlp: ZeroTrustDLP | None = None,
    fields: dict[str, Any] | None = None,
) -> str:
    """Builds a DLP-sanitized structured JSON error envelope (no raw tracebacks — V-02).

    `fields` adds structured keys to the error object (e.g. checkpoint_id, status)."""
    active_dlp = dlp or ZeroTrustDLP()
    error: dict[str, Any] = {
        "code": code,
        "message": active_dlp.sanitize(message).clean_text,
        "hint": active_dlp.sanitize(hint).clean_text if hint else "",
    }
    for key, value in (fields or {}).items():
        if key not in error:
            error[key] = sanitize_for_mcp(value, active_dlp)
    payload = {"ok": False, "data": None, "error": error}
    return json.dumps(payload, ensure_ascii=False)
