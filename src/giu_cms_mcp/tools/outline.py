"""`outline` (P10 R7, D14 decision 7, T086): plan before reading.

**Course mode** lists every file item of a course page by week (videos are left out:
they can't be read, P04), with its `contentId`, CMS item type, file type and state in
the shared file cache: ready (with its pages, estimated tokens and `read_file`
calls), processing, can't be read, or not downloaded. The reply never waits for a
download (T086 Q1): files not downloaded are loaded after it (T163), and with that off
they get the copy-ready `sync` call that fetches them. The course page comes from the per-user cache, as for `get_course`, and a file
whose link has no access record for the student yet (D06, T042) triggers one fresh
read, which records it; a file still without one is shown as not downloaded, so the
outline never shows that someone else's file is cached.

**File mode** names a file as `read_file` does (`contentId` with its course, `url`,
or `archiveId`, plus `inner_path`) and lists its pages, slides, sheet parts or ZIP
inner files with their titles (T086 Q3). Sizes come from `FileText`, the same
compaction and chunk planning `read_file` uses, so the numbers always agree.

With a `task`, either reply starts with the study skill for it (`skills`, T148), unless
the skills are switched off. For a course, the task `grades` replaces the list of files
with the pages that hold the course's grade weights (`grade_weights`, T170).
"""

import asyncio
import inspect
import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any

from mcp.server.mcpserver import Context
from pydantic import Field

from giu_cms_mcp import skills
from giu_cms_mcp.ai_apps import ImageMode
from giu_cms_mcp.extract.embedded import LIMIT_REACHED
from giu_cms_mcp.extract.pptx import NOTES_HEADING
from giu_cms_mcp.extract.zip import is_zip
from giu_cms_mcp.parsers.course_page import ContentItem, CoursePage
from giu_cms_mcp.server import GiuServer, ServerState, user_context
from giu_cms_mcp.store.download import StoredFile, file_extension, is_video
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.tools.annotations import READ_ONLY
from giu_cms_mcp.tools.compact import (
    CompactPage,
    build_groups,
    empty_pages_line,
    sheet_groups,
    sheet_parts,
)
from giu_cms_mcp.tools.course_arg import ResolvedCourse, resolve_course, season_title
from giu_cms_mcp.tools.courses import (
    course_name,
    course_not_found,
    course_opened,
    read_course_page,
)
from giu_cms_mcp.tools.files import (
    SLIDE_EXTENSIONS,
    AnyTarget,
    ArchiveTarget,
    FileText,
    Target,
    check_inner_path,
    file_opened,
    find_any_target,
    format_video,
    heading_of,
    inner_arguments,
    may_read,
    missing_inner_file,
    numbers_text,
    size_line,
    size_parts,
    text_extension,
)
from giu_cms_mcp.tools.grade_weights import (
    LOAD_FIRST,
    course_weights,
    format_grade_weights,
)
from giu_cms_mcp.tools.output import (
    Markdown,
    cms_errors,
    code,
    compose,
    escape_markdown,
    heading,
    inline_id,
    tool_call,
    tool_error,
)
from giu_cms_mcp.user_context import Cached, UserContext

TITLE_CHARS = 80
"""A page title is at most this many characters (T086 Q3)."""
_EN_DASH = "\N{EN DASH}"
_ELLIPSIS = "\N{HORIZONTAL ELLIPSIS}"
_IMAGE_TEXT = "[Image text"
IMAGE_EXTENSIONS = frozenset({"png", "jpg", "jpeg"})
_CELL_SPLIT = re.compile(r"(?<!\\)\|")

Task = Annotated[str, Field(json_schema_extra={"enum": list(skills.SKILLS)})]
"""A skill's name. Another word isn't an error: the reply is the one without a task."""


def register(server: GiuServer) -> None:
    """Add `outline` to `server`."""

    async def outline(
        ctx: Context[ServerState, Any],
        course: str | int | None = None,
        season: str | int | None = None,
        contentId: int | None = None,
        url: str | None = None,
        archiveId: int | None = None,
        inner_path: str | None = None,
        refresh: bool = False,
        task: Task | None = None,
    ) -> str:
        """Plan before reading: what a course's files are, or what is in one file.

        With only `course` (courseId, code or name, as in get_course) and, if
        needed, `season`: every file of the course by week, with its contentId,
        item type (lecture, lab, sheet, …), file type and state. Ready files
        show their pages, estimated tokens and the read_file calls needed.
        Files not downloaded yet are listed too; the server loads them after
        the reply. Start here to
        summarise or revise a whole course, and read every file it lists with
        read_file until "End of file". Don't write the final answer before
        then: read the others while one is still being read, then return to
        it, and end with a coverage line counting the files by kind ("Read
        18/18 files: 11 lectures, 5 labs, 2 sheets."), naming any file that
        couldn't be read. Use the images read_file attaches, cite page or slide
        numbers, and call view_page for the pages it names as having drawings
        or formulas that matter.

        With a file, named as in read_file (contentId with its course, its CMS
        file link url, or a search_archive archiveId; inner_path for a file
        inside a ZIP): one line per page or slide with its title, per sheet
        part for Excel, or per inner file for a ZIP, with image, OCR and
        formula markers, and the file's size and read_file calls. refresh: true
        reads the course page again instead of its cached copy.
        """
        reader = ctx.request_context.lifespan_context.file_reader
        if reader is None:
            raise tool_error(
                "unsupported", "Reading files isn't set up on this server."
            )
        user = user_context(ctx, refresh=refresh)
        skill = skills.find(task)
        if skill is not None and not await reader.study_skills_on():
            skill = None
        mode = await ctx.request_context.lifespan_context.image_mode()
        rules = Markdown(skills.rules(skill, mode)) if skill is not None else ""
        if contentId is None and url is None and archiveId is None:
            if course is None:
                raise tool_error(
                    "not_found",
                    "Give a course for its outline, or a file (contentId with its "
                    "course, url or archiveId) for the file's outline.",
                )
            if inner_path is not None:
                raise tool_error(
                    "not_found",
                    "inner_path names a file inside a ZIP: give the ZIP too.",
                )
            opened = await _open_course(user, course, season)
            if skill == "grades":
                return compose(rules, await _grade_weights(ctx, reader, user, opened))
            return compose(rules, await _course_outline(ctx, reader, opened, mode))
        target = await find_any_target(
            reader, user, contentId, url, archiveId, course, season
        )
        file_opened(ctx, target)
        if isinstance(target, Target) and is_video(target.item):
            return format_video(target)
        return compose(rules, await _file_outline(reader, target, inner_path, mode))

    description = f"{inspect.getdoc(outline)}\n\n{skills.TASK_HELP}"
    server.tool(annotations=READ_ONLY, description=description)(outline)


# Course mode -------------------------------------------------------------------


@dataclass(frozen=True)
class _Opened:
    """A course's page, and its file items with whether the student may read each."""

    resolved: ResolvedCourse
    cached: Cached[CoursePage]
    readable: Mapping[ContentItem, bool]


async def _open_course(
    user: UserContext, course: str | int, season: str | int | None
) -> _Opened:
    resolved = await resolve_course(user, course, season)
    with cms_errors(course_not_found(resolved.course, resolved.season)):
        cached = await read_course_page(user, resolved.course, resolved.season)
    readable = await _readable_items(user, cached.value)
    if cached.age is not None and not all(readable.values()):
        # Links not recorded for this user (a page cached before T042): a fresh
        # read records them, as `read_file` does.
        with cms_errors(course_not_found(resolved.course, resolved.season)):
            cached = await read_course_page(
                user.refreshing(), resolved.course, resolved.season
            )
        readable = await _readable_items(user, cached.value)
    return _Opened(resolved, cached, readable)


async def _loading(ctx: Context[ServerState, Any]) -> bool:
    """Whether the server reads the opened course's files by itself (T163)."""
    loader = ctx.request_context.lifespan_context.loader
    return loader is not None and not await loader.paused()


async def _grade_weights(
    ctx: Context[ServerState, Any],
    reader: FileReader,
    user: UserContext,
    opened: _Opened,
) -> str:
    resolved, page = opened.resolved, opened.cached.value
    course_opened(ctx, resolved, query=LOAD_FIRST)
    weights = await course_weights(
        reader,
        user,
        page,
        hidden={
            item.file_url
            for item, allowed in opened.readable.items()
            if item.file_url and not allowed
        },
        loading=await _loading(ctx),
    )
    return compose(
        format_grade_weights(resolved, page, weights), cached_age=opened.cached.age
    )


async def _course_outline(
    ctx: Context[ServerState, Any],
    reader: FileReader,
    opened: _Opened,
    mode: ImageMode,
) -> str:
    resolved, cached, readable = opened.resolved, opened.cached, opened.readable
    page = cached.value
    course_opened(ctx, resolved)
    loading = await _loading(ctx)
    urls = [item.file_url for item in readable if readable[item] and item.file_url]
    stored = await reader.stored_files(urls)

    weeks: list[str] = []
    states: Counter[str] = Counter()
    types: Counter[str] = Counter()
    example: ContentItem | None = None
    for week in page.weeks:
        lines = []
        for item in (item for item in week.items if item in readable):
            file = stored.get(item.file_url or "") if readable[item] else None
            state, details = await _item_state(
                reader, Target(resolved, page, item), file, mode
            )
            states[state] += 1
            types[_type_noun(item)] += 1
            if state == _READY and example is None:
                example = item
            lines.append(_item_line(item, details))
        if lines:
            weeks.append(
                compose(
                    heading(f"Week {week.start.isoformat()}", level=3),
                    "\n".join(lines),
                )
            )
    return compose(
        heading(
            Markdown(
                f"Outline of {course_name(resolved.course)} "
                f"({inline_id('courseId', resolved.course.course_id)}) in "
                f"{season_title(resolved.season)}"
            )
        ),
        resolved.note or "",
        *(weeks or ["_No files to read on this course page._"]),
        _missing_line(resolved, states[_MISSING], loading),
        _totals(states, types),
        _read_hint(resolved, example),
        cached_age=cached.age,
    )


_READY = "ready"
_PROCESSING = "being read"
_FAILED = "can't be read"
_MISSING = "not downloaded"


async def _readable_items(
    user: UserContext, page: CoursePage
) -> dict[ContentItem, bool]:
    """The page's file items (no videos), each with whether the student may read
    its file: the access rule (T042)."""
    items = [
        item
        for week in page.weeks
        for item in week.items
        if item.file_url is not None and not is_video(item)
    ]
    allowed = await asyncio.gather(*(may_read(user, item) for item in items))
    return dict(zip(items, allowed, strict=True))


async def _item_state(
    reader: FileReader, target: Target, stored: StoredFile | None, mode: ImageMode
) -> tuple[str, str]:
    """The item's state (one of the four above) and the words shown for it."""
    if stored is None:
        return _MISSING, _MISSING
    if stored.status in ("queued", "processing"):
        return _PROCESSING, await _processing(reader, stored)
    if stored.status == "failed":
        state = await reader.state(stored.id)
        reason = f": {escape_markdown(state.error)}" if state.error else ""
        return _FAILED, f"{_FAILED}{reason}"
    total = await reader.page_count(stored.id)
    if total == 0:
        return _READY, "ready, no text"
    text = await FileText.load(reader, target, stored, None, total, mode=mode)
    tokens, calls = await asyncio.to_thread(text.size)
    size, calls_text = size_parts(total, tokens, calls, text.slides)
    if is_zip(stored.ext):
        return _READY, f"ready, ZIP (its listing: {size}, {calls_text})"
    unread = _unread_note(text.unread, text.slides)
    return _READY, f"ready, {size}, {calls_text}{unread}"


def _unread_note(unread: Collection[int], slides: bool) -> str:
    """The pages OCR didn't reach in time (T144), after a file's size."""
    if not unread:
        return ""
    noun = "slides" if slides else "pages"
    return f"; {numbers_text(noun, sorted(unread))} not read ({LIMIT_REACHED})"


async def _processing(reader: FileReader, stored: StoredFile) -> str:
    """`processing`, with the pages still waiting for OCR once only OCR is left
    (T101)."""
    pending = await reader.pending_ocr(stored.id)
    count = sum(len(found.pages | found.images) for found in pending.values())
    if not count:
        return "processing (still being read)"
    noun = "slide" if stored.ext in SLIDE_EXTENSIONS else "page"
    return f"processing ({_plural(count, noun)} still waiting for OCR)"


def _item_line(item: ContentItem, details: str) -> str:
    title = escape_markdown(f"{item.number}. {item.title}".strip())
    about = [escape_markdown(item.type) if item.type.strip() else "file"]
    if item.file_type:
        about.append(escape_markdown(item.file_type.upper()))
    about.append(inline_id("contentId", item.content_id))
    return f"- **{title}** ({', '.join(about)}): {details}"


def _type_noun(item: ContentItem) -> str:
    return " ".join(item.type.lower().split()) or "file"


def _plural(count: int, noun: str) -> str:
    if count == 1 or noun.endswith("s"):
        return f"{count} {noun}"
    return f"{count} {noun}s"


def _missing_line(resolved: ResolvedCourse, missing: int, loading: bool) -> str:
    if not missing:
        return ""
    if loading:
        files = "1 file is" if missing == 1 else f"{missing} files are"
        return (
            f"_{files} not downloaded yet. The server is loading the course now: "
            f"{code('read_file')} already works for every file, and a new "
            f"{code('outline')} shows the sizes._"
        )
    call = tool_call(
        "sync",
        course=resolved.course.course_id,
        season=resolved.season.season_id,
        include_files=True,
    )
    files = "1 file is" if missing == 1 else f"{missing} files are"
    them = "it" if missing == 1 else "them"
    return Markdown(f"{files} not downloaded yet. Download {them} with {code(call)}.")


def _totals(states: Counter[str], types: Counter[str]) -> str:
    count = sum(types.values())
    if not count:
        return ""
    by_type = ", ".join(
        escape_markdown(_plural(number, noun)) for noun, number in types.items()
    )
    by_state = ", ".join(
        f"{states[state]} {state}"
        for state in (_READY, _PROCESSING, _FAILED, _MISSING)
        if states[state]
    )
    return Markdown(f"{_plural(count, 'file')}: {by_type}. {by_state}.")


def _read_hint(resolved: ResolvedCourse, example: ContentItem | None) -> str:
    if example is None:
        return ""
    ids: dict[str, int] = {
        "course": resolved.course.course_id,
        "season": resolved.season.season_id,
        "contentId": example.content_id,
    }
    read = tool_call("read_file", **ids)
    pages = tool_call("outline", **ids)
    return Markdown(
        f"Read a file by its contentId, for example {code(read)}; see its pages "
        f"and their titles with {code(pages)}."
    )


# File mode ---------------------------------------------------------------------


async def _file_outline(
    reader: FileReader, target: AnyTarget, inner_path: str | None, mode: ImageMode
) -> str:
    title = heading_of(target, inner_path)
    stored = await _stored(reader, target)
    read = target.call("read_file", **inner_arguments(inner_path))
    if stored is None:
        assert isinstance(target, Target)
        sync = tool_call(
            "sync",
            course=target.resolved.course.course_id,
            season=target.resolved.season.season_id,
            include_files=True,
        )
        return compose(
            title,
            f"_Not downloaded yet: {code(read)} downloads and reads it, and "
            f"{code(sync)} downloads every file of the course._",
        )
    # A file with only OCR left is outlined in part, as read_file reads it (T101).
    if (
        stored.status in ("queued", "processing")
        and not (await reader.state(stored.id)).readable
    ):
        again = target.call("outline", **inner_arguments(inner_path))
        return compose(
            title,
            "_Still being read (a long or scanned file can take a few minutes): "
            f"it has **not** been read yet. Call {code(again)} again later._",
        )
    if stored.status == "failed":
        state = await reader.state(stored.id)
        raise tool_error("unsupported", state.error or "This file can't be read.")

    check_inner_path(stored, inner_path)
    total = await reader.page_count(stored.id, inner_path or "")
    if total == 0:
        if inner_path is not None:
            raise missing_inner_file(target)
        return compose(title, "_(this file has no text)_")
    text = await FileText.load(reader, target, stored, inner_path, total, mode=mode)
    if inner_path is None and is_zip(stored.ext):
        unread = await reader.unread_pages(stored.id)
        return compose(title, *_zip_lines(text, unread))
    tokens, calls = await asyncio.to_thread(text.size)
    return compose(
        title,
        size_line(total, tokens, calls, text.slides),
        "\n".join(_unit_lines(text, _file_label(target, inner_path))),
        _pending_note(text),
        f"Read it with {code(read)}, then the call each footer gives.",
    )


async def _stored(reader: FileReader, target: AnyTarget) -> StoredFile | None:
    """The target's stored file, without downloading it."""
    if isinstance(target, ArchiveTarget):
        return target.stored
    url = target.item.file_url or ""
    return (await reader.stored_files([url])).get(url)


def _file_label(target: AnyTarget, inner_path: str | None) -> str:
    if inner_path is not None:
        return inner_path.rsplit("/", 1)[-1]
    if isinstance(target, ArchiveTarget):
        return target.entry.rel_path.rsplit("/", 1)[-1]
    return target.item.file_name or target.item.title


def _unit_lines(text: FileText, label: str) -> list[str]:
    """One line per page or slide, build group, sheet part or whole file (Q3)."""
    kind = text.compacted.kind
    pages = [text.compacted.pages[number] for number in sorted(text.compacted.pages)]
    noun = "Slide" if text.slides else "Page"
    ext = text_extension(text.stored, text.inner_path)
    pending = text.pending.pages | text.pending.images
    if kind == "text" or ext in IMAGE_EXTENSIONS:
        numbers = sorted({page.page_no for page in pages} | text.waiting)
        span = _span(noun, numbers[0], numbers[-1])
        return [f"- {span}: {code(label)}{_markers(pages, bool(pending))}"]
    if kind == "sheet":
        return _sheet_lines(pages)
    if kind == "plain":
        return [_page_line(noun, [page], _title(page.text)) for page in pages]
    shown = [page for page in pages if not page.empty]
    groups = build_groups(shown) if kind in ("pdf", "slides") else [[p] for p in shown]
    lines = [
        _page_line(
            noun,
            group,
            _group_title(text, group),
            any(page.page_no in pending for page in group),
        )
        for group in groups
    ]
    empty = empty_pages_line([page for page in pages if page.empty], text.slides)
    if empty:
        lines.append(f"- {empty}")
    if text.waiting:
        lines.append(f"- {numbers_text(noun, sorted(text.waiting))}: _(OCR pending)_")
    if text.unread:
        listed = numbers_text(noun, sorted(text.unread))
        lines.append(f"- {listed}: _(not read, {LIMIT_REACHED})_")
    return lines


def _pending_note(text: FileText) -> str:
    """While OCR batches still run (T101), which pages wait and the call that
    outlines the file again."""
    numbers = sorted(text.pending.pages | text.pending.images)
    if not numbers:
        return ""
    again = text.target.call("outline", **inner_arguments(text.inner_path))
    listed = numbers_text("slides" if text.slides else "pages", numbers)
    verb, their = ("is", "its") if len(numbers) == 1 else ("are", "their")
    return Markdown(
        f"_Still being read: {listed} {verb} waiting for OCR. Call {code(again)} "
        f"again later for {their} titles._"
    )


def _group_title(text: FileText, group: Sequence[CompactPage]) -> str:
    shown = group[-1]
    if text.slides:
        # The slide title comes first in the stored text (extract.pptx).
        row = text.by_number.get(shown.page_no)
        stored = row.text if row is not None else shown.text
        return _title(stored) or _title(shown.text)
    return _title(shown.text)


def _page_line(
    noun: str, group: Sequence[CompactPage], title: str, pending: bool = False
) -> str:
    span = _span(noun, group[0].page_no, group[-1].page_no)
    if len(group) > 1:
        span = f"{span} (build steps)"
    shown = escape_markdown(title) if title else "_(no text)_"
    return f"- {span}: {shown}{_markers(group, pending)}"


def _span(noun: str, first: int, last: int) -> str:
    if first == last:
        return f"{noun} {first}"
    return f"{noun}s {first}{_EN_DASH}{last}"


def _markers(group: Sequence[CompactPage], pending: bool = False) -> str:
    marks = []
    if any(page.has_images for page in group):
        marks.append("images")
    if any(page.ocr for page in group):
        marks.append("OCR")
    if any(page.formula for page in group):
        marks.append("formula")
    if pending:
        marks.append("OCR pending")
    return f" _({', '.join(marks)})_" if marks else ""


def _sheet_lines(pages: Sequence[CompactPage]) -> list[str]:
    """One line per sheet part: its pages, sheet name and body rows."""
    rows_seen: Counter[str] = Counter()
    lines = []
    for group in sheet_groups(pages):
        span = _span("Page", group[0].page_no, group[-1].page_no)
        parts = sheet_parts(group[0].text)
        if parts is None:
            lines.append(_page_line("Page", group, _title(group[0].text)))
            continue
        name = parts[0]
        count = sum(len(_body(page)) for page in group)
        first = rows_seen[name] + 1
        rows_seen[name] += count
        rows = (
            "no rows"
            if count == 0
            else f"row {first}"
            if count == 1
            else f"rows {first}{_EN_DASH}{first + count - 1}"
        )
        lines.append(
            f"- {span}: Sheet {escape_markdown(name)}, {rows}{_markers(group)}"
        )
    return lines


def _body(page: CompactPage) -> list[str]:
    parts = sheet_parts(page.text)
    return [] if parts is None else [row for row in parts[3] if row.strip()]


def _title(text: str) -> str:
    """The first line of the page's own text (before image text and speaker
    notes), else of its image text, cut to `TITLE_CHARS`; "" if it has none. A
    table's first row is its cells, without the Markdown marks."""
    own: list[str] = []
    image: list[str] = []
    in_image = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped == NOTES_HEADING:
            break
        if stripped.startswith(_IMAGE_TEXT):
            in_image = True
            continue
        if stripped:
            (image if in_image else own).append(stripped)
    lines = own or image
    if not lines:
        return ""
    first = lines[0]
    if first.startswith("| ") and first.endswith(" |"):
        cells = [cell.strip() for cell in _CELL_SPLIT.split(first)[1:-1]]
        first = ", ".join(cell.replace("\\|", "|") for cell in cells if cell) or first
    title = " ".join(first.lstrip("#").split())
    if len(title) > TITLE_CHARS:
        title = title[: TITLE_CHARS - 1].rstrip() + _ELLIPSIS
    return title


def _zip_lines(text: FileText, unread: Mapping[str, Collection[int]]) -> list[str]:
    """A ZIP's inner files from its listing (`extract.zip.listing_pages`): path,
    type, size and state, then how to read or outline one."""
    entries = []
    for row in text.rows:
        for line in row.text.split("\n")[1:]:
            cells = [cell.strip() for cell in _CELL_SPLIT.split(line)[1:-1]]
            if len(cells) != 4 or cells[0] in ("Path", "---"):
                continue
            entries.append([cell.replace("\\|", "|") for cell in cells])
    count = len(entries)
    readable = [entry for entry in entries if entry[3] == "read"]
    summary = Markdown(
        f"_ZIP with {_plural(count, 'file')}, {len(readable)} of them readable._"
        if count
        else "_The ZIP is empty._"
    )
    lines = []
    for path, size, pages, status in entries:
        ext = file_extension(path).upper() or "file"
        if status == "read":
            noun = "slide" if file_extension(path) in SLIDE_EXTENSIONS else "page"
            state = f"{pages} {noun}{'' if pages == '1' else 's'}"
            if path in text.pending_ocr:
                state += ", OCR pending"
            state += _unread_note(unread.get(path, ()), noun == "slide")
        else:
            state = escape_markdown(status)
        lines.append(
            f"- {inline_id('inner_path', path)} ({ext}, {escape_markdown(size)}): "
            f"{state}"
        )
    blocks = [summary, "\n".join(lines)]
    if readable:
        example = readable[0][0]
        read = text.target.call("read_file", inner_path=example)
        see = text.target.call("outline", inner_path=example)
        blocks.append(
            Markdown(
                f"Read a file in it by its inner_path, for example {code(read)}; "
                f"see its pages with {code(see)}."
            )
        )
    return blocks
