"""The child process that looks at and draws the pages of one document (T145).

The document is a file a student opened, so it is read here and never in the worker
itself: a page that hangs or crashes MuPDF costs that page only. The worker sends the
document once and then asks for small pieces of work. `PageChild.call` is a generator,
so the worker can serve a waiting job between two looks at the result.

The child runs at the lowest CPU priority: a student's new file is read at full speed
while it finishes the page it is on. The render lane's children (`worker.render`, T149)
draw for a waiting student, so they keep the normal priority.
"""

import math
import multiprocessing
import os
import time
from collections.abc import Callable, Generator, Iterator, Sequence
from multiprocessing.pool import Pool
from typing import Any

import pymupdf

from giu_cms_mcp.extract import ExtractError
from giu_cms_mcp.extract.docx import EmbeddedImage, page_images, read_pages
from giu_cms_mcp.extract.embedded import is_large, is_read_on
from giu_cms_mcp.extract.pdf_visuals import pdf_levels
from giu_cms_mcp.extract.pptx import PicturesRead
from giu_cms_mcp.extract.visuals import Level
from giu_cms_mcp.render.pdf_page import open_pdf, page_image, pdf_page
from giu_cms_mcp.worker.background import background, child_ids

LOWEST_PRIORITY = 19
# How long `call` waits for a result before it lets the worker look for a job.
WAIT_SECONDS = 0.25
# Longest wait for one piece of work; most take a fraction of a second.
CALL_SECONDS = 60.0
# How long the child looks at pages in one call.
CHOOSE_SLICE_SECONDS = 0.5

A4_WIDTH, A4_HEIGHT = 595.0, 842.0
PICTURE_MARGIN = 20.0
PIXELS_PER_POINT = 96 / 72


class ChildTimeout(Exception):
    """The child took too long, or died."""


class PageChild:
    """The child, started by `start` or its first call. Use it for one document only.
    A child that isn't `waited_for` runs at the lowest priority, and is paused while a
    page is drawn that a student waits for (`worker.background`)."""

    def __init__(
        self, call_seconds: float = CALL_SECONDS, *, waited_for: bool = False
    ) -> None:
        self._call_seconds = call_seconds
        self._waited_for = waited_for
        self._pool: Pool | None = None

    def start(self) -> Pool:
        if self._pool is None:
            # `spawn`, not `fork`: the child must not inherit database connections.
            self._pool = multiprocessing.get_context("spawn").Pool(
                1, initializer=get_ready if self._waited_for else lower_priority
            )
            if not self._waited_for:
                background.add(self._pool)
        return self._pool

    def call[T](
        self, function: Callable[..., T], *args: Any
    ) -> Generator[None, None, T]:
        """`function(*args)` in the child. Yields while it waits, and raises what the
        function raised, or `ChildTimeout`, which also stops the child."""
        pool = self.start()
        clock = time.monotonic if self._waited_for else background.running_time
        started = child_ids(pool)
        result = pool.apply_async(function, args)
        deadline = clock() + self._call_seconds
        while True:
            result.wait(WAIT_SECONDS)
            if result.ready():
                return result.get()
            # A child that crashed is replaced, and its answer never comes.
            if clock() > deadline or child_ids(pool) != started:
                self.close()
                raise ChildTimeout("The page took too long.")
            yield

    def close(self) -> None:
        if self._pool is not None:
            background.remove(self._pool)
            self._pool.terminate()
            self._pool.join()
            self._pool = None


# In the child -------------------------------------------------------------------

_document: pymupdf.Document | None = None
_levels: Iterator[tuple[int, Level] | None] = iter(())


def lower_priority() -> None:
    # Not on Windows, which only development uses.
    if hasattr(os, "nice"):
        os.nice(LOWEST_PRIORITY)


def get_ready() -> None:
    """Nothing to do: finding this function has imported everything drawing needs."""


def load_pages(data: bytes) -> None:
    """A PDF whose pages are only drawn."""
    global _document
    _document = open_pdf(data)


def load_pdf(data: bytes) -> None:
    global _document, _levels
    _document = pymupdf.open(stream=data, filetype="pdf")
    _levels = pdf_levels(_document)


def load_slides(data: bytes, slides: Sequence[PicturesRead]) -> None:
    """A deck converted to PDF. `slides` has the pictures OCR reads on each slide; the
    converted ones can have other sizes, so they only decide when the deck can't."""
    global _document, _levels

    def is_read(page: pymupdf.Page, info: dict[str, Any]) -> bool:
        known = slides[page.number]
        return is_read_on(page, info) if known == "some" else known == "all"

    _document = pymupdf.open(stream=data, filetype="pdf")
    _levels = pdf_levels(_document, is_read)


def load_docx(data: bytes) -> list[int]:
    """A document with the pictures of each Word page on one page. Word files have no
    fixed pages, so their pictures are shown without the text around them. Returns the
    pages with a picture that can't be drawn (EMF, WMF or damaged)."""
    global _document, _levels
    document = pymupdf.open()
    incomplete = []
    for number, blocks in enumerate(read_pages(data), start=1):
        images = page_images(blocks)
        if add_picture_page(document, images) < len(images):
            incomplete.append(number)
    _document = document
    _levels = pdf_levels(document, is_read_in_word, A4_WIDTH * A4_HEIGHT)
    return incomplete


def is_read_in_word(_page: pymupdf.Page, info: dict[str, Any]) -> bool:
    return is_large(info["width"], info["height"])


def add_picture_page(document: pymupdf.Document, images: list[EmbeddedImage]) -> int:
    """Adds a page with the pictures in rows, each at most as wide as a normal page, so
    that many pictures stay readable when the page is scaled down to one image. Returns
    how many it holds."""
    pictures = []
    for image in images:
        try:
            pixmap = pymupdf.Pixmap(image.data)
        except Exception:  # noqa: BLE001, S112
            continue
        if pixmap.width and pixmap.height:
            pictures.append((pixmap.width, pixmap.height, image.data))
    columns = max(1, round(math.sqrt(len(pictures))))
    column = A4_WIDTH - 2 * PICTURE_MARGIN
    placed = []
    top = bottom = PICTURE_MARGIN
    for number, (width, height, data) in enumerate(pictures):
        if number % columns == 0:
            top = bottom
        left = PICTURE_MARGIN + number % columns * (column + PICTURE_MARGIN)
        shown = min(width / PIXELS_PER_POINT, column)
        end = top + height * shown / width
        placed.append((pymupdf.Rect(left, top, left + shown, end), data))
        bottom = max(bottom, end + PICTURE_MARGIN)
    page = document.new_page(
        width=PICTURE_MARGIN + columns * (column + PICTURE_MARGIN),
        height=max(bottom, A4_HEIGHT),
    )
    for rect, data in placed:
        page.insert_image(rect, stream=data)
    return len(placed)


def choose(seconds: float = CHOOSE_SLICE_SECONDS) -> tuple[dict[int, Level], bool]:
    """The levels found in the next `seconds`, by page number, and whether there may
    be more."""
    found: dict[int, Level] = {}
    deadline = time.monotonic() + seconds
    try:
        for decided in _levels:
            if decided is not None:
                found[decided[0]] = decided[1]
            if time.monotonic() > deadline:
                return found, True
    finally:
        free_memory()
    return found, False


def draw(page_no: int, dpi: int) -> bytes:
    if _document is None:
        # The child died and its pool started a new one.
        raise ExtractError("The document is not loaded.")
    try:
        return page_image(pdf_page(_document, page_no), dpi)
    finally:
        free_memory()


def free_memory() -> None:
    # MuPDF keeps up to 256 MB of decoded pictures and fonts, for pages we don't
    # come back to.
    pymupdf.TOOLS.store_shrink(100)
