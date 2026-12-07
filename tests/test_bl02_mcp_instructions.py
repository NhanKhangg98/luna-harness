"""BL-02: the instructions the MCP server gives an agent describe the current Type-1 mechanism."""

from __future__ import annotations

from pathlib import Path

from luna.adapters.mcp.server import MCP_INSTRUCTIONS, TYPE1_MCP_GUIDANCE, create_mcp_server


def test_instructions_no_longer_send_the_agent_to_the_cli() -> None:
    assert "via CLI" not in MCP_INSTRUCTIONS
    assert "luna cr approve" not in MCP_INSTRUCTIONS
    assert "luna approve" not in MCP_INSTRUCTIONS


def test_instructions_say_type1_approval_is_never_accepted_over_mcp() -> None:
    assert "Type-1 approval is never accepted over MCP." in MCP_INSTRUCTIONS


def test_instructions_carry_the_same_report_and_stop_text_as_the_denial() -> None:
    assert TYPE1_MCP_GUIDANCE in MCP_INSTRUCTIONS
    assert "stop there" in MCP_INSTRUCTIONS


def test_instructions_keep_the_tool_count_and_the_kb_write_ban() -> None:
    assert "these 8 tools" in MCP_INSTRUCTIONS
    assert "KB writes are forbidden over MCP." in MCP_INSTRUCTIONS


def test_server_hands_exactly_these_instructions_to_the_agent(tmp_path: Path) -> None:
    assert create_mcp_server(str(tmp_path)).instructions == MCP_INSTRUCTIONS
