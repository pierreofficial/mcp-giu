"""Shared helpers for tool output (docs/engineering/design-system.md#mcp-tool-output-conventions).

Every tool builds its result from these, so the AI sees one predictable format:
headings and tables, inline IDs, copy-ready tool calls, a chunk footer, the
"cached N min ago" line, and errors with a stable code.

Text from the CMS is untrusted. Helpers escape a plain `str` and pass a
`Markdown` value through as is, so only text a helper built (or a caller
deliberately marked) can carry Markdown syntax.
"""

import json
import logging
import math
import re
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import timedelta
from typing import Literal, get_args

import requests
from mcp.server.mcpserver.exceptions import ToolError

from giu_cms_mcp.cms.client import CmsAuthError
from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.cms.kill_switch import CmsPausedError
from giu_cms_mcp.cms.rate_limiter import RateLimitedError
from giu_cms_mcp.cms.session_pool import ReconnectRequired
from giu_cms_mcp.markdown import Markdown as Markdown  # noqa: PLC0414
from giu_cms_mcp.markdown import code as code  # noqa: PLC0414
from giu_cms_mcp.markdown import escape_markdown as escape_markdown  # noqa: PLC0414
from giu_cms_mcp.markdown import heading as heading  # noqa: PLC0414
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.portal.client import (
    PortalAuthError,
    PortalSelectionError,
    PortalSelectionLocked,
    PortalServiceClosed,
    PortalUnavailableError,
)

logger = logging.getLogger(__name__)

DEFAULT_RETRY_SECONDS = 10
"""What `rate_limited` tells the AI to wait when the limiter doesn't know."""


type Cell = str | int


def table(headers: Sequence[str], rows: Iterable[Sequence[Cell]]) -> Markdown:
    """A Markdown table. Plain `str` cells are escaped; ints are written as is.

    An empty table is an error: say there are no rows instead (no empty sections).
    """
    lines = [_row(headers), "|" + "---|" * len(headers)]
    for row in rows:
        if len(row) != len(headers):
            raise ValueError(f"a row has {len(row)} cells, not {len(headers)}")
        lines.append(_row(row))
    if len(lines) == 2:
        raise ValueError("an empty table: say there are no rows instead")
    return Markdown("\n".join(lines))


def _row(cells: Sequence[Cell]) -> str:
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def _cell(value: Cell) -> str:
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise TypeError(f"a table cell is a str or an int, not {type(value).__name__}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Markdown):
        if "\n" in value:
            raise ValueError("a table cell is one line")
        # A pipe ends the cell, even inside a code span, unless escaped.
        return re.sub(r"(?<!\\)\|", r"\\|", value)
    return escape_markdown(value)


# IDs and calls ---------------------------------------------------------------

type Argument = int | str | bool


def _value(value: Argument) -> str:
    if not isinstance(value, int | str):
        raise TypeError(f"an ID or argument is an int, str or bool, not {value!r}")
    return json.dumps(value, ensure_ascii=False)


def inline_id(name: str, value: int | str) -> Markdown:
    """An ID in its inline form: `contentId: 1234`, or `inner_path: "a/b.py"`."""
    if isinstance(value, bool) or not name.isidentifier():
        raise ValueError(f"not an ID: {name}={value!r}")
    return code(f"{name}: {_value(value)}")


def tool_call(name: str, /, **arguments: Argument) -> str:
    """A copy-ready tool call: `read_file(contentId=1234, pages="21-40")`.

    Values are written as JSON (`true`, `"text"`), the form MCP arguments take.
    Wrap it with `code()` to put it in text; `chunk_footer` does that itself.
    """
    if not name.isidentifier():
        raise ValueError(f"not a tool name: {name!r}")
    args = ", ".join(f"{key}={_value(value)}" for key, value in arguments.items())
    return f"{name}({args})"


# Chunks and freshness --------------------------------------------------------


def chunk_footer(
    *,
    unit: str,
    first: int,
    last: int,
    total: int | None,
    next_call: str | None,
    end: str,
    singular: str | None = None,
    progress: bool = False,
    range_done: bool = False,
    to_come: str = "",
) -> Markdown:
    """The footer of one chunk of a longer result. `compose` puts it last.

    `unit` is the plural noun shown ("pages"), `first` and `last` the 1-based
    range in this chunk, and `total` the full count, or None when unknown.
    `next_call` (from `tool_call`) fetches the next chunk; it is None only on
    the last chunk, which says `end` ("End of file.") instead.

    `progress` gives `read_file`'s footer (T085), which needs `total`:
    `Read pages 1–23 of 60 (38%). Not the end of the file. Next: …`. With
    `range_done`, the asked range is finished but the file isn't, and
    `next_call` reads the pages after it: `Pages 41–60 not read yet: …`. `to_come`
    is a sentence about the unread pages, before that call.
    """
    if not 1 <= first <= last:
        raise ValueError(f"not a chunk range: {first}-{last}")
    if total is not None:
        if last > total:
            raise ValueError(f"the chunk ends at {last}, past the total {total}")
        if (next_call is None) != (last == total):
            raise ValueError("only the last chunk has no next call")
    noun = singular if singular is not None else unit.removesuffix("s")
    shown = _span(unit, noun, first, last)
    of = f" of {total}" if total is not None else ""
    if not progress:
        then = end if next_call is None else f"Next: {code(next_call)}"
        return Markdown(f"---\nShowing {shown}{of}. {then}")
    if total is None:
        raise ValueError("a progress footer needs the total")
    if next_call is None:
        return Markdown(f"---\nRead {shown}{of}. {end}")
    percent = 100 * last // total
    if range_done:
        rest = _span(unit, noun, last + 1, total)
        then = f"{rest[0].upper()}{rest[1:]} not read yet: {code(next_call)}"
    else:
        then = f"Next: {code(next_call)}"
    unfinished = " ".join(filter(None, ("Not the end of the file.", to_come, then)))
    return Markdown(f"---\nRead {shown}{of} ({percent}%). {unfinished}")


def _span(unit: str, singular: str, first: int, last: int) -> str:
    if first == last:
        return f"{singular} {first}"
    return f"{unit} {first}\N{EN DASH}{last}"


def cached_line(age: timedelta) -> Markdown:
    """The line that ends a result served from the cache, `age` after it was fetched."""
    minutes = max(1, int(age.total_seconds() // 60))
    if minutes < 60:
        ago = f"{minutes} min"
    elif minutes < 48 * 60:
        ago = f"{minutes // 60} h"
    else:
        ago = f"{minutes // (24 * 60)} days"
    return Markdown(f"_Cached {ago} ago. Use refresh: true for a fresh copy._")


def oldest(ages: Iterable[timedelta | None]) -> timedelta | None:
    """The oldest cached age of a result built from several reads, for `compose`:
    `None` when every read was fresh."""
    cached = [age for age in ages if age is not None]
    return max(cached) if cached else None


def compose(
    *blocks: str, cached_age: timedelta | None = None, footer: str | None = None
) -> str:
    """A tool's result: the blocks, then the cached line, then the chunk footer last.

    Blocks are separated by a blank line; empty blocks are left out. Pass
    `cached_age` only when the result came from the cache.
    """
    parts = [block.strip("\n") for block in blocks if block.strip()]
    if cached_age is not None:
        parts.append(cached_line(cached_age))
    if footer is not None:
        parts.append(footer)
    return "\n\n".join(parts)


# Errors ----------------------------------------------------------------------

type ErrorCode = Literal[
    "not_found",
    "ambiguous",
    "auth_invalid",
    "too_many_attempts",
    "rate_limited",
    "cms_unavailable",
    "portal_unavailable",
    "service_closed",
    "cms_paused",
    "layout_changed",
    "still_processing",
    "unsupported",
    "too_large",
]
ERROR_CODES: frozenset[str] = frozenset(get_args(ErrorCode.__value__))


def error_text(code: ErrorCode, message: str) -> str:
    """An error in the design system's form: `**Error `code`:**`, then the message.

    `message` is a fixed sentence for the student (Markdown, for example the
    list of matches for `ambiguous`): never a stack trace, a URL, a username,
    a secret or anything from the CMS.
    """
    if code not in ERROR_CODES:
        raise ValueError(f"not an error code: {code!r}")
    if not message.strip():
        raise ValueError("an error needs a message")
    return f"**Error `{code}`:** {message.strip()}"


def tool_error(code: ErrorCode, message: str) -> ToolError:
    """A `ToolError` to raise from a tool. See `error_text`.

    The SDK shows it to the AI as `Error executing tool <name>: ` followed by
    this text.
    """
    return ToolError(error_text(code, message))


@contextmanager
def cms_errors(not_found: str) -> Iterator[None]:
    """Turn CMS and parser failures inside the block into tool errors.

    `not_found` is the sentence for the CMS's error page, saying what wasn't
    found. The original exception is dropped (`from None`), so nothing of it
    reaches the AI. Anything not mapped here is a crash, which the SDK reports
    as `Error executing tool <name>` without its text.
    """
    try:
        yield
    except Exception as error:
        converted = cms_tool_error(error, not_found)
        if converted is None:
            raise
        raise converted from None


def cms_tool_error(error: Exception, not_found: str) -> ToolError | None:
    """The tool error `cms_errors` raises for `error`, or None if it maps nothing.

    For a tool that reports one failure inside a longer result instead of
    failing the whole call.
    """
    if isinstance(error, CmsAuthError):
        return tool_error(
            "auth_invalid",
            "The CMS rejected your university username or password, so the "
            "server won't send them again. Update the password and reconnect.",
        )
    if isinstance(error, ReconnectRequired):
        return tool_error(
            "auth_invalid",
            "This connection is no longer valid. Reconnect the connector and sign "
            "in again to continue.",
        )
    if isinstance(error, NotFound):
        return tool_error("not_found", not_found)
    if isinstance(error, LayoutChanged):
        logger.error("cms_layout_changed", extra={"page": error.page})
        return tool_error(
            "layout_changed",
            "The CMS page changed and can't be read for now. The team has been "
            "alerted.",
        )
    if isinstance(error, RateLimitedError):
        return _rate_limited(error, "CMS")
    if isinstance(error, CmsPausedError):
        return tool_error(
            "cms_paused",
            "The service is paused for now and isn't contacting the CMS. "
            "Try again later.",
        )
    if isinstance(error, requests.RequestException):
        return tool_error("cms_unavailable", "The CMS didn't answer. Try again later.")
    return None


def _rate_limited(error: RateLimitedError, requests_to: str) -> ToolError:
    seconds = DEFAULT_RETRY_SECONDS
    if error.retry_after is not None and math.isfinite(error.retry_after):
        seconds = max(1, math.ceil(error.retry_after))
    whose = (
        "GIU MCP is sending as many requests as it allows itself for all students"
        if error.server_wide
        else f"GIU MCP's own short limit on {requests_to} requests for one student "
        "is used up"
    )
    return tool_error(
        "rate_limited",
        f"{whose}. This is not a limit or an error of the university. Wait "
        f"{seconds} second{'' if seconds == 1 else 's'}, then make this call again. "
        "Show the student what already arrived in the meantime.",
    )


@contextmanager
def portal_errors() -> Iterator[None]:
    """Turn student-portal failures inside the block into tool errors (T088 Q4).

    Like `cms_errors`, the original exception is dropped. A tool that reports a
    closed service as a result rather than an error (T095) catches
    `PortalServiceClosed` itself, inside this block.
    """
    try:
        yield
    except Exception as error:
        converted = portal_tool_error(error)
        if converted is None:
            raise
        raise converted from None


def portal_tool_error(error: Exception) -> ToolError | None:
    """The tool error `portal_errors` raises for `error`, or None if it maps nothing."""
    if isinstance(error, PortalServiceClosed):
        reason = escape_markdown(error.reason) if error.reason else ""
        said = f" The portal says: {reason}" if reason else ""
        return tool_error(
            "service_closed", f"This portal service is closed right now.{said}"
        )
    if isinstance(error, PortalAuthError):
        return tool_error(
            "auth_invalid",
            "The student portal refused your login, so the server won't try it "
            "again until you reconnect GIU MCP. Your CMS connection is not affected.",
        )
    if isinstance(error, PortalSelectionLocked):
        # A fixed sentence from the client, never the portal's own text.
        return tool_error("service_closed", str(error))
    if isinstance(error, PortalSelectionError):
        return tool_error(
            "not_found", "That choice isn't offered on the student portal page."
        )
    if isinstance(error, PortalUnavailableError):
        return tool_error(
            "portal_unavailable", "The student portal didn't answer. Try again later."
        )
    if isinstance(error, LayoutChanged):
        logger.error("cms_layout_changed", extra={"page": error.page})
        return tool_error(
            "layout_changed",
            "The portal page changed and can't be read for now. The team has been "
            "alerted.",
        )
    if isinstance(error, RateLimitedError):
        return _rate_limited(error, "CMS and portal")
    if isinstance(error, CmsPausedError):
        return tool_error(
            "cms_paused",
            "The service is paused for now and isn't contacting the student portal. "
            "Try again later.",
        )
    if isinstance(error, (CmsAuthError, ReconnectRequired)):
        return cms_tool_error(error, "")
    if isinstance(error, requests.RequestException):
        return tool_error(
            "portal_unavailable", "The student portal didn't answer. Try again later."
        )
    return None
