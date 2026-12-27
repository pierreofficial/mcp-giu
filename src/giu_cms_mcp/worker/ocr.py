"""The `ocr` job: text for the pages of a file that have no text layer (D07, T031) and
for the large images embedded in its pages, slides and Word text (T074), and for PNG
and JPG files, read as one large image each.

Queued by the `extract` job in batches of a few pages and images (T101); every batch
runs as its own job, in a child process, so that OCR can be stopped when the file's
batches together take longer than the 5-minute limit for one file (P04 R13). The
worker keeps a file's child from one of its batches to the next, so the OCR models
load once per file; a batch of another file, a failed or timed-out batch, or an idle
worker stops it (`OcrProcess`). Each batch's payload holds the time left
(`ocr_seconds_left`); when a batch ends, the time it
used is taken off the file's batches still queued. The limit covers all its pages and
images, including those of files inside a ZIP, which are read from the kept ZIP by
their `inner_path` (T036). Pages with no text layer are read first, then images, in page
order. Those not reached within the limit are skipped: the page's text says so
(`store.files.PAGE_NOT_READ` is the whole text of a page not read), and the file still
becomes `ready` with the pages that were read (T144).

OCR gives way (T149): the child is paused while a page is drawn that a student waits
for, and between two pages the worker reads other students' new files and draws a new
file's first images (`between`). Neither counts in the limit.

Each batch stores its pages' text when it is done, so they can be read at once. The
OCR'd text of a page replaces its empty text with `ocr = true`. An image's text is
added to its page's text (`extract.embedded`) and `ocr` stays false. The file becomes
`ready`, with its text fingerprint, when its last batch is done. Any failure marks the
file `failed` with a message that is safe to store. The original stays on the volume
(D12).
"""

import hashlib
import multiprocessing
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache, partial
from multiprocessing.pool import Pool
from types import TracebackType
from typing import Any, Self

import pymupdf
from sqlalchemy import Connection, Engine, false, func, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB

from giu_cms_mcp.extract import ExtractError
from giu_cms_mcp.extract.docx import docx_page_pictures, page_text, read_pages
from giu_cms_mcp.extract.embedded import (
    EmbeddedPicture,
    image_section,
    picture_texts,
    stored_image_text,
    with_section,
)
from giu_cms_mcp.extract.image import (
    IMAGE_EXTENSIONS,
    image_file_pictures,
    image_file_text,
)
from giu_cms_mcp.extract.ocr import ocr_image, ocr_pdf_pages
from giu_cms_mcp.extract.pdf import pdf_page_pictures
from giu_cms_mcp.extract.pptx import open_presentation, slide_pictures
from giu_cms_mcp.extract.zip import extension, is_zip, read_member
from giu_cms_mcp.logs import configure_logging
from giu_cms_mcp.store.files import (
    PAGE_NOT_READ,
    file_pages,
    files,
    page_text_sha256,
)
from giu_cms_mcp.store.jobs import Job, jobs
from giu_cms_mcp.store.volume import FileStore, InvalidStorePath
from giu_cms_mcp.worker.background import background
from giu_cms_mcp.worker.errors import JobError, safe_error
from giu_cms_mcp.worker.visual_child import free_memory

OCR_TIMEOUT_SECONDS = 5 * 60
NOT_PDF = "OCR is only supported for PDF files."
NO_IMAGE_OCR = (
    "Image OCR is only supported for PDF, PowerPoint, Word, PNG and JPG files."
)
IMAGE_KINDS = {"pdf", "pptx", "docx", *IMAGE_EXTENSIONS}


class OcrTimeout(Exception):
    pass


@dataclass(frozen=True)
class ImageRequest:
    """`count` large images to read on page `page_no` of the file at `inner_path`."""

    inner_path: str
    page_no: int
    count: int


def handle_ocr(
    engine: Engine,
    store: FileStore,
    job: Job,
    timeout: float = OCR_TIMEOUT_SECONDS,
    process: "OcrProcess | None" = None,
    between: Callable[[], None] | None = None,
) -> None:
    """Read one batch of a file's pages and images. `timeout` caps the file's whole
    OCR time; the batch gets what is left of it (`ocr_seconds_left`). With `process`,
    the batch runs in its child kept for the file; otherwise in a child of its own.
    `between` is called before each page and image, for work that can't wait."""
    with engine.begin() as connection:
        file = connection.execute(
            select(files.c.ext, files.c.original_path).where(files.c.id == job.file_id)
        ).one()
    try:
        pages = pages_to_read(job.payload)
        images = images_to_read(job.payload)
        kinds = {
            inner_path: document_kind(file.ext, inner_path)
            for inner_path in [*pages, *(request.inner_path for request in images)]
        }
        if any(kinds[inner_path] != "pdf" for inner_path in pages):
            raise JobError(NOT_PDF)
        if any(kinds[request.inner_path] not in IMAGE_KINDS for request in images):
            raise JobError(NO_IMAGE_OCR)
        try:
            data = store.read(file.original_path)
        except (FileNotFoundError, InvalidStorePath):
            raise JobError(
                "The original file is missing from the file store."
            ) from None
        documents = {
            inner_path: (kind, inner_file(data, inner_path))
            for inner_path, kind in kinds.items()
        }
        seconds_left = min(
            timeout, float(job.payload.get("ocr_seconds_left", OCR_TIMEOUT_SECONDS))
        )
        child = (
            OcrChild(documents, seconds_left)
            if process is None
            else process.child(job.file_id, documents, seconds_left)
        )
        with child:
            if between is not None:
                child.between = between
            page_texts = read_page_texts(child, pages)
            image_texts = read_images(child, images)
        save_ocr_text(
            engine,
            job,
            page_texts,
            image_texts,
            partial(text_with_images, documents),
            seconds_used=child.seconds_used,
        )
    # The file must not stay `processing` whatever went wrong; the job loop records
    # the job's own failure.
    except Exception as exc:
        fail_file(engine, job.file_id, safe_error(exc))
        raise


def fail_file(engine: Engine, file_id: int, error: str) -> None:
    """Mark the file `failed` with `error`, and its OCR batches still queued too, so
    that they don't run or show as pending. A `ready` file, read again in the
    background (`worker.reextract`), keeps its text and stays `ready`, and gets the
    fingerprint its last batch would have set."""
    with engine.begin() as connection:
        connection.execute(
            update(files)
            .where(files.c.id == file_id, files.c.status != "ready")
            .values(status="failed", error=error)
        )
        connection.execute(
            update(files)
            .where(files.c.id == file_id, files.c.status == "ready")
            .values(text_sha256=page_text_sha256(file_id))
        )
        connection.execute(
            update(jobs)
            .where(
                jobs.c.file_id == file_id,
                jobs.c.kind == "ocr",
                jobs.c.status == "queued",
            )
            .values(status="failed", error=error)
        )


def pages_to_read(payload: dict[str, Any]) -> dict[str, list[int]]:
    """The page numbers in an `ocr` job's payload (`{"pages": [{"inner_path": "",
    "page_no": 2}, ...]}`) by `inner_path`, in payload order."""
    requests: dict[str, list[int]] = {}
    for page in payload.get("pages", []):
        inner_path = str(page.get("inner_path", ""))
        requests.setdefault(inner_path, []).append(int(page["page_no"]))
    return requests


def images_to_read(payload: dict[str, Any]) -> list[ImageRequest]:
    """The large images in an `ocr` job's payload (`{"images": [{"inner_path": "",
    "page_no": 2, "count": 1}, ...]}`), in payload order, which is page order."""
    return [
        ImageRequest(
            str(image.get("inner_path", "")), int(image["page_no"]), int(image["count"])
        )
        for image in payload.get("images", [])
    ]


def document_kind(ext: str, inner_path: str) -> str:
    """The extension of the file itself (`""`) or of the file at `inner_path` in a ZIP;
    `""` for a non-ZIP file asked for an inner file."""
    if not inner_path:
        return ext.lower().lstrip(".")
    return extension(inner_path) if is_zip(ext) else ""


def inner_file(data: bytes, inner_path: str) -> bytes:
    """The file itself for `""`, otherwise the file at `inner_path` in the ZIP `data`."""
    if not inner_path:
        return data
    try:
        return read_member(data, inner_path)
    except ExtractError as exc:
        raise JobError(str(exc)) from None


def read_page_texts(
    child: "OcrChild", pages: Mapping[str, Sequence[int]]
) -> dict[tuple[str, int], str | None]:
    """The text of each requested page by `(inner_path, page_no)`; `None` for the
    pages not reached within the time limit. One call per page, so the limit loses
    only the page it stops."""
    texts: dict[tuple[str, int], str | None] = {}
    timed_out = False
    for inner_path, page_nos in pages.items():
        for page_no in page_nos:
            text = None
            if not timed_out:
                try:
                    text = child.call(ocr_document_pages, inner_path, [page_no])[
                        page_no
                    ]
                except OcrTimeout:
                    timed_out = True
            texts[(inner_path, page_no)] = text
    return texts


def read_images(
    child: "OcrChild", requests: Sequence[ImageRequest]
) -> dict[tuple[str, int], list[str | None]]:
    """The text of each requested image by `(inner_path, page_no)`, in order; `None`
    for the images not reached within the time limit."""
    texts: dict[tuple[str, int], list[str | None]] = {}
    timed_out = False
    for request in requests:
        page = texts.setdefault((request.inner_path, request.page_no), [])
        for index in range(request.count):
            text = None
            if not timed_out:
                try:
                    text = child.call(
                        ocr_embedded_picture, request.inner_path, request.page_no, index
                    )
                except OcrTimeout:
                    timed_out = True
            page.append(text)
    return texts


def text_with_images(
    documents: Mapping[str, tuple[str, bytes]],
    inner_path: str,
    page_no: int,
    text: str,
    image_texts: Sequence[str | None],
) -> str:
    """The page's `text` with its images' text: at the end of a PDF page or a slide,
    after the paragraph or table holding each image in a Word file, and as the whole
    text of a PNG or JPG file.

    A page read again in the background already has the text its images gave before
    (`worker.reextract`). The new text replaces it, unless time ran out. An image that
    gives none now keeps its old one; when the old texts can't be matched to the images,
    because some never had one, the page keeps its text if fewer images give one now."""
    before = stored_image_text(text)
    if before and None in image_texts:
        return text
    old_texts = picture_texts(before)
    if len(old_texts) == len(image_texts):
        image_texts = [
            new or old for new, old in zip(image_texts, old_texts, strict=True)
        ]
    elif sum(1 for new in image_texts if new) < len(old_texts):
        return text
    kind, data = documents[inner_path]
    if kind in IMAGE_EXTENSIONS:
        return image_file_text(image_texts)
    if kind == "docx":
        try:
            pages = read_pages(data)
        except ExtractError as exc:
            raise JobError(str(exc)) from None
        if not 1 <= page_no <= len(pages):
            return text
        return page_text(pages[page_no - 1], image_texts)
    label = f"slide {page_no}" if kind == "pptx" else f"page {page_no}"
    own = text.removesuffix(before).rstrip()
    return with_section(own, image_section(label, image_texts))


class OcrChild:
    """A child process that holds one file's documents (`{inner_path: (kind, bytes)}`)
    and runs OCR calls for them, all within `timeout` seconds from its start. A call
    past the limit raises `OcrTimeout`; leaving the `with` block kills the child,
    finished or not, and sets `seconds_used`. With no time left, no child is
    started.

    With `process`, the child is the one `OcrProcess` keeps for the file `file_id`:
    leaving the `with` block keeps it for the file's next batch, unless the block
    raised (`OcrTimeout` included), which closes it."""

    def __init__(
        self,
        documents: Mapping[str, tuple[str, bytes]],
        timeout: float,
        process: "OcrProcess | None" = None,
        file_id: int = 0,
    ) -> None:
        self.documents = dict(documents)
        self.timeout = timeout
        self.process = process
        self.file_id = file_id
        self.seconds_used = 0.0
        self.between: Callable[[], None] | None = None

    def __enter__(self) -> Self:
        self.started = background.running_time()
        self.deadline = self.started + self.timeout
        self.pool: Pool | None = None
        self.unsent: dict[str, tuple[str, bytes]] = {}
        self.timed_out = False
        if self.timeout > 0 and self.process is not None:
            self.pool, self.unsent = self.process.pool_for(self.file_id, self.documents)
        elif self.timeout > 0:
            self.pool = new_pool(self.documents)
            background.add(self.pool)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self.process is not None:
            # A timed-out call may still be running in the child: never keep it.
            if exc_type is not None or self.timed_out:
                self.process.close()
        elif self.pool is not None:
            background.remove(self.pool)
            self.pool.terminate()
            self.pool.join()
        self.seconds_used = background.running_time() - self.started

    def call[T](self, function: Callable[..., T], *args: Any) -> T:
        """`function(*args)` in the child. Exceptions in the child are raised here."""
        if self.between is not None:
            began = background.running_time()
            self.between()
            aside = background.running_time() - began
            self.started += aside
            self.deadline += aside
        if self.unsent:
            unsent, self.unsent = self.unsent, {}
            self._call(add_documents, unsent)
        return self._call(function, *args)

    def _call[T](self, function: Callable[..., T], *args: Any) -> T:
        remaining = self.deadline - background.running_time()
        if remaining <= 0 or self.pool is None:
            self.timed_out = True
            raise OcrTimeout
        result = self.pool.apply_async(function, args)
        while remaining > 0:
            result.wait(max(remaining, 0.1))
            if result.ready():
                return result.get()
            # Some time is left if the child was paused.
            remaining = self.deadline - background.running_time()
        self.timed_out = True
        raise OcrTimeout


def new_pool(documents: Mapping[str, tuple[str, bytes]]) -> Pool:
    # `spawn`, not `fork`: the child must not inherit the database connections.
    return multiprocessing.get_context("spawn").Pool(
        1, initializer=start_child, initargs=(dict(documents),)
    )


class OcrProcess:
    """The worker's OCR child, kept from one batch of a file to the next (T101).

    Starting a child and loading the OCR models takes several seconds, as long as
    OCR of a few pages, so a file's batches share one child, as the whole file did
    before batching. A child only ever holds one file: a batch of another file
    starts a new one. `close` stops it; the worker calls it when it has no job."""

    def __init__(self) -> None:
        self.pool: Pool | None = None
        self.file_id: int | None = None
        # The sha256 of each document the child holds, by inner path.
        self.held: dict[str, str] = {}

    def child(
        self, file_id: int, documents: Mapping[str, tuple[str, bytes]], timeout: float
    ) -> OcrChild:
        return OcrChild(documents, timeout, process=self, file_id=file_id)

    def pool_for(
        self, file_id: int, documents: Mapping[str, tuple[str, bytes]]
    ) -> tuple[Pool, dict[str, tuple[str, bytes]]]:
        """The child for `file_id`, and the documents it doesn't hold yet. A file
        extracted again since may hold other bytes under the same path: it gets a
        new child."""
        digests = {
            inner_path: hashlib.sha256(data).hexdigest()
            for inner_path, (_, data) in documents.items()
        }
        if (
            self.pool is not None
            and self.file_id == file_id
            and all(
                self.held.get(inner_path, digest) == digest
                for inner_path, digest in digests.items()
            )
        ):
            unsent = {
                inner_path: document
                for inner_path, document in documents.items()
                if inner_path not in self.held
            }
        else:
            self.close()
            self.pool, unsent = new_pool(documents), {}
            background.add(self.pool)
            self.file_id = file_id
        self.held.update(digests)
        return self.pool, unsent

    def close(self) -> None:
        if self.pool is not None:
            background.remove(self.pool)
            self.pool.terminate()
            self.pool.join()
        self.pool, self.file_id = None, None
        self.held = {}


# The child's state: the file's documents, and the text of the images read so far by
# `(inner_path, EmbeddedPicture.key)`.
child_documents: dict[str, tuple[str, bytes]] = {}
read_pictures: dict[tuple[str, Hashable], str] = {}


def start_child(documents: Mapping[str, tuple[str, bytes]]) -> None:
    # A spawned process has no logging set up, so a picture that can't be read would
    # leave a line without its details.
    configure_logging("worker")
    open_documents(documents)


def open_documents(documents: Mapping[str, tuple[str, bytes]]) -> None:
    child_documents.clear()
    child_documents.update(documents)
    read_pictures.clear()
    document_pictures.cache_clear()
    page_pictures.cache_clear()


def add_documents(documents: Mapping[str, tuple[str, bytes]]) -> None:
    """More documents of the same file, for its next batch. Runs in the child."""
    child_documents.update(documents)


def ocr_document_pages(inner_path: str, page_nos: list[int]) -> dict[int, str]:
    """The OCR'd text of the PDF's pages `page_nos`. Runs in the child process."""
    try:
        return ocr_pdf_pages(child_documents[inner_path][1], page_nos)
    finally:
        free_memory()


def ocr_embedded_picture(inner_path: str, page_no: int, index: int) -> str:
    """The OCR'd text of the `index`-th image read on the page; `""` when it can't be
    read, so that one bad image doesn't fail the file. Runs in the child process."""
    try:
        picture = page_pictures(inner_path, page_no)[index]
        key = (inner_path, picture.key)
        if picture.key is not None and key in read_pictures:
            return read_pictures[key]
        pixels = picture.load()
        text = ocr_image(pixels) if pixels is not None else ""
    # The file is untrusted, and its images are decoded by several libraries.
    except Exception:  # noqa: BLE001
        return ""
    finally:
        free_memory()
    if picture.key is not None:
        read_pictures[key] = text
    return text


@cache
def document_pictures(inner_path: str) -> Callable[[int], list[EmbeddedPicture]]:
    """The pictures to read on a page by its number, with the document opened once."""
    kind, data = child_documents[inner_path]
    if kind == "pdf":
        return partial(pdf_page_pictures, pymupdf.open(stream=data, filetype="pdf"))
    if kind == "pptx":
        return partial(slide_pictures, open_presentation(data))
    if kind in IMAGE_EXTENSIONS:
        return partial(image_file_pictures, data)
    return partial(docx_page_pictures, read_pages(data))


@cache
def page_pictures(inner_path: str, page_no: int) -> list[EmbeddedPicture]:
    return document_pictures(inner_path)(page_no)


# Builds a page's new text from `(inner_path, page_no, stored text, image texts)`.
ImageTextComposer = Callable[[str, int, str, Sequence[str | None]], str]


def save_ocr_text(
    engine: Engine,
    job: Job,
    texts: Mapping[tuple[str, int], str | None],
    image_texts: Mapping[tuple[str, int], Sequence[str | None]] | None = None,
    compose: ImageTextComposer | None = None,
    seconds_used: float = 0.0,
) -> None:
    """Store each OCR'd page of the batch `job`, keyed by `(inner_path, page_no)`
    (`None` is stored as `PAGE_NOT_READ`), and add the text of the pages' large images
    with `compose`, in one transaction. A page OCR read before keeps its text when it
    gives none now, and a page whose text is the same isn't written.

    The same transaction marks `job` done, takes `seconds_used` off the file's
    batches still queued, and marks the file `ready`, with its fingerprint, when no
    other batch of it is queued or running. The file's row lock makes two batches
    finishing at once see each other's outcome, so exactly one of them marks the file
    `ready`.
    """
    file_id = job.file_id
    with engine.begin() as connection:
        status = connection.execute(
            select(files.c.status).where(files.c.id == file_id).with_for_update()
        ).scalar_one()
        for (inner_path, page_no), text in texts.items():
            connection.execute(
                update(file_pages)
                .where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.inner_path == inner_path,
                    file_pages.c.page_no == page_no,
                    or_(
                        ~file_pages.c.ocr,
                        file_pages.c.text != text if text else false(),
                    ),
                )
                .values(
                    text=PAGE_NOT_READ if text is None else text, ocr=text is not None
                )
            )
        if image_texts and compose is not None:
            save_image_text(connection, file_id, image_texts, compose)
        connection.execute(
            update(jobs).where(jobs.c.id == job.id).values(status="done", error=None)
        )
        others = (jobs.c.file_id == file_id, jobs.c.kind == "ocr", jobs.c.id != job.id)
        seconds_left = func.coalesce(
            jobs.c.payload["ocr_seconds_left"].as_float(), OCR_TIMEOUT_SECONDS
        )
        connection.execute(
            update(jobs)
            .where(*others, jobs.c.status == "queued")
            .values(
                payload=jobs.c.payload.op("||", return_type=JSONB)(
                    func.jsonb_build_object(
                        "ocr_seconds_left",
                        func.greatest(0, seconds_left - seconds_used),
                    )
                )
            )
        )
        pending = connection.execute(
            select(func.count())
            .select_from(jobs)
            .where(*others, jobs.c.status.in_(("queued", "running")))
        ).scalar_one()
        if pending == 0 and status in ("processing", "ready"):
            connection.execute(
                update(files)
                .where(files.c.id == file_id)
                .values(
                    status="ready", error=None, text_sha256=page_text_sha256(file_id)
                )
            )


def save_image_text(
    connection: Connection,
    file_id: int,
    image_texts: Mapping[tuple[str, int], Sequence[str | None]],
    compose: ImageTextComposer,
) -> None:
    for (inner_path, page_no), texts in image_texts.items():
        page = (
            file_pages.c.file_id == file_id,
            file_pages.c.inner_path == inner_path,
            file_pages.c.page_no == page_no,
        )
        stored = connection.execute(select(file_pages.c.text).where(*page)).scalar()
        if stored is None:
            continue
        text = compose(inner_path, page_no, stored, texts)
        if text != stored:
            connection.execute(update(file_pages).where(*page).values(text=text))
