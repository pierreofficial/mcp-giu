"""Every tool carries read-only MCP annotations (T109)."""

import asyncio

from tool_harness import FakeCredentialSource

from giu_cms_mcp.server import create_server


def test_every_registered_tool_is_annotated_read_only() -> None:
    server = create_server(FakeCredentialSource(), lambda _: "unused")
    tools = asyncio.run(server.list_tools())

    assert tools
    for tool in tools:
        hints = tool.annotations
        assert hints is not None, f"{tool.name} has no annotations"
        assert hints.read_only_hint is True, tool.name
        assert hints.destructive_hint is False, tool.name
        assert hints.idempotent_hint is not None, tool.name
        assert hints.open_world_hint is not None, tool.name
