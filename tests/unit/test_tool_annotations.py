"""Every tool carries MCP annotations (T109): read-only, except the Telegram
notification tools, which change only GIU MCP's own settings (T115)."""

import asyncio

from tool_harness import FakeCredentialSource

from giu_cms_mcp.server import create_server

SETTINGS_TOOLS = {"telegram_link", "set_notification_settings"}


def test_every_registered_tool_is_annotated_read_only() -> None:
    server = create_server(FakeCredentialSource(), lambda _: "unused")
    tools = asyncio.run(server.list_tools())

    assert tools
    for tool in tools:
        hints = tool.annotations
        assert hints is not None, f"{tool.name} has no annotations"
        assert hints.read_only_hint is (tool.name not in SETTINGS_TOOLS), tool.name
        assert hints.destructive_hint is False, tool.name
        assert hints.idempotent_hint is not None, tool.name
        assert hints.open_world_hint is not None, tool.name


def test_the_settings_tools_change_nothing_outside_giu_mcp() -> None:
    server = create_server(FakeCredentialSource(), lambda _: "unused")
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}

    for name in SETTINGS_TOOLS:
        hints = tools[name].annotations
        assert hints is not None
        assert hints.open_world_hint is False, name
    link = tools["telegram_link"].annotations
    settings = tools["set_notification_settings"].annotations
    assert link is not None and link.idempotent_hint is False
    assert settings is not None and settings.idempotent_hint is True
