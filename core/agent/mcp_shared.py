# -*- coding: utf-8 -*-
"""What the MCP server built into the plugin shares with the rest of the agent (core/agent/mcp_server.py).

The plugin of FilterMate Cloud has no server of its own (decided on 18/12/2026; scripts/served_stubs.py leaves
mcp_server.py, adapters/agent/native_mcp.py and ui/controllers/agent_mcp_bridge.py out of its copy): what the chat,
the panels and the settings read of it lives here, in both copies. Plain Python, no QGIS.
"""
DEFAULT_PORT = 17823
EXTERNAL_MARK = "[MCP] "  # opens a step of the history made by another application: it cannot be sent again to the chat
NO_UNDO_POINT = "The undo point could not be made, so nothing was done."


def one_line(text: str, limit: int = 400) -> str:
    """``text`` safe to show: one line, short, nothing that reorders the text around it."""
    return " ".join("".join(char if char.isprintable() else " " for char in str(text)).split())[:limit]
