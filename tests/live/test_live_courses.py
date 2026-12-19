"""Live smoke test: `list_courses` against the real CMS (T013).

Runs only with `GIU_LIVE=1` (see `conftest.py`). It checks structure only and keeps the
response in memory. Assertion messages are written by hand and never include the
response: PYTEST_DONT_REWRITE.
"""

import asyncio
import re

from mcp.client import Client
from mcp.types import CallToolResult, TextContent

from giu_cms_mcp.config import Secret
from giu_cms_mcp.dev import DEV_USER_ID, EnvCredentialSource
from giu_cms_mcp.server import create_server

HEADING = re.compile(r"## Current courses \(seasonId: (\d+)\)")
TABLE_HEADER = "| Code | Name | courseId | seasonId | Active |"
ERROR_CODE = re.compile(r"\*\*Error `(\w+)`:\*\*")
UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")


def test_list_courses_returns_the_current_courses(
    cms_account: tuple[Secret[str], Secret[str]],
) -> None:
    # The same server and credential source as dev mode, without its database setting.
    server = create_server(EnvCredentialSource(*cms_account), lambda _: DEV_USER_ID)

    async def run() -> tuple[list[str], CallToolResult]:
        async with Client(server) as client:
            tools = [tool.name for tool in (await client.list_tools()).tools]
            return tools, await client.call_tool("list_courses", {})

    tools, result = asyncio.run(run())

    assert "list_courses" in tools, "list_courses is not registered"
    text = "\n".join(c.text for c in result.content if isinstance(c, TextContent))
    if result.is_error:
        code = ERROR_CODE.search(text)
        raise AssertionError(
            f"list_courses failed: {code.group(1) if code else 'unexpected error'}"
        )
    lines = text.splitlines()
    heading = HEADING.fullmatch(lines[0]) if lines else None
    assert heading, "the result has no current-season heading (no courses?)"
    assert lines[2:4] == [TABLE_HEADER, "|---|---|---|---|---|"], "no course table"
    rows = lines[4:]
    assert rows, "the course table has no rows"
    for number, row in enumerate(rows, start=1):
        cells = [cell.strip() for cell in UNESCAPED_PIPE.split(row)[1:-1]]
        assert len(cells) == 5, f"row {number} has {len(cells)} cells, not 5"
        code_, name, course_id, season_id, active = cells
        assert code_ and name, f"row {number} has an empty code or name"
        assert course_id.isdigit(), f"row {number}: courseId is not a number"
        assert season_id == heading.group(1), f"row {number}: not the current season"
        assert active == "yes" or active.startswith("no ("), (
            f"row {number}: Active is not 'yes' or 'no (status)'"
        )
