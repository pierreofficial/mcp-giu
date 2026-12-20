"""`read_file` (P04, T039): a course file's text, about 20 pages or slides at a time.

The item is found on the student's own course page (D06), so a file is only read for
a student who can see it there. The file is downloaded once for everyone if it isn't
stored yet (T029); `read_file` then waits up to 20 seconds for the worker to extract
it before answering `still_processing`. Videos are links only and never downloaded.

A `contentId` is only unique within a course page, so `read_file` takes the course
too (`course`, and `season` as in `get_course`). A file link (`url`) carries its
course and season in its `/Uploads/{seasonId}/{courseId}/` path, so they are only
needed when the file was reused from another course.
"""

from dataclasses import dataclass
from typing import Any, cast
from urllib.parse import unquote

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from giu_cms_mcp.cms.client import CMS_BASE_URL
from giu_cms_mcp.extract.zip import is_zip
from giu_cms_mcp.parsers.announcements import link_url
from giu_cms_mcp.parsers.course_page import ContentItem, CoursePage
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.download import (
    UPLOADS_PREFIX,
    VIDEO_EXTENSIONS,
    FileDownloadError,
    file_extension,
    find_item,
    item_file_url,
    upload_ids,
)
from giu_cms_mcp.store.reader import FileReader, StoredPage
from giu_cms_mcp.tools.course_arg import SEE_COURSES, ResolvedCourse, resolve_course
from giu_cms_mcp.tools.courses import course_name, course_not_found, read_course_page
from giu_cms_mcp.tools.output import (
    Argument,
    ErrorCode,
    Markdown,
    chunk_footer,
    cms_errors,
    cms_tool_error,
    code,
    compose,
    escape_markdown,
    heading,
    inline_id,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import UserContext

CHUNK_PAGES = 20
"""Pages or slides per `read_file` call (design system, chunking)."""
SLIDE_EXTENSIONS = frozenset({"pptx"})


def register(server: GiuServer) -> None:
    """Add the file tools to `server`."""

    @server.tool()
    async def read_file(
        ctx: Context[ServerState, Any],
        contentId: int | None = None,
        url: str | None = None,
        course: str | int | None = None,
        season: str | int | None = None,
        pages: str | int | None = None,
        slides: str | int | None = None,
        inner_path: str | None = None,
    ) -> str:
        """Read a course file's text: PDF, PowerPoint, Word, Excel, text, code,
        images (by OCR) and ZIP archives.

        Name the file by `contentId` (from get_course) together with its
        `course` (courseId, code or name, as in get_course) and, if needed,
        `season`; or by its CMS file link `url` (`/Uploads/...`).
        Returns Markdown with `### Page n` (or `### Slide n` for PowerPoint)
        before each page, about 20 pages per call, and a footer with the exact
        call for the next pages. `pages` (or `slides`) picks a range such as
        "21-40" or a single page such as 7; the default is the first 20.
        A page with images says so: call view_page to see it.
        A ZIP returns its listing; read a file inside it with `inner_path`
        (its path from the listing). A video item returns its link only;
        videos are never downloaded or transcribed. A file still being read
        returns still_processing: call again a little later.
        """
        reader = ctx.request_context.lifespan_context.file_reader
        if reader is None:
            raise tool_error(
                "unsupported", "Reading files isn't set up on this server."
            )
        wanted = _page_range(pages, slides)
        user = user_context(ctx)
        target = await _find_target(user, contentId, url, course, season)
        if _is_video(target.item):
            return format_video(target)
        return await _read(reader, user, target, wanted, inner_path)


@dataclass(frozen=True)
class Target:
    """The item a `read_file` call names, on the course page it was found on."""

    resolved: ResolvedCourse
    page: CoursePage
    item: ContentItem

    def call(self, name: str, /, **arguments: Argument) -> str:
        """A copy-ready call naming this item, then `arguments`."""
        return tool_call(
            name,
            course=self.resolved.course.course_id,
            season=self.resolved.season.season_id,
            contentId=self.item.content_id,
            **arguments,
        )


async def _find_target(
    user: UserContext,
    content_id: int | None,
    url: str | None,
    course: str | int | None,
    season: str | int | None,
) -> Target:
    if (content_id is None) == (url is None):
        raise tool_error(
            "not_found",
            "Name the file by contentId (with its course) or by its CMS file link "
            "url, not both.",
        )
    path = None
    if url is not None:
        path = _uploads_path(url)
        url_course, url_season, _ = upload_ids(path)
        if course is None and url_course is not None:
            course = url_course
            season = url_season if season is None else season
    elif isinstance(content_id, bool) or content_id is None or content_id <= 0:
        raise tool_error("not_found", "contentId must be a number such as 1234.")
    if course is None:
        raise tool_error(
            "not_found",
            "Give the file's course too: course (its courseId, code or name) and, "
            "from get_course, its season. A contentId is only unique within a "
            f"course page. {SEE_COURSES}",
        )

    resolved = await resolve_course(user, course, season)
    with cms_errors(course_not_found(resolved.course, resolved.season)):
        page = await read_course_page(user, resolved.course, resolved.season)
    get_course = tool_call(
        "get_course",
        course=resolved.course.course_id,
        season=resolved.season.season_id,
    )
    see_items = f"Call {code(get_course)} to see its items and their contentIds."
    where = f"{course_name(resolved.course)} in this season"
    if path is None:
        assert content_id is not None
        try:
            item = find_item(page, content_id)
        except FileDownloadError:
            raise tool_error(
                "not_found",
                f"Content {content_id} is not on the course page of {where}. "
                f"{see_items}",
            ) from None
    else:
        found = _item_with_url(page, path)
        if found is None:
            raise tool_error(
                "not_found",
                f"That file link is not on the course page of {where}. If the file "
                f"is shown in another course, give that course and season. {see_items}",
            )
        item = found
    return Target(resolved, page, item)


def _uploads_path(url: str) -> str:
    """The `/Uploads/...` path of a CMS file link, absolute or not."""
    path = url.strip()
    if path[: len(CMS_BASE_URL)].lower() == CMS_BASE_URL:
        path = path[len(CMS_BASE_URL) :]
    if not path.startswith(UPLOADS_PREFIX) or "?" in path or "#" in path:
        raise tool_error(
            "not_found",
            "url must be a CMS file link under /Uploads/ (as get_course shows), "
            "without a query.",
        )
    return path


def _item_with_url(page: CoursePage, path: str) -> ContentItem | None:
    wanted = unquote(path)
    for week in page.weeks:
        for item in week.items:
            for candidate in (item.file_url, item.video_url):
                if candidate is not None and unquote(candidate) == wanted:
                    return item
    return None


def _is_video(item: ContentItem) -> bool:
    return item.video_url is not None or (
        file_extension(item.file_url or "") in VIDEO_EXTENSIONS
    )


def _page_range(
    pages: str | int | None, slides: str | int | None
) -> tuple[int, int] | None:
    """`(first, last)` from `pages` or `slides`, or None for the default."""
    if pages is not None and slides is not None:
        raise tool_error("not_found", "Give pages or slides, not both.")
    value = pages if pages is not None else slides
    if value is None:
        return None
    text = str(value).strip().replace("\N{EN DASH}", "-")
    first_text, dash, last_text = text.partition("-")
    numbers = (first_text.strip(), last_text.strip() if dash else first_text.strip())
    if isinstance(value, bool) or not all(
        part.isascii() and part.isdigit() for part in numbers
    ):
        raise _bad_range()
    first, last = int(numbers[0]), int(numbers[1])
    if first < 1 or last < first:
        raise _bad_range()
    return first, last


def _bad_range() -> ToolError:
    return tool_error(
        "not_found",
        'pages (or slides) must be a range such as "21-40" or one page such as 7.',
    )


async def _read(
    reader: FileReader,
    user: UserContext,
    target: Target,
    wanted: tuple[int, int] | None,
    inner_path: str | None,
) -> str:
    try:
        stored = await reader.downloader.ensure_file(user, item_file_url(target.item))
    except FileDownloadError as error:
        raise tool_error(cast(ErrorCode, error.code), str(error)) from None
    except Exception as error:
        converted = cms_tool_error(error, "The CMS has no such file any more.")
        if converted is None:
            raise
        raise converted from None

    state = await reader.wait_until_extracted(stored.id)
    if state.status == "failed":
        raise tool_error("unsupported", state.error or "This file can't be read.")
    if state.status != "ready":
        retry = target.call("read_file", **_retry_arguments(wanted, inner_path))
        raise tool_error(
            "still_processing",
            "The file is still being read; this can take a few minutes for a long "
            f"or scanned file. Try again shortly: {code(retry)}",
        )

    if inner_path is not None and not is_zip(stored.ext):
        raise tool_error("not_found", "inner_path is only for files inside a ZIP.")
    ext = file_extension(inner_path) if inner_path is not None else stored.ext
    slides = ext in SLIDE_EXTENSIONS
    total = await reader.page_count(stored.id, inner_path or "")
    if total == 0:
        if inner_path is not None:
            listing = target.call("read_file")
            raise tool_error(
                "not_found",
                "No readable file with that inner_path in this ZIP. See its listing "
                f"for the paths: {code(listing)}",
            )
        return compose(_heading(target, None), "_(this file has no text)_")

    first, last = wanted if wanted is not None else (1, CHUNK_PAGES)
    noun = "slides" if slides else "pages"
    if first > total:
        raise tool_error(
            "not_found",
            f"This file has {total} {noun if total != 1 else noun[:-1]}; "
            f"ask for {noun} 1\N{EN DASH}{total} or fewer.",
        )
    last = min(last, first + CHUNK_PAGES - 1, total)
    rows = await reader.pages(stored.id, inner_path or "", first, last)
    blocks = [_page(target, row, slides, inner_path) for row in rows]
    if inner_path is None and is_zip(stored.ext):
        example = target.call("read_file", inner_path="folder/file.pdf")
        blocks.append(
            f"_(to read a file in this ZIP, call {code(example)} with its path "
            "from the listing)_"
        )
    next_call = None
    if last < total:
        following = f"{last + 1}-{min(last + CHUNK_PAGES, total)}"
        next_call = target.call(
            "read_file",
            **_inner(inner_path),
            **{"slides" if slides else "pages": following},
        )
    footer = chunk_footer(
        unit=noun,
        first=first,
        last=last,
        total=total,
        next_call=next_call,
        end="End of file.",
    )
    return compose(_heading(target, inner_path), *blocks, footer=footer)


def _inner(inner_path: str | None) -> dict[str, Argument]:
    return {} if inner_path is None else {"inner_path": inner_path}


def _retry_arguments(
    wanted: tuple[int, int] | None, inner_path: str | None
) -> dict[str, Argument]:
    arguments = _inner(inner_path)
    if wanted is not None:
        arguments["pages"] = f"{wanted[0]}-{wanted[1]}"
    return arguments


def _heading(target: Target, inner_path: str | None) -> str:
    item = target.item
    title = escape_markdown(f"{item.number}. {item.title}".strip())
    ids = inline_id("contentId", item.content_id)
    if inner_path is not None:
        ids = Markdown(f"{ids}, {inline_id('inner_path', inner_path)}")
    resolved = target.resolved
    where = (
        f"{course_name(resolved.course)} "
        f"({inline_id('courseId', resolved.course.course_id)}, "
        f"{inline_id('seasonId', resolved.season.season_id)})"
    )
    name = code(item.file_name) if item.file_name else Markdown("")
    file_line = f"File {name} in {where}" if name else f"In {where}"
    return compose(heading(Markdown(f"{title} ({ids})")), file_line)


def _page(target: Target, row: StoredPage, slides: bool, inner_path: str | None) -> str:
    marker = heading(f"{'Slide' if slides else 'Page'} {row.page_no}", level=3)
    notes = []
    if row.ocr:
        notes.append("_(text from OCR)_")
    if row.has_images:
        view = target.call("view_page", **_inner(inner_path), page=row.page_no)
        notes.append(
            f"_(this {'slide' if slides else 'page'} has images: use {code(view)} "
            "to see them)_"
        )
    text = row.text.strip("\n") if row.text.strip() else "_(no text on this page)_"
    return compose(marker, text, *notes)


def format_video(target: Target) -> str:
    """A video item: its link only. Videos are never downloaded (user decision)."""
    item = target.item
    link = link_url(item.video_url or item.file_url or "")
    shown = (
        f"Video (link only): <{link}>"
        if link is not None
        else "Video (link only): open it from the course page in the CMS."
    )
    return compose(
        _heading(target, None),
        shown,
        "_(videos are not downloaded or transcribed)_",
    )
