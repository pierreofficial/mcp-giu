"""`get_group_chat` (P06 R1-R4).

The tool resolves `course` like `get_course`, then GETs the course's chat page
for the tokens the PageMethods need, and reads posts only through the page's
two read PageMethods (P06 R2): `GetallPosts` for the newest posts and
`getolderposts` for the ones before a postId. The CMS answers about 40 posts
per call, so the tool calls `getolderposts` until it has `limit` posts, the
CMS says `End`, or `MAX_POST_CALLS` is reached.

Messages are shown newest first. Older ones come from the `before` cursor, a
postId, which the footer's next call carries (design-system chunking); a
postId stays put when new posts arrive, an offset would not.

`read_group_chat` only reads, `format_group_chat` only formats, and the per-user
cache sits between them (P06 R5, T041): each page of posts (`before` and `limit`)
is cached for 5 minutes, a cached result ends with how old it is, and
`refresh: true` reads the CMS again. Message contents are never logged (P06 R6);
they are stored only in the caller's own cache entries.

The post markup is assumed (see `parsers.chat`). Anything the parser can't
read raises `LayoutChanged`, which `cms_errors` turns into the
`layout_changed` error and the `cms_layout_changed` alert.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from mcp.server.mcpserver import Context
from pydantic import TypeAdapter

from giu_cms_mcp.parsers.all_courses import Season
from giu_cms_mcp.parsers.chat import (
    GET_ALL_POSTS_PATH,
    GET_OLDER_POSTS_PATH,
    PAGE,
    ChatPost,
    ChatPosts,
    chat_page_path,
    parse_chat_page,
    parse_posts,
)
from giu_cms_mcp.parsers.course_table import Course
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.cache import CHAT_TTL, chat_key
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.course_arg import (
    SEE_COURSES,
    ResolvedCourse,
    resolve_course,
    season_title,
)
from giu_cms_mcp.tools.courses import course_name
from giu_cms_mcp.tools.output import (
    Argument,
    Markdown,
    chunk_footer,
    cms_errors,
    compose,
    escape_markdown,
    heading,
    inline_id,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_POST_CALLS = 7
"""PageMethod calls per tool call: 40 posts each covers `MAX_LIMIT`, and with
the all-courses and chat page GETs stays within the per-user burst."""

# A line starting like this would be a heading, quote, list or rule.
_BLOCK_START = re.compile(r"^(?:(?P<marker>[#>+=-])|(?P<number>\d+)(?P<dot>[.)]))")


@dataclass(frozen=True)
class GroupChat:
    """The posts `read_group_chat` read."""

    posts: tuple[ChatPost, ...]
    """Newest first, at most `limit`."""
    more: bool
    """True when older posts may exist: the CMS didn't say `End`."""


_GROUP_CHAT = TypeAdapter(GroupChat)


def register(server: GiuServer) -> None:
    """Add the group chat tool to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def get_group_chat(
        ctx: Context[ServerState, Any],
        course: str | int,
        season: str | int | None = None,
        limit: int = DEFAULT_LIMIT,
        before: int | None = None,
        refresh: bool = False,
    ) -> str:
        """Read a course's group chat on the CMS, newest messages first.

        Each message has its sender (as the CMS shows the name), date and
        time, postId and text. A deleted message says so.

        `course` is a course code ("CSEN 401"), part of its name or its
        courseId (2617). `season` is a seasonId or "current"; leave it out to
        use the latest season with that course. If several courses match, the
        reply lists them: ask the student which one, then call again with its
        courseId and seasonId.

        `limit` messages are shown (default 50, at most 200). `before` is a
        postId: only messages older than it are shown. When older messages
        may exist, the last line gives the exact call for them; copy it as is.

        Messages are cached for 5 minutes; a cached result says how old it
        is, and refresh: true reads the CMS again.

        Read-only: this never posts, replies or deletes.
        """
        _check_chunk(limit, before)
        user = user_context(ctx, refresh=refresh)
        resolved = await resolve_course(user, course, season)
        with cms_errors(chat_not_found(resolved.course, resolved.season)):
            chat = await read_cached_group_chat(
                user, resolved.course, resolved.season, limit=limit, before=before
            )
        return format_group_chat(
            chat.value, resolved, limit=limit, before=before, cached_age=chat.age
        )


def chat_not_found(course: Course, season: Season) -> str:
    """The `not_found` sentence for `course`'s chat in `season`."""
    return (
        f"The CMS group chat of {course_name(course)} in "
        f"{season_title(season)} was not found. {SEE_COURSES}"
    )


def _check_chunk(limit: int, before: int | None) -> None:
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= MAX_LIMIT
    ):
        raise tool_error(
            "not_found",
            f"limit must be a whole number of messages from 1 to {MAX_LIMIT} "
            f"(default {DEFAULT_LIMIT}).",
        )
    if before is not None and (
        isinstance(before, bool) or not isinstance(before, int) or before < 1
    ):
        raise tool_error(
            "not_found",
            "before must be a postId, a whole number 1 or more, as the chat shows "
            "it, or left out for the newest messages.",
        )


async def read_cached_group_chat(
    user: UserContext,
    course: Course,
    season: Season,
    *,
    limit: int = DEFAULT_LIMIT,
    before: int | None = None,
) -> Cached[GroupChat]:
    """`read_group_chat`, cached per user for `CHAT_TTL`, one entry per page of
    posts (`before` and `limit`)."""
    page = "newest" if before is None else f"before:{before}"
    key = f"{chat_key(course.course_id, season.season_id)}:{page}:{limit}"

    async def read() -> GroupChat:
        return await read_group_chat(user, course, season, limit=limit, before=before)

    return await user.cached(key, CHAT_TTL, _GROUP_CHAT, read)


async def read_group_chat(
    user: UserContext,
    course: Course,
    season: Season,
    *,
    limit: int = DEFAULT_LIMIT,
    before: int | None = None,
) -> GroupChat:
    """Read up to `limit` posts of `course`'s chat in `season`, older than `before`.

    Raises what `cms_errors` maps: CMS errors, and `LayoutChanged` also when
    the CMS answers with another course or season, or with posts that are not
    older than the postId asked for.
    """
    response = await user.cms_get(chat_page_path(course.course_id, season.season_id))
    response.raise_for_status()
    page = parse_chat_page(response.text)
    if (page.course_id, page.season_id) != (course.course_id, season.season_id):
        raise LayoutChanged(PAGE)

    found: dict[int, ChatPost] = {}
    calls = 0

    async def fetch(path: str, body: dict[str, object]) -> ChatPosts:
        nonlocal calls
        calls += 1
        answer = await user.cms_post(path, body)
        answer.raise_for_status()
        return parse_posts(answer.text)

    cursor = before
    if cursor is None:
        newest = await fetch(GET_ALL_POSTS_PATH, page.posts_body())
        _add(found, newest, below=None)
        if not found:
            return GroupChat(posts=(), more=False)
        cursor = min(found)
    end = False
    while len(found) < limit and calls < MAX_POST_CALLS:
        older = await fetch(GET_OLDER_POSTS_PATH, page.older_posts_body(cursor))
        if older.end or not older.posts:
            end = True
            break
        _add(found, older, below=cursor)
        cursor = min(found)
    posts = sorted(found.values(), key=lambda p: p.post_id, reverse=True)
    return GroupChat(posts=tuple(posts[:limit]), more=len(posts) > limit or not end)


def _add(found: dict[int, ChatPost], posts: ChatPosts, *, below: int | None) -> None:
    for post in posts.posts:
        if below is not None and post.post_id >= below:
            # Older posts must be older, or paging would never end.
            raise LayoutChanged(PAGE)
        found[post.post_id] = post


def format_group_chat(
    chat: GroupChat,
    resolved: ResolvedCourse,
    *,
    limit: int = DEFAULT_LIMIT,
    before: int | None = None,
    cached_age: timedelta | None = None,
) -> str:
    """`chat` as Markdown, with its footer; see `get_group_chat`."""
    found = resolved.course
    title = heading(
        Markdown(
            f"Group chat: {course_name(found)} "
            f"({inline_id('courseId', found.course_id)}) in "
            f"{season_title(resolved.season)}"
        )
    )
    scope = (
        ""
        if before is None
        else f"_Messages older than {inline_id('postId', before)}, newest first._"
    )
    if not chat.posts:
        empty = (
            "No messages in this group chat."
            if before is None
            else f"No messages older than {inline_id('postId', before)}."
        )
        return compose(title, resolved.note or "", empty, cached_age=cached_age)
    next_call = None
    if chat.more:
        next_call = tool_call(
            "get_group_chat",
            **_arguments(resolved, limit, min(p.post_id for p in chat.posts)),
        )
    footer = chunk_footer(
        unit="messages",
        first=1,
        last=len(chat.posts),
        total=None,
        next_call=next_call,
        end="End of chat.",
    )
    return compose(
        title,
        resolved.note or "",
        scope,
        _messages(chat.posts),
        cached_age=cached_age,
        footer=footer,
    )


def _messages(posts: Sequence[ChatPost]) -> str:
    return "\n".join(_message(post) for post in posts)


def _message(post: ChatPost) -> str:
    head = (
        f"- **{escape_markdown(post.sender)}** \N{MIDDLE DOT} "
        f"{post.posted_at.strftime('%Y-%m-%d %H:%M')} \N{MIDDLE DOT} "
        f"{inline_id('postId', post.post_id)}"
    )
    if post.deleted:
        lines = ["_This message was deleted._"]
    else:
        lines = [_line(line) for line in post.text.split("\n") if line.strip()]
    return "\n".join([head, *(f"  {line}" for line in lines)])


def _line(text: str) -> str:
    """One line of a message, as plain text inside the message's list item."""
    return _BLOCK_START.sub(_escape_start, escape_markdown(text), count=1)


def _escape_start(match: re.Match[str]) -> str:
    if match["marker"]:
        return f"\\{match['marker']}"
    return f"{match['number']}\\{match['dot']}"


def _arguments(
    resolved: ResolvedCourse, limit: int, before: int
) -> dict[str, Argument]:
    arguments: dict[str, Argument] = {
        "course": resolved.course.course_id,
        "season": resolved.season.season_id,
    }
    if limit != DEFAULT_LIMIT:
        arguments["limit"] = limit
    arguments["before"] = before
    return arguments
