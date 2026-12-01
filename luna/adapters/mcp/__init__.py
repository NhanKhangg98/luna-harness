"""MCP (Model Context Protocol) Adapter for LUNA-HARNESS.

Exposes Luna's deterministic governance & verification control plane to IDE Agents
(Antigravity, Claude Code, Cursor) over local `stdio` transport with strict
workspace confinement (T-03), minimal tool surface (T-01), DLP redaction (S-05),
and human-in-the-loop protection for Type-1 Change Requests (A-01).
"""

from .security import WorkspaceGuard, mcp_error, mcp_ok, sanitize_for_mcp
from .server import LunaMCPService, create_mcp_server, run_stdio_server

__all__ = [
    "LunaMCPService",
    "WorkspaceGuard",
    "create_mcp_server",
    "mcp_error",
    "mcp_ok",
    "run_stdio_server",
    "sanitize_for_mcp",
]
