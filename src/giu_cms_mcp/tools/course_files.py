"""Which files of a course page have been read: `search` (P10 R8) and the grade
weights (T170) say so before "nothing was found"."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from giu_cms_mcp.loading import items_by_url, loadable_links
from giu_cms_mcp.parsers.course_page import ContentItem, CoursePage
from giu_cms_mcp.store.download import MAX_ATTEMPTS
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.tools.output import Markdown, escape_markdown, inline_id

_SHOWN_FILES = 10
_SHOWN_REASONS = 5


@dataclass(frozen=True)
class CourseFiles:
    """What of a course's files a search can't find."""

    unread: Sequence[ContentItem] = ()
    """Not downloaded, or still being read."""
    pictures: Sequence[ContentItem] = ()
    """Read, except for the text in their pictures and scans (OCR)."""
    unreadable: Sequence[tuple[ContentItem, str]] = ()
    """Files that can't be read, each with the reason."""
    loading: bool = False
    """The server reads the unread ones by itself."""
    unchecked: bool = False
    """The course page couldn't be read again to look for new files."""


NO_FILES = CourseFiles()


async def course_files(
    reader: FileReader, page: CoursePage, *, hidden: Collection[str] = ()
) -> CourseFiles:
    """The state of the files on `page`. The links in `hidden`, which the student has
    no access record for, count as unread: nothing else is said about them (D06)."""
    items = items_by_url(page)
    urls = [link.url for link in loadable_links(page)]
    stored = await reader.stored_files([url for url in urls if url not in hidden])
    ocr_left = await reader.only_ocr_left(
        [file.id for file in stored.values() if file.status == "processing"]
    )
    unread: list[ContentItem] = []
    pictures: list[ContentItem] = []
    unreadable: list[tuple[ContentItem, str]] = []
    for url in urls:
        file = stored.get(url)
        if file is None:
            failure = None if url in hidden else reader.downloader.failure(url)
            if failure is not None and (
                failure.permanent or failure.attempts >= MAX_ATTEMPTS
            ):
                unreadable.append((items[url], failure.message))
            else:
                unread.append(items[url])
        elif file.id in ocr_left:
            pictures.append(items[url])
        elif file.status in ("queued", "processing"):
            unread.append(items[url])
        elif file.status == "failed":
            unreadable.append((items[url], file.error or "It can't be read."))
    return CourseFiles(unread, pictures, unreadable)


def count_of(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def file_names(items: Sequence[ContentItem]) -> str:
    names = ", ".join(_file_name(item) for item in items[:_SHOWN_FILES])
    more = len(items) - _SHOWN_FILES
    return f"{names}{f' and {more} more' if more > 0 else ''}"


def file_reasons(unreadable: Sequence[tuple[ContentItem, str]]) -> str:
    """The files that can't be read, each with its reason."""
    shown = "; ".join(
        f"{_file_name(item)}: {escape_markdown(reason)}"
        for item, reason in unreadable[:_SHOWN_REASONS]
    )
    more = len(unreadable) - _SHOWN_REASONS
    return f"{shown}{f'; and {more} more' if more > 0 else ''}"


def _file_name(item: ContentItem) -> Markdown:
    title = escape_markdown(f"{item.number}. {item.title}".strip())
    return Markdown(f"{title} ({inline_id('contentId', item.content_id)})")
