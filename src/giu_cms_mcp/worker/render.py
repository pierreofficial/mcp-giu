"""The `render` job: one page's image, rendered on demand from the kept original (D12).

Queued by `store.render.request_render` when `view_page` asks for a page with no image
yet; the payload names the page (`{"inner_path": "", "page_no": 3}`). Only that page is
rendered, from the original on the volume (a PDF or PPTX inside a ZIP is read from the
kept ZIP by its `inner_path`), with no CMS request. The PNG is written to the volume and
the page's `image_path` is set. A page that already has an image is left as it is; the
worker draws the important pages in advance (`worker.visuals`, T145).

A PPTX slide is drawn from the deck converted to PDF by LibreOffice (T038). The deck is
converted once: the PDF is kept on the volume by the deck's content hash
(`converted/<sha256>.pdf`), and one conversion per deck runs at a time across workers
(a transaction advisory lock), so the other slides reuse it. When the conversion fails
or takes longer than 2 minutes, the failure is logged and kept
(`converted/<sha256>.error`, so later slides don't retry it) and the slide's embedded
pictures are drawn instead; if the slide has none, the job fails with the conversion's
error.

Rendering runs in a child process stopped after `RENDER_TIMEOUT_SECONDS`. A failure
fails the job only: the file's text stays readable, so `files.status` is not changed.
"""

import contextlib
import hashlib
import logging
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy import Engine, func, select, update

from giu_cms_mcp.render.pdf_page import RenderError, render_pdf_page
from giu_cms_mcp.render.pptx_slide import (
    CONVERT_TIMEOUT_SECONDS,
    SOFFICE,
    ConversionError,
    ConversionTimeout,
    convert_pptx_to_pdf,
    render_slide,
    render_slide_images,
)
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import Job
from giu_cms_mcp.store.render import RENDERABLE, render_type
from giu_cms_mcp.store.volume import FileStore, InvalidStorePath
from giu_cms_mcp.worker.errors import JobError
from giu_cms_mcp.worker.ocr import OcrTimeout, inner_file, run_with_timeout

RENDER_TIMEOUT_SECONDS = 60
TIMEOUT_ERROR = (
    "Rendering the page took longer than the 1-minute limit and was stopped."
)
NO_PAGE = "The page to render does not exist."
UNSUPPORTED = "Page images are not supported for this file type."

logger = logging.getLogger(__name__)


def handle_render(
    engine: Engine,
    store: FileStore,
    job: Job,
    timeout: float = RENDER_TIMEOUT_SECONDS,
    convert_timeout: float = CONVERT_TIMEOUT_SECONDS,
) -> None:
    inner_path, page_no = render_target(job.payload)
    with engine.connect() as connection:
        page = connection.execute(
            select(files.c.ext, files.c.original_path, file_pages.c.image_path)
            .join(files, files.c.id == file_pages.c.file_id)
            .where(
                file_pages.c.file_id == job.file_id,
                file_pages.c.inner_path == inner_path,
                file_pages.c.page_no == page_no,
            )
        ).one_or_none()
    if page is None:
        raise JobError(NO_PAGE)
    if page.image_path is not None:
        return
    file_type = render_type(page.ext, inner_path)
    if file_type not in RENDERABLE:
        raise JobError(UNSUPPORTED)
    try:
        data = store.read(page.original_path)
    except (FileNotFoundError, InvalidStorePath):
        raise JobError("The original file is missing from the file store.") from None
    document = inner_file(data, inner_path)
    if file_type == "pptx":
        png = slide_png(engine, store, document, page_no, timeout, convert_timeout)
    else:
        png = render_in_child(render_pdf_page, document, page_no, timeout)
    path = page_image_path(job.file_id, inner_path, page_no)
    store.write(path, png)
    with engine.begin() as connection:
        connection.execute(
            update(file_pages)
            .where(
                file_pages.c.file_id == job.file_id,
                file_pages.c.inner_path == inner_path,
                file_pages.c.page_no == page_no,
                file_pages.c.image_path.is_(None),
            )
            .values(image_path=path)
        )


def slide_png(
    engine: Engine,
    store: FileStore,
    deck: bytes,
    slide_no: int,
    timeout: float,
    convert_timeout: float,
) -> bytes:
    """Slide `slide_no` of the PPTX `deck`, from its converted PDF, or its embedded
    pictures when the deck can't be converted."""
    try:
        pdf = converted_pdf(engine, store, deck, convert_timeout)
    except ConversionError as exc:
        logger.warning("Slide conversion failed, using embedded images: %s", exc)
        try:
            return render_in_child(render_slide_images, deck, slide_no, timeout)
        except JobError as fallback:
            raise JobError(f"{exc} {fallback}") from None
    return render_in_child(render_slide, pdf, slide_no, timeout)


def converted_pdf(
    engine: Engine,
    store: FileStore,
    deck: bytes,
    timeout: float,
    soffice: Sequence[str] = SOFFICE,
    keep_timeout: bool = True,
) -> bytes:
    """The PDF of `deck`, converted once and kept on the volume. Raises
    `ConversionError` when it can't be converted, now or in an earlier job. Without
    `keep_timeout`, running out of time isn't kept as a failure of the deck: the
    background conversion (T145) gives way to other work, so it may just be slow."""
    digest = hashlib.sha256(deck).hexdigest()
    pdf_path, error_path = f"converted/{digest}.pdf", f"converted/{digest}.error"

    def cached() -> bytes | None:
        with contextlib.suppress(FileNotFoundError):
            return store.read(pdf_path)
        with contextlib.suppress(FileNotFoundError):
            raise ConversionError(store.read(error_path).decode())
        return None

    pdf = cached()
    if pdf is not None:
        return pdf
    with engine.begin() as connection:
        # A worker converting the same deck holds this until it has stored the result;
        # the others wait here, then find it on the volume.
        key = f"convert:{digest}"
        connection.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0)))
        )
        pdf = cached()
        if pdf is not None:
            return pdf
        try:
            pdf = convert_pptx_to_pdf(deck, timeout, soffice)
        except ConversionError as exc:
            if keep_timeout or not isinstance(exc, ConversionTimeout):
                store.write(error_path, str(exc).encode())
            raise
        except RenderError as exc:
            # The deck itself is unreadable: no fallback can draw it either.
            raise JobError(str(exc)) from None
        store.write(pdf_path, pdf)
    return pdf


def render_in_child(
    render: Callable[[bytes, int], bytes], data: bytes, page_no: int, timeout: float
) -> bytes:
    try:
        return run_with_timeout(render, (data, page_no), timeout)
    except OcrTimeout:
        raise JobError(TIMEOUT_ERROR) from None
    except RenderError as exc:
        raise JobError(str(exc)) from None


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
