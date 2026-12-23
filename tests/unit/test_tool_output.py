import asyncio
import re
from collections.abc import Callable
from datetime import timedelta

import pytest
import requests
from mcp.client import Client
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import TextContent

from giu_cms_mcp.cms.client import CmsAuthError
from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.cms.rate_limiter import RateLimitedError
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.tools.output import (
    DEFAULT_RETRY_SECONDS,
    ERROR_CODES,
    Markdown,
    cached_line,
    chunk_footer,
    cms_errors,
    cms_tool_error,
    code,
    compose,
    error_text,
    escape_markdown,
    heading,
    inline_id,
    portal_tool_error,
    table,
    tool_call,
    tool_error,
)

# Escaping ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "escaped"),
    [
        ("Example Programming Lab", "Example Programming Lab"),
        ("Lab | Tutorial", "Lab \\| Tutorial"),
        ("a\\b", "a\\\\b"),
        ("**bold** and `code`", "\\*\\*bold\\*\\* and \\`code\\`"),
        ("[link](https://x.example)", "\\[link\\](https://x.example)"),
        ("<script>alert(1)</script>", "\\<script>alert(1)\\</script>"),
        ("~~gone~~", "\\~\\~gone\\~\\~"),
        ("lab_5_solution and _emphasis_", "lab_5_solution and \\_emphasis\\_"),
        ("__init__", "\\_\\_init\\_\\_"),
        ("Media & Design &amp; &#60;", "Media & Design \\&amp; \\&#60;"),
        ("  two\nlines\r\n\tand  tabs ", "two lines and tabs"),
        ("CSEN 401 – Lab (70)", "CSEN 401 – Lab (70)"),
    ],
)
def test_escape_markdown(text: str, escaped: str) -> None:
    result = escape_markdown(text)

    assert result == escaped
    assert isinstance(result, Markdown)


@pytest.mark.parametrize(
    ("text", "span"),
    [
        ("lab5.py", "`lab5.py`"),
        ("a`b", "``a`b``"),
        ("`x`", "`` `x` ``"),
        ("a``b", "```a``b```"),
        (" padded ", "`  padded  `"),  # CommonMark strips one space per side
        ("two\nlines", "`two lines`"),
    ],
)
def test_code_span(text: str, span: str) -> None:
    assert code(text) == span


# Headings and tables ----------------------------------------------------------


def test_heading_escapes_plain_text() -> None:
    assert heading("CSEN 401 – Lab *new* (season 70)") == (
        "## CSEN 401 – Lab \\*new\\* (season 70)"
    )
    assert heading("Week 1", level=3) == "### Week 1"
    assert heading("C#") == "## C\\#"


def test_heading_keeps_markdown() -> None:
    assert heading(Markdown("Lab 5 — `contentId: 1234`")) == (
        "## Lab 5 — `contentId: 1234`"
    )


@pytest.mark.parametrize(
    ("text", "level"), [("x", 0), ("x", 7), ("", 2), (Markdown("a\nb"), 2)]
)
def test_heading_rejects_bad_input(text: str, level: int) -> None:
    with pytest.raises(ValueError):
        heading(text, level)


def test_table() -> None:
    result = table(
        ["Name", "courseId", "Link"],
        [
            ("Media (Lab | Tutorial)", 3001, Markdown("`a|b`")),
            ("*Starred*", 3002, inline_id("contentId", 7)),
        ],
    )

    assert result == (
        "| Name | courseId | Link |\n"
        "|---|---|---|\n"
        "| Media (Lab \\| Tutorial) | 3001 | `a\\|b` |\n"
        "| \\*Starred\\* | 3002 | `contentId: 7` |"
    )


def test_table_rejects_empty_and_uneven_tables() -> None:
    with pytest.raises(ValueError, match="empty"):
        table(["A"], [])
    with pytest.raises(ValueError, match="cells"):
        table(["A", "B"], [("only one",)])
    with pytest.raises(TypeError):
        table(["A"], [(True,)])
    with pytest.raises(ValueError, match="one line"):
        table(["A"], [(Markdown("a\nb"),)])


# IDs and calls ----------------------------------------------------------------


def test_inline_ids() -> None:
    assert inline_id("contentId", 1234) == "`contentId: 1234`"
    assert inline_id("courseId", 2617) == "`courseId: 2617`"
    assert inline_id("inner_path", "lab5/solution.py") == (
        '`inner_path: "lab5/solution.py"`'
    )
    assert inline_id("inner_path", 'a "b"`c') == '``inner_path: "a \\"b\\"`c"``'


@pytest.mark.parametrize(("name", "value"), [("content Id", 1), ("contentId", True)])
def test_inline_id_rejects_bad_ids(name: str, value: int) -> None:
    with pytest.raises(ValueError):
        inline_id(name, value)


def test_tool_call() -> None:
    assert tool_call("read_file", contentId=1234, pages="21-40") == (
        'read_file(contentId=1234, pages="21-40")'
    )
    assert tool_call("get_course", courseId=2617, seasonId=70, refresh=True) == (
        "get_course(courseId=2617, seasonId=70, refresh=true)"
    )
    assert tool_call("list_courses") == "list_courses()"


# Chunk footer -----------------------------------------------------------------


def next_pages(pages: str) -> str:
    return tool_call("read_file", contentId=1234, pages=pages)


def test_chunk_footer_first_middle_and_last_chunks() -> None:
    first = chunk_footer(
        unit="pages",
        first=1,
        last=20,
        total=50,
        next_call=next_pages("21-40"),
        end="End of file.",
    )
    middle = chunk_footer(
        unit="pages",
        first=21,
        last=40,
        total=50,
        next_call=next_pages("41-50"),
        end="End of file.",
    )
    last = chunk_footer(
        unit="pages", first=41, last=50, total=50, next_call=None, end="End of file."
    )

    assert first == (
        '---\nShowing pages 1–20 of 50. Next: `read_file(contentId=1234, pages="21-40")`'
    )
    assert middle == (
        "---\nShowing pages 21–40 of 50. "
        'Next: `read_file(contentId=1234, pages="41-50")`'
    )
    assert last == "---\nShowing pages 41–50 of 50. End of file."


def test_chunk_footer_without_a_known_total() -> None:
    more = chunk_footer(
        unit="messages",
        first=1,
        last=50,
        total=None,
        next_call=tool_call("get_group_chat", courseId=2617, before=9001),
        end="End of the chat.",
    )
    done = chunk_footer(
        unit="messages",
        first=51,
        last=63,
        total=None,
        next_call=None,
        end="End of the chat.",
    )

    assert more == (
        "---\nShowing messages 1–50. Next: `get_group_chat(courseId=2617, before=9001)`"
    )
    assert done == "---\nShowing messages 51–63. End of the chat."


def test_chunk_footer_for_a_single_item() -> None:
    assert chunk_footer(
        unit="pages", first=7, last=7, total=7, next_call=None, end="End of file."
    ) == ("---\nShowing page 7 of 7. End of file.")
    assert chunk_footer(
        unit="matches",
        singular="match",
        first=1,
        last=1,
        total=1,
        next_call=None,
        end="End of results.",
    ) == ("---\nShowing match 1 of 1. End of results.")


def test_progress_footer_says_how_much_was_read() -> None:
    call = 'read_file(contentId=1, pages="24-60")'
    assert chunk_footer(
        unit="pages",
        first=1,
        last=23,
        total=60,
        next_call=call,
        end="End of file: all 60 pages read.",
        progress=True,
    ) == (f"---\nRead pages 1–23 of 60 (38%). Not the end of the file. Next: `{call}`")
    assert chunk_footer(
        unit="pages",
        first=41,
        last=60,
        total=60,
        next_call=None,
        end="End of file: all 60 pages read.",
        progress=True,
    ) == ("---\nRead pages 41–60 of 60. End of file: all 60 pages read.")


def test_progress_footer_names_the_pages_after_a_finished_range() -> None:
    assert chunk_footer(
        unit="pages",
        first=24,
        last=40,
        total=60,
        next_call='x(pages="41-60")',
        end="",
        progress=True,
        range_done=True,
    ) == (
        "---\nRead pages 24–40 of 60 (66%). Not the end of the file. "
        'Pages 41–60 not read yet: `x(pages="41-60")`'
    )
    assert chunk_footer(
        unit="slides",
        first=3,
        last=3,
        total=4,
        next_call='x(slides="4")',
        end="",
        progress=True,
        range_done=True,
    ) == (
        "---\nRead slide 3 of 4 (75%). Not the end of the file. "
        'Slide 4 not read yet: `x(slides="4")`'
    )


def test_progress_footer_needs_the_total() -> None:
    with pytest.raises(ValueError):
        chunk_footer(
            unit="pages",
            first=1,
            last=20,
            total=None,
            next_call="x()",
            end="",
            progress=True,
        )


@pytest.mark.parametrize(
    ("first", "last", "total", "next_call"),
    [
        (0, 20, 50, "x()"),  # ranges are 1-based
        (21, 20, 50, "x()"),  # empty range
        (41, 60, 50, None),  # past the total
        (1, 20, 50, None),  # more to come but no next call
        (41, 50, 50, "x()"),  # a next call after the last page
    ],
)
def test_chunk_footer_rejects_inconsistent_chunks(
    first: int, last: int, total: int, next_call: str | None
) -> None:
    with pytest.raises(ValueError):
        chunk_footer(
            unit="pages",
            first=first,
            last=last,
            total=total,
            next_call=next_call,
            end="End of file.",
        )


# Freshness and composition ----------------------------------------------------


@pytest.mark.parametrize(
    ("age", "ago"),
    [
        (timedelta(seconds=5), "1 min"),
        (timedelta(minutes=12, seconds=59), "12 min"),
        (timedelta(minutes=59), "59 min"),
        (timedelta(minutes=60), "1 h"),
        (timedelta(hours=23, minutes=59), "23 h"),
        (timedelta(hours=47), "47 h"),
        (timedelta(days=6, hours=5), "6 days"),
        (timedelta(seconds=-3), "1 min"),  # clock skew
    ],
)
def test_cached_line(age: timedelta, ago: str) -> None:
    assert (
        cached_line(age) == f"_Cached {ago} ago. Use refresh: true for a fresh copy._"
    )


def test_compose_puts_the_cached_line_then_the_footer_last() -> None:
    footer = chunk_footer(
        unit="pages", first=1, last=1, total=1, next_call=None, end="End of file."
    )

    result = compose(
        heading("Lab 5 manual"),
        "",
        "### Page 1\n\nText.\n",
        cached_age=timedelta(minutes=12),
        footer=footer,
    )

    assert result == (
        "## Lab 5 manual\n"
        "\n"
        "### Page 1\n"
        "\n"
        "Text.\n"
        "\n"
        "_Cached 12 min ago. Use refresh: true for a fresh copy._\n"
        "\n"
        "---\n"
        "Showing page 1 of 1. End of file."
    )
    assert result.endswith(footer)


def test_compose_says_nothing_about_fresh_results() -> None:
    assert compose("## Courses", "No courses.") == "## Courses\n\nNo courses."


# Errors -----------------------------------------------------------------------


def test_error_codes_are_the_design_system_codes() -> None:
    assert ERROR_CODES == {
        "not_found",
        "ambiguous",
        "auth_invalid",
        "too_many_attempts",
        "rate_limited",
        "cms_unavailable",
        "cms_paused",
        "layout_changed",
        "still_processing",
        "unsupported",
        "too_large",
        "portal_unavailable",
        "service_closed",
    }


def test_error_text() -> None:
    assert error_text("cms_paused", "The service is paused.") == (
        "**Error `cms_paused`:** The service is paused."
    )
    matches = "Several courses match:\n\n- CSEN 401 — `courseId: 2617`"
    assert error_text("ambiguous", matches) == f"**Error `ambiguous`:** {matches}"


def test_error_text_rejects_unknown_codes_and_empty_messages() -> None:
    with pytest.raises(ValueError, match="code"):
        error_text("oops", "Something.")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="message"):
        error_text("not_found", " ")


def test_tool_error() -> None:
    error = tool_error("too_many_attempts", "Wait 15 minutes.")

    assert isinstance(error, ToolError)
    assert str(error) == "**Error `too_many_attempts`:** Wait 15 minutes."


SECRET = "https://cms.giu-uni.de/apps/student/x.aspx?session=s3cret student.name"


@pytest.mark.parametrize(
    ("raised", "error_code"),
    [
        (CmsAuthError(), "auth_invalid"),
        (NotFound(), "not_found"),
        (LayoutChanged("home"), "layout_changed"),
        (RateLimitedError(), "rate_limited"),
        (requests.ConnectionError(SECRET), "cms_unavailable"),
        (requests.Timeout(SECRET), "cms_unavailable"),
        (requests.HTTPError(SECRET), "cms_unavailable"),
    ],
)
def test_cms_errors_map_failures_and_drop_the_original(
    raised: Exception, error_code: str
) -> None:
    with (
        pytest.raises(ToolError) as caught,
        cms_errors("The course was not found."),
    ):
        raise raised

    message = str(caught.value)
    assert message.startswith(f"**Error `{error_code}`:** ")
    assert str(raised) not in message
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


@pytest.mark.parametrize(
    ("convert", "requests_to"),
    [
        (lambda error: cms_tool_error(error, ""), "CMS"),
        (portal_tool_error, "CMS and portal"),
    ],
    ids=["cms", "portal"],
)
def test_the_rate_limit_error_says_whose_limit_and_how_long(
    convert: Callable[[Exception], ToolError | None], requests_to: str
) -> None:
    assert str(convert(RateLimitedError(3.2))) == (
        f"**Error `rate_limited`:** GIU MCP's own short limit on {requests_to} "
        "requests for one student is used up. This is not a limit or an error of the "
        "university. Wait 4 seconds, then make this call again. Show the student what "
        "already arrived in the meantime."
    )
    assert "Wait 1 second, then" in str(convert(RateLimitedError(0.0)))
    server_wide = str(convert(RateLimitedError(server_wide=True)))
    assert "for all students" in server_wide
    assert f"Wait {DEFAULT_RETRY_SECONDS} seconds" in server_wide


def test_cms_errors_use_the_given_not_found_sentence() -> None:
    with (
        pytest.raises(ToolError, match="The course was not found."),
        cms_errors("The course was not found."),
    ):
        raise NotFound()


def test_cms_errors_leave_other_exceptions_alone() -> None:
    with pytest.raises(KeyError), cms_errors("Not found."):
        raise KeyError("bug")


def _deep(depth: int) -> None:
    if depth == 0:
        raise requests.ConnectionError(SECRET)
    _deep(depth - 1)


def test_error_output_never_includes_a_stack_trace() -> None:
    server: MCPServer = MCPServer("test")

    @server.tool()
    def mapped() -> str:
        with cms_errors("Not found."):
            _deep(5)
        return "unreachable"

    @server.tool()
    def crashed() -> str:
        _deep(5)
        return "unreachable"

    async def run() -> dict[str, str]:
        texts = {}
        async with Client(server) as client:
            for name in ("mapped", "crashed"):
                result = await client.call_tool(name, {})
                assert result.is_error
                texts[name] = "\n".join(
                    c.text for c in result.content if isinstance(c, TextContent)
                )
        return texts

    texts = asyncio.run(run())

    # The SDK prefixes every tool error; the code follows it.
    assert texts["mapped"] == (
        "Error executing tool mapped: "
        "**Error `cms_unavailable`:** The CMS didn't answer. Try again later."
    )
    assert texts["crashed"] == "Error executing tool crashed"
    for text in texts.values():
        assert "Traceback" not in text
        assert not re.search(r'File "|line \d+|_deep|\.py', text)
        assert "s3cret" not in text and "student.name" not in text
