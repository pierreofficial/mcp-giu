"""The `render` job: one page's image, rendered on demand from the kept original (D12).

Queued by `store.render.request_render` when `view_page` asks for a page with no image
yet; the payload names the page (`{"inner_path": "", "page_no": 3}`). Only that page is
rendered, from the original on the volume (a PDF or PPTX inside a ZIP is read from the
kept ZIP by its `inner_path`), with no CMS request. The image is written to the volume
and the page's `image_path` is set. A page that already has an image is left as it is; the
worker draws the important pages in advance (`worker.visuals`, T145).

A PPTX slide is drawn from the deck converted to PDF by LibreOffice (T038). The deck is
converted once: the PDF is kept on the volume by the deck's content hash
(`converted/<sha256>.pdf`), and one conversion per deck runs at a time across workers
(a transaction advisory lock), so the other slides reuse it. When the conversion fails,
the failure is logged and kept (`converted/<sha256>.error`, so later slides don't retry
it) and the slide's embedded pictures are drawn instead; if the slide has none, the job
fails with the conversion's error. One that was killed or took longer than 2 minutes may
have met a busy or full container: its slides fail with `CONVERT_LATER` and it is tried
again when one is asked for some minutes later. The third such failure is kept (T149).

`PageDrawer` draws the pages of one document in one child process, which opens the
document once (T149). A page that takes longer than `RENDER_TIMEOUT_SECONDS` stops the
child and the other pages go on in a new one. A failure fails that page's job only: the
file's text stays readable, so `files.status` is not changed. The worker's render lane
(`worker.page_lane`) keeps the last document's child, and a spare one, for the next page.
"""

import contextlib
import hashlib
import json
import logging
import time
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from typing import Any, NamedTuple

from sqlalchemy import Engine, func, select, update
from sqlalchemy.exc import SQLAlchemyError

from giu_cms_mcp.render.pdf_page import TARGET_DPI, RenderError
from giu_cms_mcp.render.pptx_slide import (
    CONVERT_TIMEOUT_SECONDS,
    SLIDE_DPI,
    SOFFICE,
    ConversionError,
    ConversionInterrupted,
    convert_pptx_to_pdf,
    render_slide_images,
)
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import Job
from giu_cms_mcp.store.render import CONVERT_LATER, RENDERABLE, render_type
from giu_cms_mcp.store.volume import FileStore, InvalidStorePath
from giu_cms_mcp.worker.errors import JobError
from giu_cms_mcp.worker.ocr import inner_file
from giu_cms_mcp.worker.visual_child import ChildTimeout, PageChild, draw, load_pages

RENDER_TIMEOUT_SECONDS = 60
TIMEOUT_ERROR = (
    "Rendering the page took longer than the 1-minute limit and was stopped."
)
NO_PAGE = "The page to render does not exist."
UNSUPPORTED = "Page images are not supported for this file type."
NO_ORIGINAL = "The original file is missing from the file store."
# Pages of one request that may take too long, before the rest are given up.
MAX_TIMEOUTS = 2
# How often a deck's conversion may be interrupted before that counts as its own fault.
MAX_INTERRUPTIONS = 3
# How long an interrupted conversion isn't tried again. With the conversion itself it is
# less than `CONVERT_LATER_AFTER`, so the next job finds it over.
INTERRUPTED_SECONDS = 5 * 60.0

logger = logging.getLogger(__name__)


def handle_render(
    engine: Engine,
    store: FileStore,
    job: Job,
    timeout: float = RENDER_TIMEOUT_SECONDS,
    convert_timeout: float = CONVERT_TIMEOUT_SECONDS,
) -> None:
    inner_path, page_no = render_target(job.payload)
    drawer = PageDrawer(engine, store, timeout, convert_timeout)
    try:
        for _, error in drawer.draw(job.file_id, inner_path, [page_no]):
            if error is not None:
                raise error
    finally:
        drawer.close()


class StoredDocument(NamedTuple):
    """The document whose pages are asked for, with their `image_path`."""

    ext: str
    original_path: str
    extracted_at: datetime | None
    images: dict[int, str | None]


class PageDrawer:
    """Draws the pages of one document at a time, in a child that holds only that
    document. With `keep_spare`, a child is started ahead for the next document, since
    starting one takes longer than drawing several pages."""

    def __init__(
        self,
        engine: Engine,
        store: FileStore,
        timeout: float = RENDER_TIMEOUT_SECONDS,
        convert_timeout: float = CONVERT_TIMEOUT_SECONDS,
        *,
        keep_spare: bool = False,
    ) -> None:
        self._engine = engine
        self._store = store
        self._timeout = timeout
        self._convert_timeout = convert_timeout
        self._keep_spare = keep_spare
        self._spare: PageChild | None = None
        self._child: PageChild | None = None
        # The document the child holds: file, inner path, extraction time.
        self._held: tuple[int, str, datetime | None] | None = None
        self._dpi = TARGET_DPI
        # A deck that can't be converted: its slides are drawn from their pictures.
        self._deck: bytes | None = None
        self._deck_error = ""
        self._used = time.monotonic()

    def draw(
        self, file_id: int, inner_path: str, page_nos: Sequence[int]
    ) -> Iterator[tuple[int, Exception | None]]:
        """Draw and store each page that has no image yet. Yields each page number as
        soon as it is done, with its error if it failed. Raises what the database
        raises, which is not the page's fault."""
        document = self._stored(file_id, inner_path, page_nos)
        failure: Exception | None = None
        timeouts = 0
        for page_no in page_nos:
            error = failure
            if document is None or page_no not in document.images:
                error = JobError(NO_PAGE)
            elif document.images[page_no] is not None:
                error = None
            elif render_type(document.ext, inner_path) not in RENDERABLE:
                error = JobError(UNSUPPORTED)
            elif error is None:
                try:
                    self._hold(file_id, inner_path, document)
                except SQLAlchemyError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    self._drop_document()
                    error = failure = as_job_error(exc)
                else:
                    try:
                        image = self._draw_page(page_no)
                        self._save(file_id, inner_path, page_no, document, image)
                    except SQLAlchemyError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        error = as_job_error(exc)
                        if isinstance(exc, ChildTimeout):
                            self._drop_document()
                            timeouts += 1
                            if timeouts == MAX_TIMEOUTS:
                                failure = error
            yield page_no, error
        self._used = time.monotonic()

    def deck_to_convert(
        self, file_id: int, inner_path: str, page_nos: Sequence[int]
    ) -> bytes | None:
        """The PowerPoint deck these pages need converted first, which takes seconds."""
        document = self._stored(file_id, inner_path, page_nos)
        if (
            document is None
            or None not in document.images.values()
            or render_type(document.ext, inner_path) != "pptx"
            or self._held == (file_id, inner_path, document.extracted_at)
        ):
            return None
        try:
            deck = inner_file(self._store.read(document.original_path), inner_path)
            return None if converted(self._store, deck) is not None else deck
        except Exception:  # noqa: BLE001
            # `draw` meets the same error and reports it for each page.
            return None

    def convert(self, deck: bytes) -> None:
        """Convert the deck for the `draw` that follows, which reports a failure."""
        with contextlib.suppress(ConversionError, JobError):
            converted_pdf(self._engine, self._store, deck, self._convert_timeout)

    def start_spare(self) -> None:
        self._drop_dead_spare()
        if self._keep_spare and self._spare is None:
            spare = PageChild(self._timeout, waited_for=True)
            spare.start()
            self._spare = spare

    def drop_unused(self, seconds: float) -> None:
        """Stop the document's child once no page was asked for in `seconds`."""
        if self._held is not None and time.monotonic() - self._used > seconds:
            self._drop_document()

    def close(self) -> None:
        self._drop_document()
        if self._spare is not None:
            self._spare.close()
            self._spare = None

    def _stored(
        self, file_id: int, inner_path: str, page_nos: Sequence[int]
    ) -> StoredDocument | None:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(
                    files.c.ext,
                    files.c.original_path,
                    files.c.extracted_at,
                    file_pages.c.page_no,
                    file_pages.c.image_path,
                )
                .join(files, files.c.id == file_pages.c.file_id)
                .where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.inner_path == inner_path,
                    file_pages.c.page_no.in_(page_nos),
                )
            ).all()
        if not rows:
            return None
        images = {row.page_no: row.image_path for row in rows}
        return StoredDocument(*rows[0][:3], images)

    def _hold(self, file_id: int, inner_path: str, document: StoredDocument) -> None:
        """Load the document into a child, unless the current one holds it."""
        key = (file_id, inner_path, document.extracted_at)
        if self._held == key and self._child is not None and not self._child.died:
            return
        self._drop_document()
        self._drop_dead_spare()
        try:
            data = self._store.read(document.original_path)
        except (FileNotFoundError, InvalidStorePath):
            raise JobError(NO_ORIGINAL) from None
        data = inner_file(data, inner_path)
        self._dpi = TARGET_DPI
        if render_type(document.ext, inner_path) == "pptx":
            self._dpi = SLIDE_DPI
            try:
                data = converted_pdf(
                    self._engine, self._store, data, self._convert_timeout
                )
            except ConversionInterrupted as exc:
                logger.warning("Slide conversion interrupted: %s", exc)
                raise JobError(CONVERT_LATER) from None
            except ConversionError as exc:
                logger.warning(
                    "Slide conversion failed, using embedded images: %s", exc
                )
                self._deck, self._deck_error = data, str(exc)
        self._child = self._spare or PageChild(self._timeout, waited_for=True)
        self._spare = None
        if self._deck is None:
            self._ask(load_pages, data)
        self._held = key

    def _draw_page(self, page_no: int) -> bytes:
        if self._deck is None:
            return self._ask(draw, page_no, self._dpi)
        try:
            return self._ask(render_slide_images, self._deck, page_no)
        except RenderError as exc:
            raise JobError(f"{self._deck_error} {exc}") from None

    def _ask[T](self, function: Callable[..., T], *args: Any) -> T:
        assert self._child is not None
        steps = self._child.call(function, *args)
        while True:
            try:
                next(steps)
            except StopIteration as done:
                value: T = done.value
                return value

    def _save(
        self,
        file_id: int,
        inner_path: str,
        page_no: int,
        document: StoredDocument,
        image: bytes,
    ) -> None:
        path = page_image_path(file_id, inner_path, page_no)
        with self._engine.begin() as connection:
            # Not when the file was extracted again meanwhile: its page may be another
            # one now, and `view_page` asks again.
            unchanged = (
                select(files.c.id)
                .where(
                    files.c.id == file_id,
                    files.c.extracted_at.is_not_distinct_from(document.extracted_at),
                )
                .exists()
            )
            saved = connection.execute(
                update(file_pages)
                .where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.inner_path == inner_path,
                    file_pages.c.page_no == page_no,
                    file_pages.c.image_path.is_(None),
                    unchanged,
                )
                .values(image_path=path)
            )
            if saved.rowcount:
                self._store.write(path, image)

    def _drop_dead_spare(self) -> None:
        if self._spare is not None and self._spare.died:
            self._spare.close()
            self._spare = None

    def _drop_document(self) -> None:
        if self._child is not None:
            self._child.close()
        self._child = self._held = self._deck = None


def as_job_error(exc: Exception) -> Exception:
    if isinstance(exc, ChildTimeout):
        return JobError(TIMEOUT_ERROR)
    return JobError(str(exc)) if isinstance(exc, RenderError) else exc


class Interruptions(NamedTuple):
    """The conversions of a deck that were interrupted (`converted/<sha256>.retry`)."""

    times: int = 0
    last: float = 0.0
    error: str = ""


def interruptions(store: FileStore, digest: str) -> Interruptions:
    try:
        return Interruptions(*json.loads(store.read(f"converted/{digest}.retry")))
    except FileNotFoundError:
        return Interruptions()


def converted(store: FileStore, deck: bytes, waited_for: bool = True) -> bytes | None:
    """The deck's PDF if it was converted before, `None` if it is to be converted now.
    Raises `ConversionError` if it failed, or, when a student waits for it,
    `ConversionInterrupted` if it was interrupted a moment ago."""
    digest = hashlib.sha256(deck).hexdigest()
    with contextlib.suppress(FileNotFoundError):
        return store.read(f"converted/{digest}.pdf")
    with contextlib.suppress(FileNotFoundError):
        raise ConversionError(store.read(f"converted/{digest}.error").decode())
    if waited_for:
        before = interruptions(store, digest)
        if time.time() - before.last < INTERRUPTED_SECONDS:
            raise ConversionInterrupted(before.error)
    return None


def converted_pdf(
    engine: Engine,
    store: FileStore,
    deck: bytes,
    timeout: float,
    soffice: Sequence[str] = SOFFICE,
    waited_for: bool = True,
) -> bytes:
    """The PDF of `deck`, converted once and kept on the volume. Raises
    `ConversionError` when it can't be converted, now or in an earlier job. An
    interruption counts only when a student waits for the conversion (`waited_for`): the
    one in the background (T145) gives way to other work, so it may just be slow."""
    digest = hashlib.sha256(deck).hexdigest()
    pdf_path, error_path = f"converted/{digest}.pdf", f"converted/{digest}.error"
    pdf = converted(store, deck, waited_for)
    if pdf is not None:
        return pdf
    with engine.begin() as connection:
        # A worker converting the same deck holds this until it has stored the result;
        # the others wait here, then find it on the volume.
        key = f"convert:{digest}"
        connection.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0)))
        )
        pdf = converted(store, deck, waited_for)
        if pdf is not None:
            return pdf
        try:
            pdf = convert_pptx_to_pdf(deck, timeout, soffice)
        except ConversionInterrupted as exc:
            if not waited_for:
                raise
            times = interruptions(store, digest).times + 1
            if times >= MAX_INTERRUPTIONS:
                store.write(error_path, str(exc).encode())
                raise ConversionError(str(exc)) from None
            failure = Interruptions(times, time.time(), str(exc))
            store.write(f"converted/{digest}.retry", json.dumps(failure).encode())
            raise
        except ConversionError as exc:
            store.write(error_path, str(exc).encode())
            raise
        except RenderError as exc:
            # The deck itself is unreadable: no fallback can draw it either.
            raise JobError(str(exc)) from None
        store.write(pdf_path, pdf)
    return pdf


def render_target(payload: dict[str, Any]) -> tuple[str, int]:
    """The `(inner_path, page_no)` named by a `render` job's payload."""
    try:
        return str(payload.get("inner_path", "")), int(payload["page_no"])
    except (KeyError, TypeError, ValueError):
        raise JobError("The render job does not name a page.") from None


def page_image_path(file_id: int, inner_path: str, page_no: int) -> str:
    """The volume path of a rendered page. An inner file is named by a hash of its
    `inner_path`, which may hold characters the volume refuses."""
    if not inner_path:
        return f"pages/{file_id}/{page_no}.png"
    digest = hashlib.sha256(inner_path.encode()).hexdigest()[:16]
    return f"pages/{file_id}/{digest}-{page_no}.png"
