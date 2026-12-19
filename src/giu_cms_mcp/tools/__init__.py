"""MCP tools. `register_tools` adds them all to a server."""

from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.tools import courses


def register_tools(server: GiuServer) -> None:
    """Add every tool to `server`."""
    courses.register(server)
