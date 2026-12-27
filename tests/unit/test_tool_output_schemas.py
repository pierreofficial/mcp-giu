"""No tool publishes an output schema, and replies keep their structured copy for
clients that still hold a definition with one (T157)."""

import asyncio
from typing import Any

from fake_cms import FakeCms, Page
from mcp.client import Client
from mcp.types import CallToolResult
from tool_harness import HTML, FakeCredentialSource, dev_server, fixture, text

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.server import GiuServer, create_server

OLD_OUTPUT_SCHEMA = {
    "properties": {"result": {"title": "Result", "type": "string"}},
    "required": ["result"],
    "title": "list_coursesOutput",
    "type": "object",
}
"""What `list_courses` published before T157, as every tool that returns text did."""


def call_with_old_definition(server: GiuServer) -> CallToolResult:
    """Call `list_courses` as a client that listed the tools before T157 does: the
    SDK's client then checks the reply against the output schema it kept."""

    async def run() -> CallToolResult:
        async with Client(server) as client:
            client.session._tool_output_schemas["list_courses"] = OLD_OUTPUT_SCHEMA
            return await client.call_tool("list_courses", {})

    return asyncio.run(run())


def test_no_registered_tool_publishes_an_output_schema() -> None:
    server = create_server(FakeCredentialSource(), lambda _: "unused")

    async def listed() -> list[dict[str, Any]]:
        async with Client(server) as client:
            tools = (await client.list_tools()).tools
        return [tool.model_dump(by_alias=True, exclude_none=True) for tool in tools]

    tools = asyncio.run(listed())

    assert tools
    assert [tool["name"] for tool in tools if "outputSchema" in tool] == []


def test_a_client_with_the_old_definition_reads_a_reply(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )

    result = call_with_old_definition(dev_server(fake_cms))

    assert not result.is_error
    assert "CSEN" in text(result)
    assert result.structured_content == {"result": text(result)}


def test_a_client_with_the_old_definition_reads_an_error(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("layout_changed", page="all_courses"), headers=HTML
    )

    result = call_with_old_definition(dev_server(fake_cms))

    assert result.is_error
    assert "**Error `layout_changed`:**" in text(result)
    assert result.structured_content is None
