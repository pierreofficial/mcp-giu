"""Chooses and draws the important pages of stored files, for `read_file` (T145, D12).

A student who asks about a page should get its circuit, plot or photo with the text,
without the assistant having to ask for it. So when the worker has no job, it takes the
newest `ready` file with unchecked pages, decides what each page shows
(`extract.visuals`), stores that in `file_pages.visual`, and draws the `important` pages
into `image_path`, where `view_page` looks too. This covers new files right after their
text is ready, and files stored before T145, with no CMS request.

**Students first.** The work on a file is a generator. Each `run_next` does one step of
at most about a second, in a child process at the lowest CPU priority
(`worker.visual_child`), and the worker looks for a job between two steps. There is no
job kind of its own: a file with a waiting job isn't `ready` to read, and an older
worker would fail a kind it doesn't know.

**Best effort.** Nothing here changes a file's text or status. A document whose pages
can't be judged gets `maybe` where the extraction saw something and `none` elsewhere. A
page that can't be drawn stays `important`, and `read_file` lists it. A file that stops
the worker is given up after `MAX_ATTEMPTS`.

| File | What is judged and drawn |
|---|---|
| PDF | Its pages |
| PowerPoint | The deck converted to PDF by LibreOffice, kept for `view_page`; not converted when no slide has a picture or drawing. Charts, SmartArt and embedded objects are always `important` |
| Word | The pictures of each page, on one page without the text |
| PNG, JPG | Always `important`; the file is the image |
| ZIP | Each file in it, as above |
| Others | Nothing is drawn |
"""

import logging
import sys
import threading
import time
from collections.abc import Generator, Iterator, Mapping, Sequence
from concurrent.futures import Future, wait
from contextlib import contextmanager
from datetime import datetime
from typing import Any, NamedTuple

from sqlalchemy import (
    Connection,
    Engine,
    case,
    func,
    or_,
    select,
    update,
)

from giu_cms_mcp.extract import EXTRACTION_VERSION, is_image
from giu_cms_mcp.extract.pptx import look_at_slides
from giu_cms_mcp.extract.visuals import Level
from giu_cms_mcp.render.pdf_page import TARGET_DPI
from giu_cms_mcp.render.pptx_slide import (
    CONVERT_TIMEOUT_SECONDS,
    SLIDE_DPI,
    SOFFICE,
    ConversionInterrupted,
    ConversionTimeout,
)
from giu_cms_mcp.store.files import UNCHECKED, UNFINISHED, file_pages, files
from giu_cms_mcp.store.first_images import (
    FIRST_IMAGES,
    has_job,
    needs_first_images,
)
from giu_cms_mcp.store.settings import LECTURE_IMAGES_PAUSED, read_flag
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.errors import safe_error
from giu_cms_mcp.worker.ocr import document_kind, inner_file
from giu_cms_mcp.worker.reextract import CHANGED_TYPES
from giu_cms_mcp.worker.render import converted_pdf, page_image_path
from giu_cms_mcp.worker.visual_child import (
    CALL_SECONDS,
    LOWEST_PRIORITY,
    WAIT_SECONDS,
    ChildTimeout,
    PageChild,
    choose,
    draw,
    load_docx,
    load_pdf,
    load_slides,
)

DRAWN_TYPES = ("pdf", "pptx", "docx")
# A file's images on the volume: about 60 MB at most. The pages over it are listed.
MAX_FILE_IMAGES = 200
# How often the work on a file may start without saving anything.
MAX_ATTEMPTS = 3
# Longest wait for the look at the pages of one document; a 1,300-page book takes
# seconds.
CHOOSE_SECONDS = 5 * 60.0
# Pages of one document that may take too long to draw.
MAX_DRAW_TIMEOUTS = 3
BACKGROUND_SOFFICE = (
    SOFFICE
    if sys.platform == "win32"
    else ("nice", "-n", str(LOWEST_PRIORITY), *SOFFICE)
)
LEVEL_ORDER: tuple[Level, ...] = ("none", "maybe", "important")

logger = logging.getLogger(__name__)

type Steps[T] = Generator[None, None, T]


class WaitingFile(NamedTuple):
    id: int
    ext: str
    original_path: str
    extracted_at: datetime | None


class FileChanged(Exception):
    """The file was extracted again or deleted while its pages were looked at."""


class LectureImages:
    """Does one step of the work per call of `run_next`."""

    # Most images a file gets from this work; `None` draws all its queued pages.
    limit: int | None = None

    def __init__(
        self,
        engine: Engine,
        store: FileStore,
        soffice: Sequence[str] = BACKGROUND_SOFFICE,
        call_seconds: float = CALL_SECONDS,
    ) -> None:
        self._engine = engine
        self._store = store
        self._soffice = soffice
        self._call_seconds = call_seconds
        self._work: Steps[None] | None = None

    def run_next(self) -> bool:
        """Returns whether there may be more to do."""
        try:
            if read_flag(self._engine, LECTURE_IMAGES_PAUSED):
                self.close()
                return False
            if self._work is None:
                file = self._take()
                if file is None:
                    return False
                self._work = self._file(file)
            next(self._work)
        except StopIteration:
            self._work = None
        except FileChanged:
            self._work = None
        # The file keeps its text; it must not stop the jobs.
        except Exception as exc:  # noqa: BLE001
            self._work = None
            logger.warning("lecture_images_failed", extra={"error": safe_error(exc)})
            return False
        return True

    def close(self) -> None:
        """Stop the file in progress; it is taken again later."""
        if self._work is not None:
            self._work.close()
            self._work = None

    def _take(self) -> WaitingFile | None:
        return take_file(self._engine)

    def _file(self, file: WaitingFile) -> Steps[None]:
        started = time.monotonic()
        settle_undrawn(self._engine, file)
        data: bytes | None = None
        for inner_path in waiting_documents(self._engine, file.id):
            if self._has_enough(file):
                break
            if data is None:
                data = self._store.read(file.original_path)
            kind = document_kind(file.ext, inner_path)
            yield from self._document(file, inner_path, kind, data)
        logger.info(
            "lecture_images_done",
            extra={
                "file_id": file.id,
                "seconds": round(time.monotonic() - started, 1),
                "images": count_images(self._engine, file.id),
            },
        )

    def _document(
        self, file: WaitingFile, inner_path: str, kind: str, original: bytes
    ) -> Steps[None]:
        child = PageChild(self._call_seconds)
        try:
            try:
                document = inner_file(original, inner_path)
                if kind == "pptx" and not has_hints(self._engine, file, inner_path):
                    settle(self._engine, file, inner_path)
                    return
                known: dict[int, Level] = {}
                if kind == "docx":
                    for page_no in (yield from child.call(load_docx, document)):
                        known[page_no] = "maybe"
                elif kind == "pptx":
                    slides = yield from child.call(look_at_slides, document)
                    known = {n: level for n, (level, _) in enumerate(slides, start=1)}
                    document = yield from self._convert(document)
                    read = [pictures for _, pictures in slides]
                    yield from child.call(load_slides, document, read)
                else:
                    yield from child.call(load_pdf, document)
                if has_unchecked(self._engine, file, inner_path):
                    levels = yield from choose_pages(child)
                    save_levels(self._engine, file, inner_path, highest(levels, known))
            except FileChanged:
                raise
            except Exception as exc:
                # LibreOffice was killed: the file is taken again, `MAX_ATTEMPTS` times.
                # Not after a timeout, which would take minutes each time.
                if isinstance(exc, ConversionInterrupted) and not isinstance(
                    exc, ConversionTimeout
                ):
                    raise
                log_failure("lecture_images_not_chosen", file, exc)
                settle(self._engine, file, inner_path)
                return
            load = load_docx if kind == "docx" else load_pdf
            dpi = SLIDE_DPI if kind == "pptx" else TARGET_DPI
            timeouts = 0
            for page_no in queued_pages(self._engine, file.id, inner_path):
                if self._has_enough(file):
                    return
                try:
                    image = yield from child.call(draw, page_no, dpi)
                except Exception as exc:  # noqa: BLE001
                    log_failure("lecture_image_failed", file, exc)
                    settle(self._engine, file, inner_path, page_no)
                    if isinstance(exc, ChildTimeout):
                        timeouts += 1
                        if timeouts == MAX_DRAW_TIMEOUTS:
                            settle(self._engine, file, inner_path)
                            return
                        yield from child.call(load, document)
                    continue
                save_image(self._engine, self._store, file, inner_path, page_no, image)
                yield
        finally:
            child.close()

    def _has_enough(self, file: WaitingFile) -> bool:
        return (
            self.limit is not None and count_images(self._engine, file.id) >= self.limit
        )

    def _convert(self, deck: bytes) -> Steps[bytes]:
        """The deck as a PDF. LibreOffice runs in its own process; the thread only
        waits for it, so the worker can go on."""
        result: Future[bytes] = Future()

        def convert() -> None:
            try:
                result.set_result(
                    converted_pdf(
                        self._engine,
                        self._store,
                        deck,
                        CONVERT_TIMEOUT_SECONDS,
                        self._soffice,
                        waited_for=False,
                    )
                )
            except Exception as exc:  # noqa: BLE001
                result.set_exception(exc)

        threading.Thread(target=convert, name="convert-deck", daemon=True).start()
        while not wait([result], WAIT_SECONDS).done:
            yield
        return result.result()


class FirstImages(LectureImages):
    """The same for the first images of files a student has just opened, before their
    OCR is done (T149). The student may be waiting, so LibreOffice runs at the normal
    priority. `LectureImages` draws the rest once the OCR is done."""

    limit = FIRST_IMAGES

    def __init__(
        self,
        engine: Engine,
        store: FileStore,
        soffice: Sequence[str] = SOFFICE,
        call_seconds: float = CALL_SECONDS,
    ) -> None:
        super().__init__(engine, store, soffice, call_seconds)

    def _take(self) -> WaitingFile | None:
        return take_file(self._engine, new_only=True)


def choose_pages(child: PageChild) -> Steps[dict[int, Level]]:
    levels: dict[int, Level] = {}
    limit = child.waited_seconds + CHOOSE_SECONDS
    more = True
    while more:
        if child.waited_seconds > limit:
            raise ChildTimeout("Looking at the pages took too long.")
        found, more = yield from child.call(choose)
        levels |= found
        yield
    return levels


def highest(
    levels: Mapping[int, Level], known: Mapping[int, Level]
) -> dict[int, Level]:
    return {
        page_no: max(level, known.get(page_no, "none"), key=LEVEL_ORDER.index)
        for page_no, level in levels.items()
    }


def log_failure(event: str, file: WaitingFile, exc: Exception) -> None:
    logger.warning(event, extra={"file_id": file.id, "error": safe_error(exc)})


# The file's rows ----------------------------------------------------------------

# What the extraction knew: a picture or a drawing it noticed.
HINTED_LEVEL = case((file_pages.c.has_images, "maybe"), else_="none")


def take_file(engine: Engine, *, new_only: bool = False) -> WaitingFile | None:
    """The newest file with pages to check or draw. A file `worker.reextract` will read
    again waits for that, so its pages are looked at once. `new_only` takes only the
    files that need their first images, also while they wait for OCR."""
    ready = (
        [needs_first_images(files)]
        if new_only
        else [files.c.status == "ready", ~has_job(files, ["extract", "ocr"])]
    )
    unfinished = (
        select(file_pages.c.page_no)
        .where(file_pages.c.file_id == files.c.id, UNFINISHED)
        .exists()
    )
    with engine.begin() as connection:
        row = connection.execute(
            select(
                files.c.id,
                files.c.ext,
                files.c.original_path,
                files.c.extracted_at,
                files.c.visual_attempts,
            )
            .where(
                *ready,
                or_(
                    files.c.extraction_version >= EXTRACTION_VERSION,
                    files.c.ext.not_in(CHANGED_TYPES),
                ),
                unfinished,
            )
            .order_by(files.c.id.desc())
            .limit(1)
            .with_for_update(skip_locked=True)
        ).one_or_none()
        if row is None:
            return None
        file = WaitingFile(*row[:4])
        if row.visual_attempts >= MAX_ATTEMPTS:
            logger.warning("lecture_images_given_up", extra={"file_id": file.id})
            settle_pages(connection, file.id)
        else:
            connection.execute(
                update(files)
                .where(files.c.id == file.id)
                .values(visual_attempts=files.c.visual_attempts + 1)
            )
    return file


@contextmanager
def saving(
    engine: Engine, file: WaitingFile, *, progress: bool = True
) -> Iterator[Connection]:
    """A transaction that holds the file's row, so the file can't be deleted or
    extracted again before the change is stored. Raises `FileChanged` if it was.
    `progress` starts the count of attempts again."""
    with engine.begin() as connection:
        current = connection.execute(
            update(files)
            .where(
                files.c.id == file.id,
                files.c.extracted_at.is_not_distinct_from(file.extracted_at),
                files.c.status.in_(("processing", "ready")),
            )
            .values(visual_attempts=0 if progress else files.c.visual_attempts)
            .returning(files.c.id)
        ).one_or_none()
        if current is None:
            raise FileChanged
        yield connection


def settle(
    engine: Engine,
    file: WaitingFile,
    inner_path: str,
    page_no: int | None = None,
) -> None:
    """Nothing more is known about, or drawn for, this document or page."""
    with saving(engine, file) as connection:
        settle_pages(connection, file.id, inner_path, page_no)


def settle_pages(
    connection: Connection,
    file_id: int,
    inner_path: str | None = None,
    page_no: int | None = None,
) -> None:
    statement = update(file_pages).where(file_pages.c.file_id == file_id, UNFINISHED)
    if inner_path is not None:
        statement = statement.where(file_pages.c.inner_path == inner_path)
    if page_no is not None:
        statement = statement.where(file_pages.c.page_no == page_no)
    connection.execute(
        statement.values(
            visual=func.coalesce(file_pages.c.visual, HINTED_LEVEL),
            visual_queued=False,
        )
    )


def settle_undrawn(engine: Engine, file: WaitingFile) -> None:
    """The pages that need no look: PNG and JPG files are images already, and the types
    not in `DRAWN_TYPES` have no pages to draw."""
    with saving(engine, file, progress=False) as connection:
        for inner_path in waiting_documents(connection, file.id):
            kind = document_kind(file.ext, inner_path)
            if is_image(kind):
                set_level(connection, file.id, inner_path, "important")
            elif kind not in DRAWN_TYPES:
                settle_pages(connection, file.id, inner_path)


def waiting_documents(source: Engine | Connection, file_id: int) -> list[str]:
    """The `inner_path` of each document with unfinished pages."""
    statement = (
        select(file_pages.c.inner_path)
        .where(file_pages.c.file_id == file_id, UNFINISHED)
        .distinct()
        .order_by(file_pages.c.inner_path)
    )
    if isinstance(source, Connection):
        return list(source.execute(statement).scalars())
    with source.connect() as connection:
        return list(connection.execute(statement).scalars())


def has_hints(engine: Engine, file: WaitingFile, inner_path: str) -> bool:
    return any_page(engine, file, inner_path, file_pages.c.has_images)


def has_unchecked(engine: Engine, file: WaitingFile, inner_path: str) -> bool:
    return any_page(engine, file, inner_path, UNCHECKED)


def any_page(
    engine: Engine, file: WaitingFile, inner_path: str, condition: Any
) -> bool:
    statement = select(file_pages.c.page_no).where(
        file_pages.c.file_id == file.id,
        file_pages.c.inner_path == inner_path,
        condition,
    )
    with engine.connect() as connection:
        return connection.execute(statement.limit(1)).first() is not None


def queued_pages(engine: Engine, file_id: int, inner_path: str) -> list[int]:
    statement = (
        select(file_pages.c.page_no)
        .where(
            file_pages.c.file_id == file_id,
            file_pages.c.inner_path == inner_path,
            file_pages.c.visual_queued,
        )
        .order_by(file_pages.c.page_no)
    )
    with engine.connect() as connection:
        return list(connection.execute(statement).scalars())


def set_level(
    connection: Connection,
    file_id: int,
    inner_path: str,
    level: Level,
    page_nos: list[int] | None = None,
) -> None:
    statement = update(file_pages).where(
        file_pages.c.file_id == file_id,
        file_pages.c.inner_path == inner_path,
        UNCHECKED,
    )
    if page_nos is not None:
        statement = statement.where(file_pages.c.page_no.in_(page_nos))
    connection.execute(statement.values(visual=level))


def save_levels(
    engine: Engine, file: WaitingFile, inner_path: str, levels: Mapping[int, Level]
) -> None:
    """Store the document's levels and queue its important pages without an image, as
    many as the file may still have."""
    with saving(engine, file) as connection:
        for level in LEVEL_ORDER:
            page_nos = [page_no for page_no, found in levels.items() if found == level]
            if page_nos:
                set_level(connection, file.id, inner_path, level, page_nos)
        settle_pages(connection, file.id, inner_path)
        important = file_pages.c.visual == "important"
        used = connection.execute(
            select(func.count()).where(
                file_pages.c.file_id == file.id,
                important,
                or_(file_pages.c.image_path.is_not(None), file_pages.c.visual_queued),
            )
        ).scalar_one()
        chosen = (
            select(file_pages.c.page_no)
            .where(
                file_pages.c.file_id == file.id,
                file_pages.c.inner_path == inner_path,
                important,
                file_pages.c.image_path.is_(None),
            )
            .order_by(file_pages.c.page_no)
            .limit(max(0, MAX_FILE_IMAGES - used))
        )
        connection.execute(
            update(file_pages)
            .where(
                file_pages.c.file_id == file.id,
                file_pages.c.inner_path == inner_path,
                file_pages.c.page_no.in_(chosen.scalar_subquery()),
            )
            .values(visual_queued=True)
        )


def save_image(
    engine: Engine,
    store: FileStore,
    file: WaitingFile,
    inner_path: str,
    page_no: int,
    image: bytes,
) -> None:
    page = (
        file_pages.c.file_id == file.id,
        file_pages.c.inner_path == inner_path,
        file_pages.c.page_no == page_no,
    )
    path = page_image_path(file.id, inner_path, page_no)
    with saving(engine, file) as connection:
        # `view_page` may have rendered the page meanwhile.
        drawn = connection.execute(
            update(file_pages)
            .where(*page, file_pages.c.image_path.is_(None))
            .values(image_path=path)
        )
        connection.execute(update(file_pages).where(*page).values(visual_queued=False))
        if drawn.rowcount:
            # Before the commit: a file deleted meanwhile leaves no image behind.
            store.write(path, image)


def count_images(engine: Engine, file_id: int) -> int:
    with engine.connect() as connection:
        return connection.execute(
            select(func.count()).where(
                file_pages.c.file_id == file_id,
                file_pages.c.visual == "important",
                file_pages.c.image_path.is_not(None),
            )
        ).scalar_one()
