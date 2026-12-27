"""`read_file` (P04, T039) and `view_page` (P04, T040): a course file's text, about
10,000 tokens at a time (T085), and one page or slide as an image.

The item is found on the student's own course page (D06), and its file is only read
for a student whose own course page fetches showed its link (the file access rule,
T042); otherwise both tools answer `not_found`, as for a file that doesn't exist, so
they never show that a file is cached. That page comes from the per-user cache like
`get_course`'s (T041); an item missing from a cached page, or whose link has no
access record yet, is looked up once more on a fresh read, which records the page's
links, and `refresh: true` always reads the page again. The file is downloaded once
for everyone if it isn't stored yet (T029); both tools then wait up to 20 seconds for the worker to extract
it before answering `still_processing`. Videos are links only and never downloaded.

A `contentId` is only unique within a course page, so both tools take the course
too (`course`, and `season` as in `get_course`). A file link (`url`) carries its
course and season in its `/Uploads/{seasonId}/{courseId}/` path, so they are only
needed when the file was reused from another course.

`read_file` attaches the images of the important pages of the part it returns, each
after its page's text (T145). A part ends at the token budget or once it holds
`MAX_ATTACHED_IMAGES` of them, whichever comes first, so reading to the end of the file
gives them all (T147). They are the pages the worker chose and drew while it was idle
(`worker.visuals`); when it is about to do that for the part, `read_file` waits a few
seconds (`FileReader.wait_for_images`), then answers with what is ready. A new file's
first images are made before its OCR, so the wait is as short then, and a scanned page's
image comes before its text (T149). The other pages with something to see are listed at the end with their `view_page` call.
What an app does with images decides how they are sent (`ai_apps`, T149): one that
doesn't show `read_file`'s images to its AI gets text with one `view_page` call for the
part's important pages, and one that shows no images gets none, and is told so.
With `lecture_images_paused` set, no image is attached and each page with images says so
under its text. A reply without images also has its text as structured output, for apps
that still hold the definition from before T145, which promised it (`_reply`).

`view_page` returns PDF pages or PowerPoint slides drawn by the worker (T037, T038;
a page not drawn yet queues a `render` job for that page only and waits up to 20
seconds for it, like extraction, before answering `still_processing`; `pages` asks for
several at once, T149), a PNG or JPG
file as it is, and every picture on a Word page
in document order (T033), leaving out EMF and WMF pictures with a note.

Both tools also read student archive files (T082 Q1): an `archiveId` from a
`search_archive` hit names the file instead of `contentId` or `url`, with the same
chunking, page markers and on-demand rendering. Archive files are already stored, so
nothing is downloaded. A student may only read the archive files `search_archive`
would show them (T081 Q1, `visible_archive_scope`); any other `archiveId`, and an
archive file hidden as a duplicate of a CMS file (T080), answers `not_found`. Archive
output starts with the label "student archive, may be outdated" and the year or
semester (P09 R7).
"""

import base64
import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Container, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from operator import attrgetter
from typing import Any, cast
from urllib.parse import unquote

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, ImageContent, TextContent

from giu_cms_mcp.ai_apps import ImageMode
from giu_cms_mcp.archive.mapping import SEMESTER_UNKNOWN
from giu_cms_mcp.cms.client import CMS_BASE_URL
from giu_cms_mcp.extract.base import ExtractError
from giu_cms_mcp.extract.docx import EmbeddedImage
from giu_cms_mcp.extract.embedded import LIMIT_REACHED
from giu_cms_mcp.extract.image import JPEG_SIGNATURE
from giu_cms_mcp.extract.zip import is_zip
from giu_cms_mcp.parsers.announcements import link_url
from giu_cms_mcp.parsers.course_page import ContentItem, CoursePage
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.archive import ArchiveEntry
from giu_cms_mcp.store.download import (
    UPLOADS_PREFIX,
    FileDownloadError,
    StoredFile,
    file_extension,
    find_item,
    is_video,
    item_file_url,
    upload_ids,
)
from giu_cms_mcp.store.files import PAGE_NOT_READ
from giu_cms_mcp.store.reader import FileReader, PendingOcr, StoredPage
from giu_cms_mcp.store.render import RenderRequest, render_type
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.compact import (
    Block,
    CompactFile,
    CompactPage,
    Level,
    chunk_units,
    compact,
    estimate_tokens,
    fits_budget,
    image_note,
    kind_of,
    page_block,
    plan_chunk,
    plan_chunks,
    render_chunk,
)
from giu_cms_mcp.tools.course_arg import SEE_COURSES, ResolvedCourse, resolve_course
from giu_cms_mcp.tools.courses import (
    course_name,
    course_not_found,
    course_opened,
    read_course_page,
)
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
from giu_cms_mcp.tools.search_archive import ARCHIVE_LABEL, visible_archive_scope
from giu_cms_mcp.user_context import UserContext

SLIDE_EXTENSIONS = frozenset({"pptx"})
WORD_EXTENSIONS = frozenset({"docx"})
DRAWN_EXTENSIONS = frozenset({"pdf", "pptx", "docx"})
"""The files whose pages the worker looks at (`worker.visuals`)."""
MAX_ATTACHED_IMAGES = 8
"""A `read_file` part ends once it holds this many page images (T147)."""
MAX_ATTACHED_BYTES = 4_000_000
"""Most bytes of images in one part, before base64. It ends before the image that would
go over."""
LARGE_DECK_BYTES = 10_000_000
"""A PowerPoint file this large takes the worker longer to convert than `read_file` may
wait for images (22 MB: 9 to 25 s), so its first read answers at once (T149)."""
MAX_PAGES_QUEUED = 16
"""Pages one `view_page` call has drawn: those it returns and the next ones, which the
following call then finds ready (T149)."""
UNCHECKED = (
    "not checked for drawings yet; reading this part again in a few minutes {gives}"
    " the important ones. If the text refers to a figure you don't have, use"
)
NOT_SHOWN = "this app doesn't show you page images from this server"
LABEL_CHARS = 40
"""Room for one image's label and the blank lines around it."""
METAFILE_TYPES = frozenset({"image/x-emf", "image/emf", "image/x-wmf", "image/wmf"})
"""Word picture types an AI can't be shown as an image (T040 Q1)."""
NAME_ONE_FILE = (
    "Name the file by exactly one of: contentId (with its course), its CMS file "
    "link url, or archiveId (from search_archive)."
)
_PAGES = re.compile(r"([0-9]{1,6})(?:-([0-9]{1,6}))?")
"""One page or range in `view_page`'s `pages`."""
_DOT = " \N{MIDDLE DOT} "
_DASH = " \N{EM DASH} "


def register(server: GiuServer) -> None:
    """Add the file tools to `server`."""

    @server.tool(annotations=READ_ONLY)
    async def read_file(
        ctx: Context[ServerState, Any],
        contentId: int | None = None,
        url: str | None = None,
        archiveId: int | None = None,
        course: str | int | None = None,
        season: str | int | None = None,
        pages: str | int | None = None,
        slides: str | int | None = None,
        inner_path: str | None = None,
        refresh: bool = False,
    ) -> CallToolResult:
        """Read a course file: its text, with images of the pages whose
        drawings, plots or photos matter. PDF, PowerPoint, Word, Excel, Jupyter
        notebooks, text, code, images (by OCR) and ZIP archives.

        Name the file by `contentId` (from get_course) together with its
        `course` (courseId, code or name, as in get_course) and, if needed,
        `season`; or by its CMS file link `url` (`/Uploads/...`); or, for a
        student archive file, by the `archiveId` of a search_archive hit alone
        (exactly one of contentId, url and archiveId). Archive output starts
        with the label "student archive, may be outdated" and its year or
        semester: tell the student, and prefer the CMS when it has the same
        material.
        Returns Markdown with `### Page n` (or `### Slide n` for PowerPoint)
        before each page, about 10,000 tokens per call. The first call starts
        with the file's size, and the footer says how much was read, how many
        images are still to come, and the exact call for the next pages: keep
        calling it until the footer says "End of file" to cover the whole file
        and see all its images. `pages` (or `slides`)
        picks a range such as "21-40" or a single page such as 7; a range
        larger than the budget is cut, and the next call continues it. With
        neither, reading starts at page 1.
        An attached image is part of the lecture and comes right after its
        page's text, labelled with the page number: look at it and use it in
        your answer. A call with many images ends sooner, and the next one
        continues. Pages whose image isn't attached, and pages that may hold a
        drawing, are named, at the end or under their text, with the view_page
        call that shows them: call it before explaining such pages. Pages
        that OCR didn't reach are named as not read: see them with view_page,
        or tell the student they are missing.
        Nothing is left out, but lines repeated at the top or bottom of most
        pages are shown once at the start, animation build steps are folded
        into their fullest page, and empty pages share one line; read a single
        page to see it exactly as stored.
        A ZIP returns its listing; read a file inside it with `inner_path`
        (its path from the listing). A video item returns its link only;
        videos are never downloaded or transcribed. A file still being read
        returns still_processing: it has not been read, so read the other
        files first, then call it again, and never answer as if it had been
        read. refresh: true reads the course page again instead of its cached
        copy.

        To read course files: call outline first, read each file until "End of
        file", use the attached images, cite page or slide numbers, and call
        view_page for the named pages with drawings or formulas that matter.
        Completeness rule, for an answer that covers several files: don't write
        the final answer until every file reached "End of file"; read the
        others while one is still being read, then return to it; end with a
        coverage line counting the files by kind ("Read 18/18 files: 11
        lectures, 5 labs, 2 sheets.") and name any file that couldn't be read,
        and why.
        """
        reader = ctx.request_context.lifespan_context.file_reader
        if reader is None:
            raise tool_error(
                "unsupported", "Reading files isn't set up on this server."
            )
        wanted = _page_range(pages, slides)
        user = user_context(ctx, refresh=refresh)
        target = await find_any_target(
            reader, user, contentId, url, archiveId, course, season
        )
        file_opened(ctx, target)
        if isinstance(target, Target) and is_video(target.item):
            return _reply([_text(format_video(target))])
        mode = await ctx.request_context.lifespan_context.image_mode()
        return _reply(await _read(reader, user, target, wanted, inner_path, mode))

    @server.tool(annotations=READ_ONLY)
    async def view_page(
        ctx: Context[ServerState, Any],
        page: int | None = None,
        contentId: int | None = None,
        url: str | None = None,
        archiveId: int | None = None,
        course: str | int | None = None,
        season: str | int | None = None,
        inner_path: str | None = None,
        refresh: bool = False,
        pages: str | int | None = None,
    ) -> list[TextContent | ImageContent]:
        """See pages of a course file as images: a PDF page or a PowerPoint
        slide (`page` is the slide number), or a PNG or JPG file (page 1).
        For a Word file, returns every picture on that page as a separate image.
        For several pages use one call with `pages` ("3, 7, 12-14"), not one
        call per page: up to 8 images come back, each after its page number,
        and the call for any left out.

        Name the file as in read_file: by `contentId` with its `course` (and,
        if needed, `season`), by its CMS file link `url`, or by the `archiveId`
        of a search_archive hit alone; add `inner_path` for a file inside a ZIP.
        An archive page comes after the label "student archive, may be
        outdated" and its year or semester. Use it for the pages read_file
        names as having drawings, pictures or formulas without attaching their
        image, when they matter. A page
        that takes more than about 20 seconds to draw returns still_processing:
        call again a few seconds later. refresh: true reads the course page
        again instead of its cached copy.
        """
        reader = ctx.request_context.lifespan_context.file_reader
        if reader is None:
            raise tool_error(
                "unsupported", "Reading files isn't set up on this server."
            )
        asked = _asked_pages(page, pages)
        user = user_context(ctx, refresh=refresh)
        target = await find_any_target(
            reader, user, contentId, url, archiveId, course, season
        )
        file_opened(ctx, target)
        if isinstance(target, Target) and is_video(target.item):
            return [_text(format_video(target))]
        if await ctx.request_context.lifespan_context.image_mode() == "none":
            return [_text(_images_not_shown(target, inner_path, asked))]
        if pages is None and page is not None:
            return await _view(reader, user, target, page, inner_path)
        return await _view_pages(reader, user, target, asked, inner_path)


@dataclass(frozen=True)
class Target:
    """The item a `read_file` call names, on the course page it was found on."""

    resolved: ResolvedCourse
    page: CoursePage
    item: ContentItem
    removed: bool = False
    """The file is no longer on the page (T163): `item` only has its link."""

    def call(self, name: str, /, **arguments: Argument) -> str:
        """A copy-ready call naming this item, then `arguments`."""
        if self.removed and self.item.file_url is not None:
            # Its contentId may name another file by now.
            return tool_call(
                name,
                course=self.resolved.course.course_id,
                season=self.resolved.season.season_id,
                url=self.item.file_url,
                **arguments,
            )
        return tool_call(
            name,
            course=self.resolved.course.course_id,
            season=self.resolved.season.season_id,
            contentId=self.item.content_id,
            **arguments,
        )


@dataclass(frozen=True)
class ArchiveTarget:
    """The student archive file a call names by its `archiveId` (T082)."""

    entry: ArchiveEntry
    stored: StoredFile

    def call(self, name: str, /, **arguments: Argument) -> str:
        """A copy-ready call naming this archive file, then `arguments`."""
        return tool_call(name, archiveId=self.entry.id, **arguments)


type AnyTarget = Target | ArchiveTarget

REMOVED_NOTE = Markdown(
    "**This file is no longer on the course page.** The instructor removed or replaced "
    "it, so it may be out of date: say so when you use it, and check the course page "
    "for a newer version."
)


UNCHECKED_NOTE = Markdown(
    "_The course page shows no items right now, so it isn't clear whether this file is "
    "still on it._"
)


def file_opened(ctx: Context[ServerState, Any], target: AnyTarget) -> None:
    """Opening a file opens its course (T163): the next files of the course follow."""
    if isinstance(target, Target):
        course_opened(ctx, target.resolved, content_id=target.item.content_id)


async def find_any_target(
    reader: FileReader,
    user: UserContext,
    content_id: int | None,
    url: str | None,
    archive_id: int | None,
    course: str | int | None,
    season: str | int | None,
) -> AnyTarget:
    if archive_id is None:
        return await _find_target(user, content_id, url, course, season)
    if content_id is not None or url is not None:
        raise tool_error("not_found", NAME_ONE_FILE)
    if course is not None or season is not None:
        raise tool_error(
            "not_found",
            "An archiveId names a student archive file by itself: call again "
            "without course and season.",
        )
    return await _find_archive_target(reader, user, archive_id)


async def _find_archive_target(
    reader: FileReader, user: UserContext, archive_id: int
) -> ArchiveTarget:
    """The archive file `archive_id`, if the student may read it: the same rule as
    `search_archive` (T081 Q1). An unknown entry, a hidden duplicate (T080) and an
    entry the student may not see get the same answer."""
    if isinstance(archive_id, bool) or archive_id <= 0:
        raise tool_error(
            "not_found", "archiveId must be a number such as 42, from search_archive."
        )
    found = await reader.archive_file(archive_id)
    if found is not None:
        scope = await visible_archive_scope(user)
        if scope.allows(found.entry.kind, found.entry.course_code):
            return ArchiveTarget(found.entry, found.stored)
    raise tool_error(
        "not_found",
        f"There is no student archive file {archive_id} you can read. Find archive "
        f"files and their archiveIds with {code('search_archive')}.",
    )


async def _find_target(
    user: UserContext,
    content_id: int | None,
    url: str | None,
    course: str | int | None,
    season: str | int | None,
) -> Target:
    if (content_id is None) == (url is None):
        raise tool_error("not_found", NAME_ONE_FILE)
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
        cached = await read_course_page(user, resolved.course, resolved.season)
    page = cached.value
    item = _find_item(page, content_id, path)
    if cached.age is not None and (item is None or not await may_read(user, item)):
        # Not on the cached copy, or its link not recorded for this user (a page
        # cached before T042): the item may be newer, and a fresh read records it.
        with cms_errors(course_not_found(resolved.course, resolved.season)):
            cached = await read_course_page(
                user.refreshing(), resolved.course, resolved.season
            )
        page = cached.value
        item = _find_item(page, content_id, path)
    get_course = tool_call(
        "get_course",
        course=resolved.course.course_id,
        season=resolved.season.season_id,
    )
    see_items = f"Call {code(get_course)} to see its items and their contentIds."
    where = f"{course_name(resolved.course)} in this season"
    if item is not None and not await may_read(user, item):
        # The same answer as for a file that isn't there (D06).
        item = None
    elif item is None:
        removed = await _removed_item(user, resolved, content_id, path)
        if removed is not None:
            return Target(resolved, page, removed, removed=True)
    if item is None and path is None:
        raise tool_error(
            "not_found",
            f"Content {content_id} is not on the course page of {where}. {see_items}",
        )
    if item is None:
        raise tool_error(
            "not_found",
            f"That file link is not on the course page of {where}. If the file "
            f"is shown in another course, give that course and season. {see_items}",
        )
    return Target(resolved, page, item)


async def _removed_item(
    user: UserContext,
    resolved: ResolvedCourse,
    content_id: int | None,
    path: str | None,
) -> ContentItem | None:
    """The file `content_id` or `path` named when the student last saw it on this
    course page. The instructor removed or replaced it since, but the student may
    still read it (D06)."""
    path = await user.last_file_link(
        resolved.course.course_id,
        resolved.season.season_id,
        content_id=content_id,
        url=path,
    )
    if path is None or not await user.can_read_file(path):
        return None
    return ContentItem(
        content_id=content_id or 0,
        number=0,
        title=unquote(path.rsplit("/", 1)[-1]),
        type="",
        description="",
        file_url=path,
        video_url=None,
        links=(),
        seen=None,
    )


async def may_read(user: UserContext, item: ContentItem) -> bool:
    """Whether the user has an access record for the item's file (T042). Videos
    and items without a file are never downloaded, so they need none."""
    if is_video(item) or item.file_url is None:
        return True
    return await user.can_read_file(item.file_url)


def _find_item(
    page: CoursePage, content_id: int | None, path: str | None
) -> ContentItem | None:
    if path is not None:
        return _item_with_url(page, path)
    assert content_id is not None
    try:
        return find_item(page, content_id)
    except FileDownloadError:
        return None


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


async def _extracted(
    reader: FileReader, user: UserContext, target: AnyTarget, retry: str
) -> StoredFile:
    """The item's stored file, downloaded if needed, once the worker has extracted
    it (OCR batches may still be running, T101). Raises `still_processing` with the
    `retry` call while it is still being extracted, and `unsupported` if it can't be
    read. An archive file is already stored."""
    if isinstance(target, ArchiveTarget):
        stored = target.stored
    else:
        stored = await _downloaded(reader, user, target)

    state = await reader.wait_until_extracted(stored.id)
    if state.status == "failed":
        raise tool_error("unsupported", state.error or "This file can't be read.")
    if not state.readable:
        raise tool_error(
            "still_processing",
            "This file is still being read (a long or scanned file can take a few "
            "minutes) and has **not** been read yet. Read the other files that are "
            f"ready first, then call {code(retry)} again. Don't answer as if this "
            "file had been read; if it is still not ready, say which file is "
            "missing.",
        )
    return stored


async def _downloaded(
    reader: FileReader, user: UserContext, target: Target
) -> StoredFile:
    try:
        return await reader.downloader.ensure_file(user, item_file_url(target.item))
    except FileDownloadError as error:
        raise tool_error(cast(ErrorCode, error.code), str(error)) from None
    except Exception as error:
        converted = cms_tool_error(error, "The CMS has no such file any more.")
        if converted is None:
            raise
        raise converted from None


def check_inner_path(stored: StoredFile, inner_path: str | None) -> None:
    if inner_path is not None and not is_zip(stored.ext):
        raise tool_error("not_found", "inner_path is only for files inside a ZIP.")


def missing_inner_file(target: AnyTarget) -> ToolError:
    listing = target.call("read_file")
    return tool_error(
        "not_found",
        "No readable file with that inner_path in this ZIP. See its listing "
        f"for the paths: {code(listing)}",
    )


async def _read(
    reader: FileReader,
    user: UserContext,
    target: AnyTarget,
    wanted: tuple[int, int] | None,
    inner_path: str | None,
    mode: ImageMode,
) -> list[TextContent | ImageContent]:
    retry = target.call("read_file", **_retry_arguments(wanted, inner_path))
    stored = await _extracted(reader, user, target, retry)
    check_inner_path(stored, inner_path)
    slides = text_extension(stored, inner_path) in SLIDE_EXTENSIONS
    total = await reader.page_count(stored.id, inner_path or "")
    if total == 0:
        if inner_path is not None:
            raise missing_inner_file(target)
        return [_text(compose(heading_of(target, None), "_(this file has no text)_"))]

    first, stop = wanted if wanted is not None else (1, total)
    noun = "slides" if slides else "pages"
    if first > total:
        raise tool_error(
            "not_found",
            f"This file has {total} {noun if total != 1 else noun[:-1]}; "
            f"ask for {noun} 1\N{EN DASH}{total} or fewer.",
        )
    stop = min(stop, total)
    # A read of exactly one page is that page's own text, uncompacted (T084).
    single = wanted is not None and first == stop
    deadline = reader.clock() + reader.image_wait_seconds
    large_deck = slides and stored.size_bytes >= LARGE_DECK_BYTES
    while True:
        text = await FileText.load(
            reader,
            target,
            stored,
            inner_path,
            total,
            only=first if single else None,
            mode=mode,
        )
        size = text.size_line() if first == 1 else ""
        units = [(first, first)]
        if not single:
            units = chunk_units(text.compacted, first, stop)
        last = plan_chunk(units, text.fits(stop, size)) if not single else first
        if not text.unfinished(first, last) or reader.clock() >= deadline:
            break
        if not await reader.wait_for_images(
            stored.id,
            inner_path or "",
            first,
            last,
            deadline,
            slow_to_look_at=large_deck,
        ):
            break
    paths = text.image_paths(first, last)
    images: dict[int, bytes] = {}
    if paths:
        images, too_many = await reader.read_images(paths, MAX_ATTACHED_BYTES)
        if too_many is not None:
            last = max(end for _, end in units if end < too_many)
    scans = text.scan_paths(first, last)
    if scans:
        left = MAX_ATTACHED_BYTES - sum(map(len, images.values()))
        images |= (await reader.read_images(scans, left))[0]
    return text.content(first, last, stop, size, alone=single, images=images)


@dataclass(frozen=True)
class FileText:
    """A stored file's (or inner file's) compacted text and how `read_file` shows
    it. `outline` sizes files with it too, so its numbers match `read_file`'s.

    While OCR batches still run (T101), `pending_ocr` holds the file's pages still
    waiting, by inner path. Pending pages without text are left out of `compacted`
    (they aren't "no text" pages) and listed on their own line instead. So are the
    pages OCR didn't reach in time, `unread` (T144)."""

    target: AnyTarget
    stored: StoredFile
    inner_path: str | None
    total: int
    rows: list[StoredPage]
    compacted: CompactFile
    pending_ocr: Mapping[str, PendingOcr] = field(default_factory=dict)
    unread: frozenset[int] = frozenset()
    mode: ImageMode = "attached"
    """What the student's AI app does with images (T149)."""

    @classmethod
    async def load(
        cls,
        reader: FileReader,
        target: AnyTarget,
        stored: StoredFile,
        inner_path: str | None,
        total: int,
        *,
        only: int | None = None,
        mode: ImageMode = "attached",
    ) -> "FileText":
        """The file's `total` pages, or only page `only` (for a read of one page
        after the first, which is shown as stored)."""
        inner = inner_path or ""
        if only is not None and only > 1:
            rows = await reader.pages(stored.id, inner, only, only)
            unread = (await reader.unread_pages(stored.id)).get(inner, frozenset())
        else:
            # Compaction needs the whole file: headers repeat across it (T084).
            rows = await reader.pages(stored.id, inner, 1, total)
            unread = frozenset(r.page_no for r in rows if r.text == PAGE_NOT_READ)
        pending_ocr = await reader.pending_ocr(stored.id)
        waiting = _waiting(rows, pending_ocr.get(inner, PendingOcr()))
        kind = kind_of(text_extension(stored, inner_path))
        shown = [row for row in rows if row.page_no not in waiting | unread]
        return cls(
            target,
            stored,
            inner_path,
            total,
            rows,
            compact(shown, kind),
            pending_ocr,
            unread,
            mode,
        )

    @cached_property
    def slides(self) -> bool:
        return text_extension(self.stored, self.inner_path) in SLIDE_EXTENSIONS

    @cached_property
    def pending(self) -> PendingOcr:
        """This file's (or inner file's) pages still waiting for OCR (T101)."""
        return self.pending_ocr.get(self.inner_path or "", PendingOcr())

    @cached_property
    def waiting(self) -> frozenset[int]:
        """The pending pages left out of `compacted`: those without text yet."""
        return _waiting(self.rows, self.pending)

    @cached_property
    def title(self) -> str:
        return heading_of(self.target, self.inner_path)

    @cached_property
    def zip_hint(self) -> str:
        if self.inner_path is not None or not is_zip(self.stored.ext):
            return ""
        example = self.target.call("read_file", inner_path="folder/file.pdf")
        return (
            f"_(to read a file in this ZIP, call {code(example)} with its path "
            "from the listing)_"
        )

    @cached_property
    def by_number(self) -> dict[int, StoredPage]:
        return {row.page_no: row for row in self.rows}

    def view_call(self, page_no: int) -> str:
        return self.view_calls([page_no])

    def view_calls(self, numbers: Sequence[int]) -> str:
        """The one `view_page` call that opens pages `numbers`."""
        return _view_call(self.target, self.inner_path, numbers)

    @cached_property
    def page_call(self) -> Callable[[int], str] | None:
        """`view_call`, unless the app shows no page image."""
        return self.view_call if self.mode != "none" else None

    @cached_property
    def images_on(self) -> bool:
        """Whether lecture images are switched on (T145)."""
        return any(row.visual != "off" for row in self.rows)

    def image_paths(self, start: int, end: int) -> dict[int, str]:
        """The images to attach to pages `start` to `end`, in reading order: those of
        the important pages already drawn."""
        if not self.images_on or self.mode != "attached":
            return {}
        paths = {n: self.by_number[n].image_path for n in self.important(start, end)}
        return {number: path for number, path in paths.items() if path is not None}

    def scans(self, start: int, end: int) -> list[int]:
        """The important pages of a scan that OCR hasn't read yet: until then, their
        image is all there is of them."""
        if not self.images_on:
            return []
        return [
            number
            for number in sorted(self.waiting)
            if start <= number <= end and self.by_number[number].visual == "important"
        ]

    def scan_paths(self, start: int, end: int) -> dict[int, str]:
        """The images of `scans` to attach, in the places the pages with text leave."""
        if self.mode != "attached":
            return {}
        left = MAX_ATTACHED_IMAGES - len(self.image_paths(start, end))
        paths = {n: self.by_number[n].image_path for n in self.scans(start, end)}
        ready = [(number, path) for number, path in paths.items() if path is not None]
        return dict(ready[:left])

    def unfinished(self, start: int, end: int) -> bool:
        """Whether it is worth waiting for the worker to look at, or draw, one of these
        pages: only their numbers matter to an app that opens them with `view_page`,
        and one that shows no images gets its text at once. A page where the extraction
        saw no picture or drawing is almost never important, so it isn't waited for."""
        if self.mode == "none":
            return False
        return self.images_on and any(
            (row.visual_queued and self.mode == "attached")
            or (self.drawn_type and row.visual == "unchecked" and row.has_images)
            for row in self.rows
            if start <= row.page_no <= end
        )

    @cached_property
    def drawn_type(self) -> bool:
        """Whether the worker looks at this file's pages."""
        return render_type(self.stored.ext, self.inner_path or "") in DRAWN_EXTENSIONS

    def image_count(self, start: int, end: int) -> int:
        """How many images pages `start` to `end` count for in a part: the important
        pages with an image or about to get one, so a part ends at the same page
        whichever is ready. The same for an app that opens them with one `view_page`
        call, which returns as many."""
        if not self.images_on or self.mode == "none":
            return 0
        rows = (self.by_number[number] for number in self.important(start, end))
        return sum(row.image_path is not None or row.visual_queued for row in rows)

    @cached_property
    def all_important(self) -> list[int]:
        return self.important(1, self.total) if self.images_on else []

    @cached_property
    def last_unchecked(self) -> int:
        """The last page the worker hasn't looked at yet, 0 if there is none."""
        return max((r.page_no for r in self.rows if r.visual == "unchecked"), default=0)

    @cached_property
    def ordered(self) -> list[CompactPage]:
        return [page for _, page in sorted(self.compacted.pages.items())]

    def between(self, start: int, end: int) -> list[CompactPage]:
        """The pages from `start` to `end`. Sizing a long book asks for thousands of
        ranges, so this doesn't go through the whole file."""
        number = attrgetter("page_no")
        first = bisect_left(self.ordered, start, key=number)
        return self.ordered[first : bisect_right(self.ordered, end, key=number)]

    def to_come(self, last: int) -> str:
        """What an unfinished part says about the images after page `last` (T147).
        Nothing in a read of one later page, which loads only that page."""
        if self.mode == "none" or not self.images_on or len(self.rows) < self.total:
            return ""
        noun = "slide" if self.slides else "page"
        count = len(self.all_important) - bisect_right(self.all_important, last)
        if count:
            pages, images = (noun, "an important image")
            if count > 1:
                pages, images = (f"{noun}s", "important images")
            return f"{count} more {pages} with {images} still to come."
        if self.drawn_type and last < self.last_unchecked:
            return f"The {noun}s after this may have images too."
        return ""

    def important(self, start: int, end: int) -> list[int]:
        return self.shown_at("important", start, end)

    def shown_at(self, level: Level, start: int, end: int) -> list[int]:
        """The pages of `level` from `start` to `end`. A folded build step has nothing
        to see but its text, so none of them is hidden."""
        return [p.page_no for p in self.between(start, end) if p.level == level]

    def output(
        self, start: int, end: int, until: int, size: str, alone: bool = False
    ) -> str:
        """The text for pages `start` to `end` of a read asking up to `until`, with no
        image attached; `alone` for one page, uncompacted."""
        [text] = self._segments(start, end, until, size, alone, {})
        return text

    def content(
        self,
        start: int,
        end: int,
        until: int,
        size: str,
        *,
        alone: bool,
        images: Mapping[int, bytes],
    ) -> list[TextContent | ImageContent]:
        """`output` with each of `images` after its page's text and label. Those of
        `scans` come last, after the line that says OCR is still running."""
        texts = self._segments(start, end, until, size, alone, images)
        content: list[TextContent | ImageContent] = [_text(texts[0])]
        for data, text in zip(images.values(), texts[1:], strict=True):
            content.append(_image(data, _image_mime_type(data)))
            content.append(_text(text))
        return content

    def _segments(
        self,
        start: int,
        end: int,
        until: int,
        size: str,
        alone: bool,
        images: Mapping[int, bytes],
    ) -> list[str]:
        """The text before, between and after `images`."""
        slides = self.slides
        if alone:
            row = self.by_number.get(start)
            blocks = (
                []
                if row is None or start in self.waiting | self.unread
                else [Block(_page(row, slides, self.page_call), start)]
            )
        else:
            blocks = render_chunk(self.compacted, start, end, self.page_call, slides)
        unit = "slide" if slides else "page"
        segments = [[self.title, size if start == 1 else ""]]

        def attach(page: int) -> None:
            count = f"Image {len(segments)} of {len(images)}"
            segments[-1].append(Markdown(f"_{count}: {unit} {page}_"))
            segments.append([])

        for block in blocks:
            segments[-1].append(block.text)
            if block.page is not None and block.page in images:
                attach(block.page)
        segments[-1] += _pending_lines(self.pending, start, end, slides)
        for page in self.scans(start, end):
            if page in images:
                attach(page)
        segments[-1].append(self.unread_line(start, end))
        segments[-1] += self.image_lines(start, end, images)
        segments[-1].append(self.zip_hint)
        footer = _read_footer(
            self.target,
            self.inner_path,
            slides,
            start,
            end,
            until,
            self.total,
            self.pending_end() or self.unread_end(),
            self.to_come(end),
        )
        return [
            *(compose(*segment) for segment in segments[:-1]),
            compose(*segments[-1], footer=footer),
        ]

    def image_lines(self, start: int, end: int, attached: Container[int]) -> list[str]:
        """The pages with something to see whose image isn't attached, and those the
        worker hasn't looked at yet (T145 requirement 3)."""
        if not self.images_on:
            return []
        pages = sorted([*self.important(start, end), *self.scans(start, end)])
        important = [n for n in pages if n not in attached]
        maybe = self.shown_at("maybe", start, end)
        unchecked = []
        if self.drawn_type:
            unchecked = [
                page.page_no
                for page in self.between(start, end)
                if page.visual == "unchecked" and page.level == "none"
            ]
        noun = "Slide" if self.slides else "Page"
        if self.mode == "none":
            return _not_shown_lines(noun, important, maybe, unchecked)
        if self.mode == "on_request":
            state = (
                "**important drawings**, part of the lecture, not shown by "
                "read_file in this app. Before you explain this part, use"
            )
            gives = "names"
        else:
            state = "**image not attached**. Part of the lecture: use"
            gives = "attaches"
        lines: list[str] = []
        for numbers, about in (
            (important, state),
            (maybe, "may hold a drawing or picture. Use"),
        ):
            if numbers:
                lines.append(
                    Markdown(
                        f"_{numbers_text(noun, numbers)}: {about} "
                        f"{code(self.view_calls(numbers))} to see "
                        f"{'it' if len(numbers) == 1 else 'them'}._"
                    )
                )
        if unchecked:
            lines.append(
                Markdown(
                    f"_{numbers_text(noun, unchecked)}: "
                    f"{UNCHECKED.format(gives=gives)} "
                    f"{code(self.view_call(unchecked[0]))} to see its {noun.lower()}._"
                )
            )
        return lines

    def fits(self, until: int, size: str) -> Callable[[int, int], bool]:
        """Whether pages fit in one call: at most `MAX_ATTACHED_IMAGES` images, and
        their text with the images' labels within the token budget."""

        def fit(start: int, end: int) -> bool:
            images = self.image_count(start, end)
            return images <= MAX_ATTACHED_IMAGES and fits_budget(
                self.output(start, end, until, size) + " " * (LABEL_CHARS * images)
            )

        return fit

    def size(self) -> tuple[int, int]:
        """About how many tokens reading the whole file takes, and in how many
        `read_file` calls: the chunks a reader following the footers gets."""
        widest = size_line(self.total, 10**12, 10**9, self.slides)
        whole = plan_chunks(
            self.compacted, 1, self.total, self.fits(self.total, widest)
        )
        tokens = sum(
            estimate_tokens(self.output(start, end, self.total, widest))
            for start, end in whole
        )
        return tokens, len(whole)

    def size_line(self) -> str:
        """The first chunk's size line (T085 Q3)."""
        tokens, calls = self.size()
        return size_line(self.total, tokens, calls, self.slides)

    def pending_end(self) -> str | None:
        """The last chunk's end while OCR batches still run (T101), with the call
        that reads the pending pages again; `None` when nothing is pending. A ZIP's
        listing gives the call for each of its files still in OCR."""
        if self.inner_path is None and is_zip(self.stored.ext):
            paths = sorted(path for path in self.pending_ocr if path)
            if not paths:
                return None
            calls = ", ".join(
                code(self.target.call("read_file", inner_path=path)) for path in paths
            )
            files = (
                "1 file in this ZIP is"
                if len(paths) == 1
                else f"{len(paths)} files in this ZIP are"
            )
            them = "it" if len(paths) == 1 else "them"
            return (
                f"End of file, but {files} still being read: read {them} again "
                f"later with {calls}."
            )
        numbers = sorted(self.pending.pages | self.pending.images)
        if not numbers:
            return None
        noun = "slides" if self.slides else "pages"
        shown: Argument = (
            numbers[0] if len(numbers) == 1 else f"{numbers[0]}-{numbers[-1]}"
        )
        again = self.target.call(
            "read_file", **inner_arguments(self.inner_path), **{noun: shown}
        )
        listed = numbers_text(noun, numbers)
        verb, them = ("is", "it") if len(numbers) == 1 else ("are", "them")
        return (
            f"End of file, but {listed} {verb} still being read: read {them} again "
            f"later with {code(again)}."
        )

    def unread_line(self, first: int, last: int) -> str:
        """The line naming this chunk's pages OCR didn't reach in time (T144)."""
        shown = sorted(number for number in self.unread if first <= number <= last)
        if not shown:
            return ""
        noun = "Slide" if self.slides else "Page"
        them = "it" if len(shown) == 1 else "them"
        action = f"Use {code(self.view_calls(shown))} to see {them}"
        if self.mode == "none":
            action = f"Tell the student you can't read {them}"
        return Markdown(
            f"_{numbers_text(noun, shown)}: **not read**, {LIMIT_REACHED}. {action}._"
        )

    def unread_end(self) -> str | None:
        """The last chunk's end when OCR didn't reach every page in time (T144)."""
        if not self.unread:
            return None
        numbers = sorted(self.unread)
        listed = numbers_text("slides" if self.slides else "pages", numbers)
        verb, them, missing = (
            ("was", "it", "it is")
            if len(numbers) == 1
            else ("were", "them", "they are")
        )
        see = f"see {them} with {code(self.view_calls(numbers))}, or "
        return (
            f"End of file, but {listed} {verb} not read, {LIMIT_REACHED}: "
            f"{see if self.mode != 'none' else ''}tell the student {missing} missing."
        )


def _not_shown_lines(
    noun: str, important: Sequence[int], maybe: Sequence[int], unchecked: Sequence[int]
) -> list[str]:
    """The same pages as `FileText.image_lines`, for an app that shows no images."""
    lines = []
    if important:
        lines.append(
            f"_{numbers_text(noun, important)}: **important drawings you can't see**: "
            f"{NOT_SHOWN}. Tell the student which {noun.lower()}s to open in the file "
            "themselves, and don't guess what they show._"
        )
    if maybe:
        lines.append(
            f"_{numbers_text(noun, maybe)}: may hold a drawing or picture you can't "
            "see. If the text refers to one, say so._"
        )
    if unchecked:
        lines.append(
            f"_{numbers_text(noun, unchecked)}: not checked for drawings yet. If the "
            "text refers to a figure, say you can't see it._"
        )
    return [Markdown(line) for line in lines]


def _waiting(rows: Sequence[StoredPage], pending: PendingOcr) -> frozenset[int]:
    return frozenset(
        row.page_no
        for row in rows
        if row.page_no in pending.pages and not row.text.strip()
    )


def text_extension(stored: StoredFile, inner_path: str | None) -> str:
    """The extension of the text read: the inner file's in a ZIP, else the file's."""
    return file_extension(inner_path) if inner_path is not None else stored.ext


def _read_footer(
    target: AnyTarget,
    inner_path: str | None,
    slides: bool,
    first: int,
    last: int,
    until: int,
    total: int,
    pending_end: str | None = None,
    to_come: str = "",
) -> str:
    """`read_file`'s progress footer (T085). The next call reads the rest of the
    asked range, and once that is done, the rest of the file; the server cuts
    it at the token budget. `pending_end` replaces the last chunk's end while
    OCR batches still run (T101)."""
    noun = "slides" if slides else "pages"
    following = (last + 1, until) if last < until else (last + 1, total)
    next_call = None
    if last < total:
        next_call = target.call(
            "read_file",
            **inner_arguments(inner_path),
            **{noun: f"{following[0]}-{following[1]}"},
        )
    every = f"all {total} {noun if total != 1 else noun[:-1]}"
    return chunk_footer(
        unit=noun,
        first=first,
        last=last,
        total=total,
        next_call=next_call,
        end=pending_end or f"End of file: {every} read.",
        progress=True,
        range_done=last == until,
        to_come=to_come,
    )


def size_line(total: int, tokens: int, calls: int, slides: bool) -> str:
    """The first chunk's size line (T085 Q3): `_60 pages, about 18,000 tokens:
    about 2 calls to read it all._`"""
    size, calls_text = size_parts(total, tokens, calls, slides)
    return Markdown(f"_{size}: {calls_text} to read it all._")


def size_parts(total: int, tokens: int, calls: int, slides: bool) -> tuple[str, str]:
    """`("60 pages, about 18,000 tokens", "about 2 calls")`, rounded as `read_file`
    shows them (`outline` uses the same words, T086)."""
    noun = ("slide" if slides else "page") + ("" if total == 1 else "s")
    step = 1000 if tokens >= 1000 else 100
    rounded = max(step, round(tokens / step) * step)
    calls_text = "1 call" if calls == 1 else f"about {calls} calls"
    return f"{total} {noun}, about {rounded:,} tokens", calls_text


def _pending_lines(
    pending: PendingOcr, first: int, last: int, slides: bool
) -> list[str]:
    """The lines listing this chunk's pages still in OCR (T101)."""
    noun = "Slide" if slides else "Page"
    lines: list[str] = []
    for found, plural, singular in (
        (
            pending.pages,
            "OCR still running \N{EM DASH} read this file again later for their text",
            "OCR still running \N{EM DASH} read this file again later for its text",
        ),
        (pending.images, "image text still being read", "image text still being read"),
    ):
        shown = sorted(number for number in found if first <= number <= last)
        if shown:
            about = singular if len(shown) == 1 else plural
            lines.append(Markdown(f"_{numbers_text(noun, shown)}: {about}._"))
    return lines


def _runs(numbers: Sequence[int]) -> list[tuple[int, int]]:
    """`numbers` as `(first, last)` runs of consecutive ones, in order."""
    runs: list[tuple[int, int]] = []
    for number in sorted(numbers):
        if runs and number == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], number)
        else:
            runs.append((number, number))
    return runs


def numbers_text(noun: str, numbers: Sequence[int]) -> str:
    """`Page 4`, `pages 7, 9` or `pages 6\N{EN DASH}40, 42`: runs of three or
    more as ranges. `noun` is plural or capitalised singular."""
    singular = noun.removesuffix("s")
    plural = singular + "s"
    parts = []
    for first, last in _runs(numbers):
        if last - first >= 2:
            parts.append(f"{first}\N{EN DASH}{last}")
        else:
            parts.extend(str(number) for number in range(first, last + 1))
    return f"{singular if len(numbers) == 1 else plural} {', '.join(parts)}"


def _asked_pages(page: int | None, pages: str | int | None) -> list[tuple[int, int]]:
    """The pages a `view_page` call asks for, as ranges in the order given: `page`,
    then those of `pages`, such as "3, 7, 12-14" (T149)."""
    asked = [] if page is None else [str(page)]
    if pages is not None:
        text = re.sub(r"\s*[-\N{EN DASH}]\s*", "-", str(pages).strip(" []"))
        asked += [part for part in re.split(r"[,;\s]+", text) if part]
    ranges = []
    for part in asked:
        found = _PAGES.fullmatch(part)
        first = int(found[1]) if found else 0
        last = int(found[2] or found[1]) if found else 0
        if first < 1 or last < first:
            raise tool_error(
                "not_found",
                "page must be a page number such as 7, and pages a list such as "
                '"3, 7, 12-14".',
            )
        ranges.append((first, last))
    if not ranges:
        raise tool_error(
            "not_found",
            'Give page, such as 7, or pages for several, such as "3, 7, 12-14".',
        )
    return ranges


def _pages_argument(numbers: Sequence[int]) -> str:
    """`numbers` as `view_page` takes them in `pages`: `3, 7, 12-14`."""
    return ", ".join(
        str(first) if first == last else f"{first}-{last}"
        for first, last in _runs(numbers)
    )


def _view_call(
    target: AnyTarget, inner_path: str | None, numbers: Sequence[int]
) -> str:
    inner = inner_arguments(inner_path)
    if len(numbers) == 1:
        return target.call("view_page", **inner, page=numbers[0])
    return target.call("view_page", **inner, pages=_pages_argument(numbers))


def _images_not_shown(
    target: AnyTarget, inner_path: str | None, asked: Sequence[tuple[int, int]]
) -> str:
    """`view_page`'s reply to an app that shows no images (T149)."""
    first = min(start for start, _ in asked)
    last = max(end for _, end in asked)
    read = target.call(
        "read_file",
        **inner_arguments(inner_path),
        pages=first if first == last else f"{first}-{last}",
    )
    return compose(
        heading_of(target, inner_path),
        f"_No image: {NOT_SHOWN}. Tell the student you can't see it, and which page or "
        "slide to open in the file themselves; don't guess what it shows._",
        f"Its text: {code(read)}",
    )


@dataclass(frozen=True)
class Viewed:
    """A file `view_page` can show pages of."""

    stored: StoredFile
    inner_path: str | None
    file_type: str
    total: int

    @property
    def noun(self) -> str:
        return "slide" if self.file_type in SLIDE_EXTENSIONS else "page"

    @property
    def word(self) -> bool:
        return self.file_type in WORD_EXTENSIONS

    def no_page(self) -> ToolError:
        noun, total = self.noun, self.total
        ask = (
            f"1 {noun}; ask for {noun} 1"
            if total == 1
            else f"{total} {noun}s; ask for one of {noun}s 1\N{EN DASH}{total}"
        )
        return tool_error("not_found", f"This file has {ask}.")


async def _viewed(
    reader: FileReader,
    user: UserContext,
    target: AnyTarget,
    inner_path: str | None,
    retry: str,
) -> Viewed:
    stored = await _extracted(reader, user, target, retry)
    check_inner_path(stored, inner_path)
    inner = inner_path or ""
    total = await reader.page_count(stored.id, inner)
    viewed = Viewed(stored, inner_path, render_type(stored.ext, inner), total)
    if total == 0 and inner_path is not None:
        raise missing_inner_file(target)
    if inner_path is None and is_zip(stored.ext):
        listing = target.call("read_file")
        raise tool_error(
            "unsupported",
            "A ZIP has no pages of its own: name a file in it with inner_path, "
            f"using the paths in its listing: {code(listing)}",
        )
    if total == 0:
        raise tool_error("not_found", f"This file has no {viewed.noun}s to show.")
    return viewed


async def _view(
    reader: FileReader,
    user: UserContext,
    target: AnyTarget,
    page_no: int,
    inner_path: str | None,
) -> list[TextContent | ImageContent]:
    """`view_page` for one `page`: its image alone, as before `pages` existed."""
    content = await _view_content(reader, user, target, page_no, inner_path)
    if isinstance(target, ArchiveTarget):
        content.insert(0, _text(_archive_view_label(target, inner_path, [page_no])))
    return content


async def _view_content(
    reader: FileReader,
    user: UserContext,
    target: AnyTarget,
    page_no: int,
    inner_path: str | None,
) -> list[TextContent | ImageContent]:
    retry = _view_call(target, inner_path, [page_no])
    viewed = await _viewed(reader, user, target, inner_path, retry)
    if page_no > viewed.total:
        raise viewed.no_page()
    if viewed.word:
        return await _word_page(reader, target, viewed.stored, inner_path, page_no)
    found = await reader.wait_until_rendered(
        viewed.stored.id, inner_path or "", [page_no]
    )
    request = found[page_no]
    if request.status == "ready":
        assert request.image_path is not None
        data = await reader.read_image(request.image_path)
        return [_image(data, _image_mime_type(data))]
    raise _no_image(target, viewed, request, page_no, retry)


def _no_image(
    target: AnyTarget, viewed: Viewed, request: RenderRequest, page_no: int, retry: str
) -> ToolError:
    """Why a page has no image to show."""
    noun = viewed.noun
    if request.status == "queued":
        return tool_error(
            "still_processing",
            f"This {noun} is being drawn as an image. Try again in a few seconds: "
            f"{code(retry)}",
        )
    if request.status == "failed":
        return tool_error(
            "unsupported",
            f"This {noun} can't be shown as an image. {request.error or ''}".strip(),
        )
    if request.status == "not_found":
        return tool_error("not_found", f"This file has no {noun} {page_no}.")
    read = target.call("read_file", **inner_arguments(viewed.inner_path))
    return tool_error(
        "unsupported",
        "This file has no page images: only PDF pages, PowerPoint slides, Word "
        f"pictures and PNG or JPG files can be shown. Read its text with {code(read)}.",
    )


async def _view_pages(
    reader: FileReader,
    user: UserContext,
    target: AnyTarget,
    asked: Sequence[tuple[int, int]],
    inner_path: str | None,
) -> list[TextContent | ImageContent]:
    """`view_page` for several `pages` (T149): each image after its page number, as
    many as `read_file` attaches to a part. The pages without one are named at the end,
    with one call for those that are still to come."""
    listed = ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in asked)
    retry = target.call("view_page", **inner_arguments(inner_path), pages=listed)
    viewed = await _viewed(reader, user, target, inner_path, retry)
    total = viewed.total
    numbers = list(
        dict.fromkeys(n for a, b in asked for n in range(a, min(b, total) + 1))
    )
    if not numbers:
        raise viewed.no_page()
    show = _word_pages if viewed.word else _drawn_pages
    shown, later, notes = await show(reader, target, viewed, numbers)
    noun = viewed.noun
    content: list[TextContent | ImageContent] = []
    if isinstance(target, ArchiveTarget):
        label = _archive_view_label(target, inner_path, sorted(shown) or numbers)
        content.append(_text(label))
    for index, (number, parts) in enumerate(shown.items(), start=1):
        of = f" ({index} of {len(shown)})" if len(shown) > 1 else ""
        content += [_text(Markdown(f"_{noun.title()} {number}{of}:_")), *parts]
    if later:
        them = "it" if len(later) == 1 else "them"
        notes.append(
            f"_{numbers_text(noun.title(), later)}: **not in this reply yet**. Use "
            f"{code(_view_call(target, inner_path, later))} to see {them}._"
        )
    if any(end > total for _, end in asked):
        has = f"{total} {noun}{'' if total == 1 else 's'}"
        notes.append(f"_This file has only {has}._")
    if notes:
        content.append(_text(compose(*(Markdown(note) for note in notes))))
    return content


type Shown = tuple[
    dict[int, Sequence[TextContent | ImageContent]], list[int], list[str]
]
"""What each shown page gives, the pages to ask for again, and notes on the others."""


async def _drawn_pages(
    reader: FileReader, target: AnyTarget, viewed: Viewed, numbers: Sequence[int]
) -> Shown:
    now = numbers[:MAX_ATTACHED_IMAGES]
    later = list(numbers[MAX_ATTACHED_IMAGES:])
    soon = numbers[MAX_ATTACHED_IMAGES:MAX_PAGES_QUEUED]
    found = await reader.wait_until_rendered(
        viewed.stored.id, viewed.inner_path or "", now, soon
    )
    paths = {n: found[n].image_path for n in now if found[n].status == "ready"}
    queued = [n for n in now if found[n].status == "queued"]
    # When all of several pages failed, each is named below, and the pages after them.
    all_failed = len(numbers) > 1 and all(found[n].status == "failed" for n in now)
    if not paths and not all_failed:
        first = queued[0] if queued else now[0]
        retry = _view_call(target, viewed.inner_path, numbers)
        raise _no_image(target, viewed, found[first], first, retry)
    images, stop = await reader.read_images(
        {n: path for n, path in paths.items() if path is not None}, MAX_ATTACHED_BYTES
    )
    ready = list(paths)
    over = ready[ready.index(stop) :] if stop is not None else []
    later = sorted([*queued, *over, *later])
    noun = viewed.noun.title()
    notes = [
        f"_{noun} {n}: can't be shown as an image. {found[n].error or ''}".rstrip()
        + "_"
        for n in now
        if found[n].status not in ("ready", "queued")
    ]
    # An image over the limit by itself, or one that can't be read: alone, as `page`.
    notes += [
        f"_{noun} {n}: use {code(_view_call(target, viewed.inner_path, [n]))} to see "
        "it by itself._"
        for n in ready
        if n not in images and n not in over
    ]
    return (
        {n: [_image(data, _image_mime_type(data))] for n, data in images.items()},
        later,
        notes,
    )


async def _word_pages(
    reader: FileReader, target: AnyTarget, viewed: Viewed, numbers: Sequence[int]
) -> Shown:
    """The pictures of each page, until the next page's would go over a limit. The
    first page has all of its own, as with `page`."""
    shown: dict[int, Sequence[TextContent | ImageContent]] = {}
    count = size = 0
    for index, number in enumerate(numbers):
        if index == MAX_PAGES_QUEUED:
            return shown, list(numbers[index:]), []
        parts = await _word_page(
            reader, target, viewed.stored, viewed.inner_path, number
        )
        images = [part for part in parts if isinstance(part, ImageContent)]
        count += len(images)
        size += sum(len(image.data) * 3 // 4 for image in images)
        if shown and (count > MAX_ATTACHED_IMAGES or size > MAX_ATTACHED_BYTES):
            return shown, list(numbers[index:]), []
        shown[number] = parts
    return shown, [], []


async def _word_page(
    reader: FileReader,
    target: AnyTarget,
    stored: StoredFile,
    inner_path: str | None,
    page_no: int,
) -> list[TextContent | ImageContent]:
    """Every picture on a Word page, in document order (T040 Q1). EMF and WMF
    pictures can't be shown as images, so they are left out with a note."""
    try:
        pictures = await reader.word_pictures(stored, inner_path or "", page_no)
    except ExtractError as error:
        raise tool_error("unsupported", str(error)) from None
    shown = [picture for picture in pictures if not _is_metafile(picture)]
    left_out = len(pictures) - len(shown)
    content: list[TextContent | ImageContent] = [
        _image(picture.data, picture.content_type) for picture in shown
    ]
    if left_out:
        what = (
            "1 EMF or WMF picture"
            if left_out == 1
            else f"{left_out} EMF or WMF pictures"
        )
        content.append(
            TextContent(
                type="text",
                text=f"_({what} on this page left out: "
                "this format can't be shown as an image)_",
            )
        )
    if not pictures:
        read = target.call("read_file", **inner_arguments(inner_path), pages=page_no)
        content.append(
            TextContent(
                type="text",
                text=f"_(page {page_no} has no pictures; read its text with "
                f"{code(read)})_",
            )
        )
    return content


def _is_metafile(picture: EmbeddedImage) -> bool:
    return picture.content_type.lower() in METAFILE_TYPES


def _reply(content: list[TextContent | ImageContent]) -> CallToolResult:
    """`read_file`'s result. Until T145 the tool published an output schema: an app that
    still holds it rejects a reply without structured content, so a reply that is only
    text has it, in the old shape. A reply with images must not: Claude Code shows
    nothing but the structured content when there is some
    (anthropics/claude-code#54737)."""
    texts = [part.text for part in content if isinstance(part, TextContent)]
    if len(texts) < len(content):
        return CallToolResult(content=list(content))
    return CallToolResult(
        content=list(content), structured_content={"result": "\n\n".join(texts)}
    )


def _text(text: str) -> TextContent:
    return TextContent(type="text", text=text)


def _image(data: bytes, mime_type: str) -> ImageContent:
    return ImageContent(
        type="image", data=base64.b64encode(data).decode(), mime_type=mime_type
    )


def _image_mime_type(data: bytes) -> str:
    """A page image's type from its bytes: rendered pages are PNG, and a PNG or JPG
    file is returned as it is, whatever its extension says."""
    return "image/jpeg" if data.startswith(JPEG_SIGNATURE) else "image/png"


def inner_arguments(inner_path: str | None) -> dict[str, Argument]:
    return {} if inner_path is None else {"inner_path": inner_path}


def _retry_arguments(
    wanted: tuple[int, int] | None, inner_path: str | None
) -> dict[str, Argument]:
    arguments = inner_arguments(inner_path)
    if wanted is not None:
        arguments["pages"] = f"{wanted[0]}-{wanted[1]}"
    return arguments


def heading_of(target: AnyTarget, inner_path: str | None) -> str:
    if isinstance(target, ArchiveTarget):
        return _archive_heading(target, inner_path)
    item = target.item
    title = escape_markdown(f"{item.number}. {item.title}".strip())
    ids = inline_id("contentId", item.content_id)
    note = ""
    if target.removed:
        title = escape_markdown(item.title)
        ids = inline_id("url", item.file_url or "")
        # A page without any item is more likely faulty than emptied.
        has_items = any(week.items for week in target.page.weeks)
        note = REMOVED_NOTE if has_items else UNCHECKED_NOTE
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
    return compose(heading(Markdown(f"{title} ({ids})")), file_line, note)


def _archive_label(entry: ArchiveEntry) -> str:
    """The first line of archive output (P09 R7, design-system.md#student-archive-hits):
    the label, then the year or semester."""
    semester = escape_markdown(entry.semester or SEMESTER_UNKNOWN)
    return f"_{ARCHIVE_LABEL}_{_DASH}{semester}"


def _archive_ids(target: ArchiveTarget, inner_path: str | None) -> Markdown:
    ids = inline_id("archiveId", target.entry.id)
    if inner_path is not None:
        ids = Markdown(f"{ids}, {inline_id('inner_path', inner_path)}")
    return ids


def _archive_name(entry: ArchiveEntry) -> str:
    return escape_markdown(entry.rel_path.rsplit("/", 1)[-1])


def _archive_heading(target: ArchiveTarget, inner_path: str | None) -> str:
    entry = target.entry
    title = heading(
        Markdown(f"{_archive_name(entry)} ({_archive_ids(target, inner_path)})")
    )
    about = [entry.kind.replace("_", " ")]
    if entry.course_code is not None:
        about.insert(0, escape_markdown(entry.course_code))
    return compose(
        _archive_label(entry),
        title,
        f"{_DOT.join(about)}. _Prefer the CMS when it has the same material._",
    )


def _archive_view_label(
    target: ArchiveTarget, inner_path: str | None, numbers: Sequence[int]
) -> str:
    entry = target.entry
    slides = render_type(target.stored.ext, inner_path or "") in SLIDE_EXTENSIONS
    return (
        f"{_archive_label(entry)}{_DOT}**{_archive_name(entry)}**{_DOT}"
        f"{numbers_text('slides' if slides else 'pages', numbers)} "
        f"({_archive_ids(target, inner_path)})"
    )


def _page(row: StoredPage, slides: bool, view_call: Callable[[int], str] | None) -> str:
    """One page as stored: a read of a single page is never compacted (T084)."""
    return page_block(
        row.page_no,
        row.text,
        row.ocr,
        image_note(row.has_images, row.visual),
        view_call,
        slides,
        formula=row.has_formula,
    )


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
        heading_of(target, None),
        shown,
        "_(videos are not downloaded or transcribed)_",
    )
