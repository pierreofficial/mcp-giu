"""Reading an extracted file's pages for `read_file` (T039) and `view_page` (T040).

`FileReader` downloads a course file if needed (`FileDownloader`, T029), waits a
bounded time for the worker to extract it, then reads its pages from `file_pages`.
It doesn't wait for OCR batches (T101): once extraction is done, the pages already
stored are read, and the pages still in OCR are found from the file's `ocr` jobs.
The clock and sleep are injectable so the wait can be tested without waiting.

For `view_page` it asks for page images (`request_renders`, which queues a `render` job
for the worker for each page without one, D12) and waits for them the same bounded time,
reads a page image from the volume, and reads a Word page's pictures from the
kept original (`docx_page_images`).

For the images `read_file` attaches (T145) it never asks for one: the pages come with
their level and image path, and `read_images` reads the images there are. When the
worker is about to draw them, `wait_for_images` gives it a few seconds (T147), also
while OCR runs when they are the first images of a new file (T149).

Student archive files (T082) are already stored by the import: `archive_file` finds
one by its `archiveId` instead of downloading it, then the same waits and reads apply.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Literal, NamedTuple

from sqlalchemy import (
    ColumnElement,
    Engine,
    FromClause,
    ScalarSelect,
    and_,
    case,
    func,
    literal,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB

from giu_cms_mcp.config import DownloadLimits
from giu_cms_mcp.extract import EXTRACTION_VERSION
from giu_cms_mcp.extract.docx import EmbeddedImage, docx_page_images
from giu_cms_mcp.extract.zip import read_member
from giu_cms_mcp.store.archive import ArchiveEntry, get_visible_archive_entry
from giu_cms_mcp.store.download import FileDownloader, StoredFile
from giu_cms_mcp.store.files import (
    PAGE_NOT_READ,
    UNCHECKED,
    UNFINISHED,
    file_pages,
    files,
)
from giu_cms_mcp.store.first_images import ACTIVE_JOB, needs_first_images
from giu_cms_mcp.store.jobs import JOB_PRIORITY, jobs
from giu_cms_mcp.store.render import RenderRequest, request_renders
from giu_cms_mcp.store.settings import (
    LECTURE_IMAGES_PAUSED,
    STUDY_SKILLS_PAUSED,
    read_flag,
    settings,
)
from giu_cms_mcp.store.volume import FileStore

type Visual = Literal["off", "unchecked", "none", "maybe", "important"]
"""What a page shows (`file_pages.visual`, T145): `unchecked` until the worker has
looked at it, `off` while lecture images are switched off."""

EXTRACTION_WAIT_SECONDS = 20.0
"""How long `read_file` and `view_page` wait for the worker before `still_processing`
(T039 Q1; `view_page` waits as long again for a page image, T040)."""
IMAGE_WAIT_SECONDS = 8.0
"""How long one `read_file` call waits for its pages to be looked at and drawn (T147)."""
POLL_SECONDS = 0.25
NO_PROGRESS_SECONDS = 60.0
"""How long reads of a file don't wait for its images again after a wait in which the
worker did nothing for it, for example because it isn't running (T149)."""
FINISHED = frozenset({"ready", "failed"})

logger = logging.getLogger(__name__)


def _started(file: FromClause) -> ColumnElement[bool]:
    """Whether the worker has begun on the file's images (`worker.visuals`)."""
    return or_(
        file.c.visual_attempts > 0,
        select(file_pages.c.page_no)
        .where(file_pages.c.file_id == file.c.id, file_pages.c.visual_queued)
        .exists(),
    )


def _count_pages(which: ColumnElement[bool]) -> ScalarSelect[int]:
    """How many pages of the file in the outer query are `which`."""
    return (
        select(func.count())
        .select_from(file_pages)
        .where(file_pages.c.file_id == files.c.id, which)
        .scalar_subquery()
    )


@dataclass(frozen=True)
class FileState:
    """A file's extraction status: `queued`, `processing`, `ready` or `failed`."""

    status: str
    error: str | None
    """Why extraction failed (safe to show), when `status` is `failed`."""
    ocr_pending: bool = False
    """The file is `processing` only because OCR batches are still to run: its
    extraction is done and its pages are stored, so it can be read in part (T101)."""

    @property
    def readable(self) -> bool:
        return self.status == "ready" or self.ocr_pending


@dataclass(frozen=True)
class PendingOcr:
    """The pages of one file (or inner file) still waiting in an OCR batch (T101 Q3):
    `pages` wait for their own text, `images` for the text of their images."""

    pages: frozenset[int] = frozenset()
    images: frozenset[int] = frozenset()


@dataclass(frozen=True)
class StoredPage:
    page_no: int
    text: str
    ocr: bool
    has_images: bool
    has_formula: bool = False
    visual: Visual = "off"
    image_path: str | None = None
    visual_queued: bool = False
    """The worker is going to draw the page (T145)."""


class ImageWork(NamedTuple):
    """What the worker still has to do for some pages of a file (T147)."""

    unchecked: bool
    queued: bool
    next: bool
    """The worker does it now, or as soon as it has no job."""
    progress: tuple[int, int, int]
    """The whole file's starts since anything was saved, and its unchecked and queued
    pages: the same as long as the worker does nothing for the file."""


@dataclass(frozen=True)
class ArchiveFile:
    """A student archive entry (`archiveId`) and its stored file."""

    entry: ArchiveEntry
    stored: StoredFile


@dataclass(frozen=True)
class FileReader:
    """What `read_file` and `view_page` need: the downloader, the database and the
    wait limits."""

    downloader: FileDownloader
    engine: Engine
    wait_seconds: float = EXTRACTION_WAIT_SECONDS
    poll_seconds: float = POLL_SECONDS
    image_wait_seconds: float = IMAGE_WAIT_SECONDS
    clock: Callable[[], float] = field(default=time.monotonic)
    sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep)
    _no_progress: dict[int, tuple[tuple[int, int, int], float]] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    """The files a wait for images was no use for, their `ImageWork.progress` and until
    when that counts."""

    @classmethod
    def create(
        cls, engine: Engine, store: FileStore, limits: DownloadLimits | None = None
    ) -> "FileReader":
        return cls(FileDownloader(engine, store, limits), engine)

    async def study_skills_on(self) -> bool:
        """Whether the study skills are given: their switch isn't on (T148)."""
        return not await asyncio.to_thread(read_flag, self.engine, STUDY_SKILLS_PAUSED)

    async def wait_until_extracted(self, file_id: int) -> FileState:
        """The file's state once it is `ready` or `failed` or only OCR is left
        (`ocr_pending`, not waited for: T101), or its state when `wait_seconds`
        have passed, whichever comes first."""
        return await self._wait(
            partial(self._state, file_id),
            lambda state: state.status in FINISHED or state.ocr_pending,
            self.clock() + self.wait_seconds,
        )

    async def pending_ocr(self, file_id: int) -> dict[str, PendingOcr]:
        """The file's pages still waiting for OCR, by inner path (`""` for the file
        itself), from its queued and running `ocr` jobs (T101 Q3)."""
        return await asyncio.to_thread(self._pending_ocr, file_id)

    async def archive_file(self, entry_id: int) -> ArchiveFile | None:
        """The archive entry `entry_id` and its file, or `None` if there is no such
        entry or its file is hidden as a duplicate of a CMS file (T080). Who may
        read it is the caller's check (T081 Q1)."""
        return await asyncio.to_thread(self._archive_file, entry_id)

    def _archive_file(self, entry_id: int) -> ArchiveFile | None:
        with self.engine.connect() as connection:
            entry = get_visible_archive_entry(connection, entry_id)
            if entry is None:
                return None
            row = connection.execute(
                select(
                    files.c.id,
                    files.c.url,
                    files.c.ext,
                    files.c.size_bytes,
                    files.c.sha256,
                    files.c.original_path,
                    files.c.status,
                ).where(files.c.id == entry.file_id, files.c.source == "archive")
            ).one_or_none()
        if row is None:
            return None
        return ArchiveFile(entry, StoredFile(**row._asdict(), downloaded=False))

    async def stored_files(self, urls: Collection[str]) -> dict[str, StoredFile]:
        """The stored files among the CMS file `urls`, by URL, without downloading
        any (`outline`, T086)."""
        if not urls:
            return {}
        return await asyncio.to_thread(self._stored_files, list(urls))

    def _stored_files(self, urls: list[str]) -> dict[str, StoredFile]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(
                    files.c.id,
                    files.c.url,
                    files.c.ext,
                    files.c.size_bytes,
                    files.c.sha256,
                    files.c.original_path,
                    files.c.status,
                    files.c.error,
                ).where(files.c.url.in_(urls))
            ).all()
        return {row.url: StoredFile(**row._asdict(), downloaded=False) for row in rows}

    async def only_ocr_left(self, file_ids: Collection[int]) -> frozenset[int]:
        """The files of `file_ids` whose own text is stored, with OCR still to come
        (T163)."""
        if not file_ids:
            return frozenset()
        return await asyncio.to_thread(self._only_ocr_left, list(file_ids))

    def _only_ocr_left(self, file_ids: list[int]) -> frozenset[int]:
        with self.engine.connect() as connection:
            return frozenset(
                connection.scalars(
                    select(jobs.c.file_id).where(
                        jobs.c.file_id.in_(file_ids),
                        jobs.c.kind == "ocr",
                        jobs.c.status.in_(("queued", "running")),
                    )
                )
            )

    async def state(self, file_id: int) -> FileState:
        """The file's extraction state now, without waiting."""
        return await asyncio.to_thread(self._state, file_id)

    async def page_count(self, file_id: int, inner_path: str = "") -> int:
        """The number of pages stored for the file (`""`) or one of its inner files."""
        return await asyncio.to_thread(self._page_count, file_id, inner_path)

    async def pages(
        self, file_id: int, inner_path: str, first: int, last: int
    ) -> list[StoredPage]:
        """Pages `first` to `last` of the file or inner file, in order."""
        return await asyncio.to_thread(self._pages, file_id, inner_path, first, last)

    async def unread_pages(self, file_id: int) -> dict[str, frozenset[int]]:
        """The file's pages OCR didn't reach in time, by inner path (T144)."""
        return await asyncio.to_thread(self._unread_pages, file_id)

    async def wait_until_rendered(
        self,
        file_id: int,
        inner_path: str,
        page_nos: Sequence[int],
        soon: Sequence[int] = (),
    ) -> dict[int, RenderRequest]:
        """The images of pages `page_nos` that have one, otherwise a `render` job queued
        for each (once) and waited for like extraction: every page's request once none
        is `queued`, or when `wait_seconds` have passed. Pages `soon` are queued too, so
        the next call finds them, but not waited for."""
        requests = await self._wait(
            partial(
                request_renders, self.engine, file_id, inner_path, [*page_nos, *soon]
            ),
            lambda found: all(found[page].status != "queued" for page in page_nos),
            self.clock() + self.wait_seconds,
        )
        return {page_no: requests[page_no] for page_no in page_nos}

    async def wait_for_images(
        self,
        file_id: int,
        inner_path: str,
        first: int,
        last: int,
        deadline: float,
        *,
        slow_to_look_at: bool = False,
    ) -> bool:
        """Wait until pages `first` to `last` have been looked at or, if they have been,
        until their images are drawn, but not past `deadline` (of `clock`). `False`,
        without waiting, when the worker has other files to do before this one, when
        pages are still to be looked at and that is `slow_to_look_at`, or when the last
        wait showed that the worker does nothing for this file."""
        check = partial(self._image_work, file_id, inner_path, first, last)
        start = await asyncio.to_thread(check)
        if not start.next or (start.unchecked and slow_to_look_at):
            return False
        started = self.clock()
        seen, until = self._no_progress.get(file_id, (None, 0.0))
        if seen == start.progress and started < until:
            return False
        end = await self._wait(
            check,
            lambda work: (
                not work.next
                or not (work.unchecked if start.unchecked else work.queued)
            ),
            deadline,
        )
        self._no_progress.pop(file_id, None)
        now = self.clock()
        starts = end.progress[0]
        # Once it has started, looking at the pages of a deck may take longer than this.
        if (
            end.progress == start.progress
            and not starts
            and now >= deadline
            and now - started >= self.image_wait_seconds / 2
        ):
            self._no_progress[file_id] = (end.progress, now + NO_PROGRESS_SECONDS)
        return True

    async def read_image(self, image_path: str) -> bytes:
        """A page image (`file_pages.image_path`) from the volume."""
        return await asyncio.to_thread(self.downloader.store.read, image_path)

    async def read_images(
        self, image_paths: Mapping[int, str], max_bytes: int
    ) -> tuple[dict[int, bytes], int | None]:
        """The page images at `image_paths` (by page number) that can be read, in
        that order, and the page to stop before: the first whose image would take
        their total over `max_bytes`. An image larger than that alone is left out."""
        return await asyncio.to_thread(self._read_images, image_paths, max_bytes)

    def _read_images(
        self, image_paths: Mapping[int, str], max_bytes: int
    ) -> tuple[dict[int, bytes], int | None]:
        store = self.downloader.store
        images: dict[int, bytes] = {}
        left = max_bytes
        for page_no, image_path in image_paths.items():
            try:
                size = store.path(image_path).stat().st_size
                if size > max_bytes:
                    continue
                if size > left:
                    return images, page_no
                images[page_no] = store.read(image_path)
            except (OSError, ValueError) as error:
                logger.warning(
                    "lecture_image_unreadable",
                    extra={"page_no": page_no, "error_type": type(error).__name__},
                )
                continue
            left -= len(images[page_no])
        return images, None

    async def word_pictures(
        self, stored: StoredFile, inner_path: str, page_no: int
    ) -> list[EmbeddedImage]:
        """The pictures on page `page_no` of the Word file (or the Word file at
        `inner_path` in the ZIP), in document order. Raises `ExtractError` if the
        kept original can't be read."""
        return await asyncio.to_thread(
            self._word_pictures, stored.original_path, inner_path, page_no
        )

    def _word_pictures(
        self, original_path: str, inner_path: str, page_no: int
    ) -> list[EmbeddedImage]:
        data = self.downloader.store.read(original_path)
        if inner_path:
            data = read_member(data, inner_path)
        return docx_page_images(data, page_no)

    async def _wait[T](
        self, check: Callable[[], T], done: Callable[[T], bool], deadline: float
    ) -> T:
        """Run `check` every `poll_seconds` until `done` or `deadline`."""
        while True:
            value = await asyncio.to_thread(check)
            remaining = deadline - self.clock()
            if done(value) or remaining <= 0:
                return value
            await self.sleep(min(self.poll_seconds, remaining))

    def _state(self, file_id: int) -> FileState:
        with self.engine.connect() as connection:
            row = connection.execute(
                select(files.c.status, files.c.error).where(files.c.id == file_id)
            ).one()
            ocr_pending = False
            if row.status == "processing":
                kinds = set(
                    connection.execute(
                        select(jobs.c.kind)
                        .distinct()
                        .where(
                            jobs.c.file_id == file_id,
                            jobs.c.status.in_(ACTIVE_JOB),
                        )
                    ).scalars()
                )
                ocr_pending = kinds == {"ocr"}
        return FileState(status=row.status, error=row.error, ocr_pending=ocr_pending)

    def _image_work(
        self, file_id: int, inner_path: str, first: int, last: int
    ) -> ImageWork:
        pages = (
            file_pages.c.file_id == file_id,
            file_pages.c.inner_path == inner_path,
            file_pages.c.page_no.between(first, last),
        )
        # The worker finishes the file it started, then takes the newest one
        # (`worker.visuals.take_file`).
        other = files.alias()
        unfinished = (
            select(file_pages.c.page_no)
            .where(file_pages.c.file_id == other.c.id, UNFINISHED)
            .exists()
        )
        # The first images of a new file come before every OCR job, but after the files
        # students are waiting to read (`worker.loop`).
        reading = (
            select(jobs.c.id)
            .where(
                jobs.c.kind == "extract",
                jobs.c.priority == JOB_PRIORITY["extract"],
                jobs.c.file_id != file_id,
                jobs.c.status.in_(ACTIVE_JOB),
            )
            .exists()
        )
        other_new = (
            select(other.c.id)
            .where(
                other.c.id != file_id,
                or_(other.c.id > file_id, _started(other)),
                needs_first_images(other),
                unfinished,
            )
            .exists()
        )
        # The other images are made when no job is left. OCR takes longer than a read
        # may wait; the file's own `extract` job ends right after it set `ready`.
        busy = (
            select(jobs.c.id)
            .where(
                or_(
                    jobs.c.kind == "ocr",
                    and_(jobs.c.kind == "extract", jobs.c.file_id != file_id),
                ),
                jobs.c.status.in_(ACTIVE_JOB),
            )
            .exists()
        )
        other_first = (
            select(other.c.id)
            .where(
                other.c.id != file_id,
                other.c.status == "ready",
                or_(other.c.id > file_id, _started(other)),
                unfinished,
            )
            .exists()
        )
        with self.engine.connect() as connection:
            row = connection.execute(
                select(
                    select(file_pages.c.page_no).where(*pages, UNCHECKED).exists(),
                    select(file_pages.c.page_no)
                    .where(*pages, file_pages.c.visual_queued)
                    .exists(),
                    and_(
                        files.c.extraction_version >= EXTRACTION_VERSION,
                        or_(
                            and_(
                                needs_first_images(files),
                                or_(_started(files), ~other_new),
                                ~reading,
                            ),
                            and_(
                                files.c.status == "ready",
                                or_(_started(files), ~other_first),
                                ~busy,
                            ),
                        ),
                    ),
                    files.c.visual_attempts,
                    _count_pages(UNCHECKED),
                    _count_pages(file_pages.c.visual_queued),
                ).where(files.c.id == file_id)
            ).one()
        return ImageWork(*row[:3], progress=(row[3], row[4], row[5]))

    def _pending_ocr(self, file_id: int) -> dict[str, PendingOcr]:
        with self.engine.connect() as connection:
            payloads = connection.execute(
                select(jobs.c.payload).where(
                    jobs.c.file_id == file_id,
                    jobs.c.kind == "ocr",
                    jobs.c.status.in_(ACTIVE_JOB),
                )
            ).scalars()
            pages: dict[str, set[int]] = {}
            images: dict[str, set[int]] = {}
            for payload in payloads:
                for key, found in (("pages", pages), ("images", images)):
                    for entry in payload.get(key, ()):
                        # Read again in the background: its text is there (T160).
                        if entry.get("renew"):
                            continue
                        found.setdefault(entry["inner_path"], set()).add(
                            entry["page_no"]
                        )
        return {
            inner_path: PendingOcr(
                frozenset(pages.get(inner_path, ())),
                frozenset(images.get(inner_path, ())),
            )
            for inner_path in pages.keys() | images.keys()
        }

    def _page_count(self, file_id: int, inner_path: str) -> int:
        with self.engine.connect() as connection:
            # Pages are numbered from 1 without gaps, so the last number is the count.
            count = connection.execute(
                select(func.coalesce(func.max(file_pages.c.page_no), 0)).where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.inner_path == inner_path,
                )
            ).scalar_one()
        return int(count)

    def _unread_pages(self, file_id: int) -> dict[str, frozenset[int]]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(file_pages.c.inner_path, file_pages.c.page_no).where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.text == PAGE_NOT_READ,
                )
            ).all()
        pages: dict[str, set[int]] = {}
        for row in rows:
            pages.setdefault(row.inner_path, set()).add(row.page_no)
        return {path: frozenset(numbers) for path, numbers in pages.items()}

    def _pages(
        self, file_id: int, inner_path: str, first: int, last: int
    ) -> list[StoredPage]:
        images_off = (
            select(settings.c.value == literal(True, JSONB))
            .where(settings.c.key == LECTURE_IMAGES_PAUSED)
            .scalar_subquery()
        )
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(
                    file_pages.c.page_no,
                    file_pages.c.text,
                    file_pages.c.ocr,
                    file_pages.c.has_images,
                    file_pages.c.has_formula,
                    case(
                        (images_off, "off"),
                        else_=func.coalesce(file_pages.c.visual, "unchecked"),
                    ).label("visual"),
                    file_pages.c.image_path,
                    file_pages.c.visual_queued,
                )
                .where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.inner_path == inner_path,
                    file_pages.c.page_no.between(first, last),
                )
                .order_by(file_pages.c.page_no)
            ).all()
        return [StoredPage(**row._asdict()) for row in rows]
