"""Live smoke test: `get_group_chat` against the real CMS (T026).

Runs only with `GIU_LIVE=1` (see `conftest.py`). It reads one current course's
chat, checks structure only and keeps the response in memory: no sender, text or
ID is kept or shown. Assertion messages are written by hand and never include the
response: PYTEST_DONT_REWRITE.
"""

import asyncio
import re

from mcp.client import Client
from mcp.types import CallToolResult, TextContent

from giu_cms_mcp.config import Secret
from giu_cms_mcp.dev import DEV_USER_ID, EnvCredentialSource
from giu_cms_mcp.server import create_server

CURRENT = re.compile(r"## Current courses \(seasonId: (\d+)\)")
COURSE_ROW = re.compile(r"\| (\d+) \| (\d+) \| yes \|$")
ERROR_CODE = re.compile(r"\*\*Error `(\w+)`:\*\*")
TITLE = re.compile(r"## Group chat: .+ \(`courseId: (\d+)`\) in .+")
MESSAGE = re.compile(r"- \*\*.+\*\* · \d{4}-\d{2}-\d{2} \d{2}:\d{2} · `postId: \d+`")
LAST_LINE = re.compile(
    r"No messages in this group chat\."
    r"|Showing messages? [\d–]+\. (?:End of chat\.|Next: `get_group_chat\(.+\)`)"
)


def _text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


def _error(tool: str, result: CallToolResult) -> AssertionError:
    code = ERROR_CODE.search(_text(result))
    return AssertionError(f"{tool} failed: {code.group(1) if code else 'unexpected'}")


def test_get_group_chat_reads_a_current_course_chat(
    cms_account: tuple[Secret[str], Secret[str]],
) -> None:
    server = create_server(EnvCredentialSource(*cms_account), lambda _: DEV_USER_ID)

    async def run() -> tuple[CallToolResult, CallToolResult | None]:
        async with Client(server) as client:
            courses = await client.call_tool("list_courses", {})
            lines = _text(courses).splitlines()
            current = CURRENT.fullmatch(lines[0]) if lines else None
            rows = [m for line in lines if (m := COURSE_ROW.search(line))]
            if courses.is_error or current is None or not rows:
                return courses, None
            course_id, season_id = rows[0].groups()
            chat = await client.call_tool(
                "get_group_chat",
                {"course": int(course_id), "season": int(season_id), "limit": 5},
            )
            return courses, chat

    courses, chat = asyncio.run(run())

    if courses.is_error:
        raise _error("list_courses", courses)
    assert chat is not None, "no active current course to read the chat of"
    if chat.is_error:
        raise _error("get_group_chat", chat)
    lines = _text(chat).splitlines()
    assert lines and TITLE.fullmatch(lines[0]), "no group chat heading"
    assert LAST_LINE.fullmatch(lines[-1]), "the last line is not an end or a next call"
    messages = [line for line in lines if line.startswith("- **")]
    assert len(messages) <= 5, "more messages than the limit"
    assert all(MESSAGE.fullmatch(m) for m in messages), "a message line is malformed"
