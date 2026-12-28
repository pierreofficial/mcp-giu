"""The reply of `outline(course, task="grades")` (P10 R17, T170, D19): the pages of the
course's files that hold its grade weights, in their own words, instead of the list of
files.

They come from the files that are on the student's own course page now and that they may
read (D06). The files' states are read before the pages, so a file that becomes ready in
between can't turn "not read yet" into "no weights".
"""

import asyncio
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import date

from giu_cms_mcp.loading import items_by_url
from giu_cms_mcp.parsers.course_page import ContentItem, CoursePage
from giu_cms_mcp.store.download import is_video
from giu_cms_mcp.store.grade_weights import (
    FIRST_PAGES,
    WeightPage,
    WeightPages,
    find_weight_pages,
)
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.render import render_type
from giu_cms_mcp.tools.course_arg import ResolvedCourse, season_title
from giu_cms_mcp.tools.course_files import (
    CourseFiles,
    count_of,
    course_files,
    file_names,
    file_reasons,
)
from giu_cms_mcp.tools.courses import course_name
from giu_cms_mcp.tools.files import SLIDE_EXTENSIONS, Target, inner_arguments
from giu_cms_mcp.tools.output import (
    Markdown,
    code,
    compose,
    escape_markdown,
    heading,
    inline_id,
    tool_call,
)
from giu_cms_mcp.user_context import UserContext

LOAD_FIRST = "introduction intro outline syllabus overview grading assessment"
"""What course loading (T163) reads first for this task: the likeliest files."""
SHOWN_PAGES = 5
PAGE_CHARS = 2000
"""The most of one page that is shown. The longest real one had 1,129 characters."""
_LINE = 200
"""A cut page starts at a line start only if one is this near."""
_PERCENTAGE = re.compile(r"\d\s*%")
_UPLOADED = re.compile(r"_(\d{4})-?(\d\d)-?(\d\d)T?\d\d_?\d\d[\d_]*\.\w+$")


@dataclass(frozen=True)
class CourseWeights:
    """What the course's files say about its grade weights, and which were read."""

    found: WeightPages
    files: CourseFiles
    items: dict[str, ContentItem]
    """The page's file items without its videos, by link."""


async def course_weights(
    reader: FileReader,
    user: UserContext,
    page: CoursePage,
    *,
    hidden: Collection[str],
    loading: bool,
) -> CourseWeights:
    """The weight pages of the files on `page`, newest upload first. `hidden` are the
    links the student has no access record for."""
    files = await course_files(reader, page, hidden=hidden)
    items = {
        url: item for url, item in items_by_url(page).items() if not is_video(item)
    }
    urls = [url for url in items if url not in hidden]
    urls.sort(key=lambda url: _uploaded(url) or date.min, reverse=True)
    found = await asyncio.to_thread(
        find_weight_pages, reader.engine, urls, user.readable_files()
    )
    return CourseWeights(found, replace(files, loading=loading), items)


def format_grade_weights(
    resolved: ResolvedCourse, page: CoursePage, weights: CourseWeights
) -> str:
    """The weight pages, or why there are none, then the calls for the grades."""
    title = heading(
        Markdown(
            f"Grade weights of {course_name(resolved.course)} "
            f"({inline_id('courseId', resolved.course.course_id)}) in "
            f"{season_title(resolved.season)}"
        )
    )
    shown = [
        _weight_page(Target(resolved, page, weights.items[row.url]), row)
        for row in weights.found.pages[:SHOWN_PAGES]
    ]
    body = (
        [
            _found(weights.found.total),
            *shown,
            _other_pages(resolved, page, weights),
        ]
        if shown
        else [_nothing_found(resolved, weights)]
    )
    return compose(
        title,
        resolved.note or "",
        *body,
        _not_read(resolved, weights),
        _next_calls(resolved),
    )


def _found(total: int) -> str:
    """What the pages below are. Told only that they are "newest first", a model took
    the first one and said nothing about the others (T170)."""
    if total == 1:
        return "This page of the course's files looks like its grade weights:"
    return (
        f"{total} pages of the course's files look like its grade weights. **If they "
        "differ, none of them is confirmed: give the student a result for each one.**"
    )


def _weight_page(target: Target, row: WeightPage) -> str:
    item = target.item
    text, cut = excerpt(row.text)
    about = [code(item.file_name)] if item.file_name else []
    if row.inner_path:
        about.append(inline_id("inner_path", row.inner_path))
    uploaded = _uploaded(row.url)
    if uploaded is not None:
        about.append(Markdown(f"uploaded {uploaded.isoformat()}"))
    if row.ocr:
        about.append(Markdown("text from OCR"))
    return compose(
        heading(
            Markdown(
                f"{escape_markdown(f'{item.number}. {item.title}'.strip())} "
                f"({inline_id('contentId', item.content_id)}), {_number(row)}"
            ),
            level=3,
        ),
        ", ".join(about),
        text,
        f"_Part of a longer page: {code(_read_call(target, row))} gives all of it._"
        if cut
        else "",
    )


def _number(row: WeightPage) -> str:
    slides = render_type(row.ext, row.inner_path) in SLIDE_EXTENSIONS
    return f"{'slide' if slides else 'page'} {row.page_no}"


def _read_call(target: Target, row: WeightPage) -> str:
    return target.call(
        "read_file", pages=str(row.page_no), **inner_arguments(row.inner_path or None)
    )


def _other_pages(
    resolved: ResolvedCourse, page: CoursePage, weights: CourseWeights
) -> str:
    found = weights.found
    calls = [
        code(_read_call(Target(resolved, page, weights.items[row.url]), row))
        for row in found.pages[SHOWN_PAGES:]
    ]
    if not calls:
        return ""
    more = found.total - len(found.pages)
    return (
        f"Older pages like these: {', '.join(calls)}"
        f"{f' and {more} more' if more > 0 else ''}."
    )


def _waiting(files: CourseFiles) -> Sequence[ContentItem]:
    return [*files.unread, *files.pictures]


def _nothing_found(resolved: ResolvedCourse, weights: CourseWeights) -> str:
    if _waiting(weights.files):
        return (
            "**Not known yet.** The files read so far don't show the grade weights, but "
            "not every file is read. Don't tell the student that the course files have "
            "no weights."
        )
    search = tool_call(
        "search",
        query="midterm final quizzes",
        course=resolved.course.course_id,
    )
    if not weights.items:
        return (
            "**No grade weights found.** This course page has no files. Ask the student "
            "for the weights."
        )
    return (
        "**No grade weights found.** No page of the course's files (first "
        f"{FIRST_PAGES} pages of each) lists percentages for a midterm and a final. "
        f"They may be written another way: look once with {code(search)}. If that shows "
        "none, ask the student for the weights."
    )


def _not_read(resolved: ResolvedCourse, weights: CourseWeights) -> str:
    """The files whose text isn't there (yet), so the pages above may not be all."""
    files = weights.files
    lines: list[str] = []
    waiting = _waiting(files)
    if waiting:
        ids = {
            "course": resolved.course.course_id,
            "season": resolved.season.season_id,
        }
        again = code(tool_call("outline", **ids, task="grades"))
        one = len(waiting) == 1
        lines.append(
            f"**Not read yet:** {count_of(len(waiting), 'file')}, which may have the "
            f"weights or a newer version of them: {file_names(waiting)}."
        )
        if files.loading or not files.unread:
            lines.append(
                f"The server is reading {'it' if one else 'them'} now: call {again} "
                "again in a minute."
            )
        else:
            sync = code(tool_call("sync", **ids, include_files=True))
            lines.append(f"Run {sync}, then {again} again.")
    if files.unreadable:
        lines.append(
            f"Can't be read, so not looked at: {file_reasons(files.unreadable)}."
        )
    partly = [
        item for url, item in weights.items.items() if url in weights.found.not_read
    ]
    if partly:
        lines.append(f"Some pages couldn't be read by OCR: {file_names(partly)}.")
    return " ".join(lines)


def _next_calls(resolved: ResolvedCourse) -> str:
    course, season = resolved.course, resolved.season
    name = course.code.strip() or course.name
    announcements = tool_call(
        "get_announcements", course=course.course_id, season=season.season_id
    )
    if season.current:
        grades = (
            f"{code(tool_call('get_midterm_results'))} and "
            f"{code(tool_call('get_course_grades', course=name))}"
        )
    else:
        past = tool_call(
            "get_previous_semester_grades",
            season=season.title or "(the season's name)",
            course=name,
        )
        grades = code(past)
    return (
        f"Next: the student's grades with {grades}, and changes to the weights with "
        f"{code(announcements)}."
    )


def _uploaded(url: str) -> date | None:
    """The upload date in a CMS file link, for example `..._20261130120000.pdf`."""
    match = _UPLOADED.search(url)
    if match is None:
        return None
    try:
        return date(*(int(part) for part in match.groups()))
    except ValueError:
        return None


def excerpt(text: str, limit: int = PAGE_CHARS) -> tuple[str, bool]:
    """`text`, or the at most `limit` characters of it with the most percentages, from
    whole lines where they fit. Also whether anything was left out."""
    text = text.strip("\n")
    if len(text) <= limit:
        return text, False
    places = [match.start() for match in _PERCENTAGE.finditer(text)]
    best = (0, 0, 0)
    last = 0
    for first, place in enumerate(places):
        last = max(last, first)
        while last + 1 < len(places) and places[last + 1] < place + limit // 2:
            last += 1
        if last - first + 1 > best[0]:
            best = (last - first + 1, place, places[last])
    _, begin, end = best
    # The lines around the percentages say what they are for.
    begin = max(0, min(begin - (limit - (end - begin)) // 2, len(text) - limit))
    if begin:
        begin = _next_break(text, begin, best[1])
    stop = min(len(text), begin + limit)
    if stop < len(text):
        line = text.rfind("\n", best[2], stop)
        space = text.rfind(" ", best[2], stop)
        stop = line if line > 0 else space if space > 0 else stop
    before = "\N{HORIZONTAL ELLIPSIS}\n" if begin else ""
    after = "\n\N{HORIZONTAL ELLIPSIS}" if stop < len(text) else ""
    return f"{before}{text[begin:stop]}{after}", True


def _next_break(text: str, start: int, before: int) -> int:
    """The start of the next line if it's near, or else of the next word, up to
    `before`."""
    for mark, stop in (("\n", min(before, start + _LINE)), (" ", before)):
        found = text.find(mark, start, stop)
        if found >= 0:
            return found + 1
    return start
