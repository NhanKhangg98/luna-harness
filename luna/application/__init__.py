"""Application layer: the operations Luna_CLI and Luna_MCP_Server both offer, implemented once (Requirement 20, D26).

Adapters (`luna.cli`, `luna.adapters.mcp`) parse input, call a service here and render the result.
This package imports `luna.core` and `luna.settings` only; it never imports an adapter, so a third
channel (Web, Slack) can reuse it unchanged.
"""

from luna.application.container import (
    Container,
    build_container,
    create_session_storage,
    create_ticket_storage,
)

__all__ = ["Container", "build_container", "create_session_storage", "create_ticket_storage"]
