"""PDF text per page with PyMuPDF (D07).

A page with no text layer (for example a scanned page) is marked `needs_ocr`; OCR runs
later in its own job (T031). On pages that do have text, large embedded images are
counted for the same job, which reads their text (T074). Pages are not rendered here:
images are rendered on demand from the kept original (D12).

A page holding a vector drawing (`visuals.py`) counts as having images, and one whose
formulas lost their layout (`formulas.py`) sets `has_formula`, so both point the reader
to `view_page` (T144). These hints are best effort: an error in them never loses the
page's text. The worker looks at the pictures too once it is idle, and what it finds
(`file_pages.visual`) is used instead of `has_images` (`pdf_visuals.py`, T145).

A table drawn with lines replaces its loose words as a Markdown table (`tables.py`,
T150). That is best effort too: a page keeps its plain text after an error, or once a
file has used up `TABLE_SECONDS`.
"""

import logging
import re
from dataclasses import dataclass, replace
from functools import partial
from itertools import compress
from time import perf_counter
from typing import Any

import pymupdf

from giu_cms_mcp.extract.base import ExtractError, Page, clean_text
from giu_cms_mcp.extract.embedded import (
    EmbeddedPicture,
    Pixels,
    is_large,
    is_large_on,
    pixmap_pixels,
)
from giu_cms_mcp.extract.formulas import has_fraction, has_large_symbols, has_math_font
from giu_cms_mcp.extract.ocr import MAX_SIDE_PX, OCR_DPI
from giu_cms_mcp.extract.tables import table_lines, text_with_tables
from giu_cms_mcp.extract.visuals import (
    HEAVY_CONTENT_BYTES,
    PageShapes,
    drawing_levels,
    page_shapes,
)

# `get_image_info` decodes every image, which takes seconds on a page made of thousands
# of tiny ones. A page with more images than this is crowded.
CROWDED_IMAGES = 300
# Just under `is_large`'s share, so that rounding can't hide a large image.
TINY_SHARE = 0.24
# The size of an inline image, which `get_images` doesn't list.
LARGE_INLINE_IMAGE = re.compile(rb"/(?:W|H|Width|Height)\s+(?:[3-9]\d\d|\d{4,})")
# `get_cdrawings` keeps every line and curve in memory, and a small file can draw
# millions. A page with more than `MAX_ITEMS` isn't read for drawings and formulas: it
# gets the hint. One path is built whole, so a stream's size is limited too.
MAX_ITEMS = 250_000
MAX_STREAM_BYTES = 8_000_000
# Less page content than this, without forms, can't reach `MAX_ITEMS`.
SAFE_CONTENT_BYTES = 1_000_000
# How many paths of a file are kept to find the shapes its pages repeat.
MAX_KEPT_PATHS = 250_000
# How long one file can spend on its tables, so that it can't hold up its first read.
# Far above what a real file needs: the pages after it would lose their tables.
TABLE_SECONDS = 10.0

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Hints:
    """What a page's drawings and formulas say about it."""

    # It draws too much to be read, so it gets the hint.
    draws_too_much: bool = False
    has_formula: bool = False
    # Of a page with no picture, whose drawings decide whether it gets the hint.
    shapes: PageShapes | None = None
    paths: int = 0


def extract_pdf(data: bytes) -> list[Page]:
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except RuntimeError:
        # PyMuPDF's errors for empty or damaged files are RuntimeErrors.
        raise ExtractError("The file is not a readable PDF.") from None
    with document:
        if document.needs_pass:
            raise ExtractError("The PDF is password-protected.")
        if document.page_count == 0:
            raise ExtractError("The PDF has no pages.")
        pages = []
        crowded = False
        drawn: dict[int, PageShapes] = {}
        kept_paths = 0
        # The pages whose hints failed, with the error's type.
        failed: dict[int, str] = {}
        failed_tables: dict[int, str] = {}
        table_seconds = 0.0
        for index in range(document.page_count):
            page = document[index]
            # One text page serves both reads, so the page is interpreted once.
            textpage = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
            plain = page.get_text(textpage=textpage)
            text = clean_text(plain)
            # Image XObjects and inline images both count.
            only_tiny = False
            if crowded:
                try:
                    only_tiny = has_only_tiny_images(page)
                except Exception as exc:  # noqa: BLE001
                    failed[index] = type(exc).__name__
            if only_tiny:
                has_images, large = True, 0
            else:
                images = page.get_image_info()
                has_images, large = bool(images), len(only_large(page, images))
                crowded = crowded or len(images) > CROWDED_IMAGES
            drawings = None
            hints = Hints()
            try:
                drawings = read_drawings(page)
                hints = page_hints(page, textpage, has_images, drawings)
            except Exception as exc:  # noqa: BLE001
                failed[index] = type(exc).__name__
            if drawings and text:
                started = perf_counter()
                try:
                    if table_seconds > TABLE_SECONDS:
                        raise TimeoutError
                    text = with_tables(page, textpage, plain, drawings) or text
                except Exception as exc:  # noqa: BLE001
                    failed_tables[index] = type(exc).__name__
                table_seconds += perf_counter() - started
            if hints.shapes is not None:
                drawn[index] = hints.shapes
                kept_paths += hints.paths
            pages.append(
                Page(
                    page_no=index + 1,
                    text=text,
                    has_images=has_images or hints.draws_too_much,
                    needs_ocr=not text,
                    # A page with no text layer is OCR'd whole instead (T031).
                    large_images=large if text else 0,
                    has_formula=hints.has_formula,
                )
            )
            if kept_paths > MAX_KEPT_PATHS:
                flag_drawings(pages, drawn, failed)
                drawn, kept_paths = {}, 0
    flag_drawings(pages, drawn, failed)
    log_failed("pdf_hints_failed", failed)
    log_failed("pdf_tables_failed", failed_tables)
    return pages


def log_failed(event: str, failed: dict[int, str]) -> None:
    """Once per file, without the errors' messages: they could quote the file."""
    if failed:
        logger.warning(
            event,
            extra={
                "pages": len(failed),
                "error": ", ".join(sorted(set(failed.values()))),
            },
        )


def with_tables(
    page: pymupdf.Page,
    textpage: pymupdf.TextPage,
    plain: str,
    drawings: list[dict[str, Any]],
) -> str | None:
    """The page's text with its tables as Markdown, or `None` when it has none. `plain`
    is the page's `get_text()`."""
    drawn = table_lines(drawings)
    if drawn is None:
        return None
    text = text_with_tables(
        plain,
        page.get_text("dict", textpage=textpage)["blocks"],
        page.get_text("words", textpage=textpage),
        drawn,
        (page.rect.width, page.rect.height),
    )
    return None if text is None else clean_text(text)


def page_hints(
    page: pymupdf.Page,
    textpage: pymupdf.TextPage,
    has_images: bool,
    drawings: list[dict[str, Any]] | None,
) -> Hints:
    """`drawings` is what `read_drawings` gave for the page."""
    if drawings is None:
        return Hints(draws_too_much=True)
    math = has_math_font(font[3] for font in page.get_fonts())
    if has_images and not math:
        return Hints()
    shapes = None
    if not has_images:
        shapes = read_shapes(page, drawings)
    return Hints(
        has_formula=math and has_broken_formula(page, textpage, drawings),
        shapes=shapes,
        paths=len(shapes.shapes) if shapes else 0,
    )


def flag_drawings(
    pages: list[Page], drawn: dict[int, PageShapes], failed: dict[int, str]
) -> None:
    """Set `has_images` on the pages of `drawn` that hold a drawing. An error is noted
    in `failed` for all of them."""
    try:
        found = [level != "none" for level in drawing_levels(list(drawn.values()))]
    except Exception as exc:  # noqa: BLE001
        failed |= dict.fromkeys(drawn, type(exc).__name__)
        return
    for index in compress(drawn, found):
        pages[index] = replace(pages[index], has_images=True)


def read_shapes(
    page: pymupdf.Page, drawings: list[dict[str, Any]] | None
) -> PageShapes:
    """`drawings` is what `read_drawings` gave for the page."""
    if drawings is not None and len(page.read_contents()) > HEAVY_CONTENT_BYTES:
        drawings = None
    return page_shapes(page.rect.width, page.rect.height, drawings)


def read_drawings(page: pymupdf.Page) -> list[dict[str, Any]] | None:
    """The page's `get_cdrawings()`, or `None` when it draws too much to keep."""
    content = len(page.read_contents())
    forms = [
        len(page.parent.xref_stream(xref) or b"") for xref, *_ in page.get_xobjects()
    ]
    if max(content, *forms, 0) > MAX_STREAM_BYTES:
        return None
    if not forms and content < SAFE_CONTENT_BYTES:
        drawings: list[dict[str, Any]] = page.get_cdrawings()
        return drawings
    kept: list[dict[str, Any]] = []
    items = 0

    def keep(path: dict[str, Any]) -> bool:
        nonlocal items
        items += len(path["items"])
        if items > MAX_ITEMS:
            kept.clear()
        # As `get_cdrawings` does without a callback: a fill and its outline are one.
        elif (
            kept
            and (kept[-1]["type"], path["type"]) == ("f", "s")
            and kept[-1]["items"] == path["items"]
        ):
            kept[-1] = path | kept[-1] | {"type": "fs"}
        else:
            kept.append(path)
        return True

    page.get_cdrawings(callback=keep)
    return None if items > MAX_ITEMS else kept


def has_only_tiny_images(page: pymupdf.Page) -> bool:
    """Whether the page is crowded with images and none is large, without decoding
    them. False when it isn't sure. Only tried once a file has had a crowded page, so
    that ordinary files don't pay for it."""
    if any(
        is_large(width, height)
        for _, _, width, height, *_ in page.get_images(full=True)
    ):
        return False
    forms = (page.parent.xref_stream(xref) for xref, *_ in page.get_xobjects())
    if any(LARGE_INLINE_IMAGE.search(part) for part in (page.read_contents(), *forms)):
        return False
    boxes = [box for kind, box, *_ in page.get_bboxlog() if kind == "fill-image"]
    most = TINY_SHARE * page.rect.width * page.rect.height
    return len(boxes) > CROWDED_IMAGES and all(
        (x1 - x0) * (y1 - y0) < most for x0, y0, x1, y1 in boxes
    )


def has_broken_formula(
    page: pymupdf.Page, textpage: pymupdf.TextPage, drawings: list[dict[str, Any]]
) -> bool:
    """`drawings` is the page's `get_cdrawings()`."""
    lines = [
        line
        for block in page.get_text("dict", textpage=textpage)["blocks"]
        for line in block.get("lines", ())
    ]
    return has_large_symbols(lines) or has_fraction(lines, drawings)


def large_images(page: pymupdf.Page, xrefs: bool = False) -> list[dict[str, Any]]:
    """The page's large images (`get_image_info` entries) in drawing order. `xrefs`
    adds each image's `xref`, which takes longer."""
    return only_large(page, page.get_image_info(xrefs=xrefs))


def only_large(
    page: pymupdf.Page, images: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    return [info for info in images if is_large_on(page, info)]


def pdf_page_pictures(
    document: pymupdf.Document, page_no: int
) -> list[EmbeddedPicture]:
    """The large images of page `page_no` (1-based), as `large_images` lists them."""
    page = document[page_no - 1]
    pictures = []
    for info in large_images(page, xrefs=True):
        xref = info.get("xref", 0)
        if xref:
            pictures.append(
                EmbeddedPicture(("xref", xref), partial(xref_pixels, document, xref))
            )
        else:
            # Inline images have no xref: the area they cover is rendered instead.
            bbox = pymupdf.Rect(info["bbox"]) & page.rect
            pictures.append(
                EmbeddedPicture(None, partial(area_pixels, page, bbox, info["width"]))
            )
    return pictures


def xref_pixels(document: pymupdf.Document, xref: int) -> Pixels | None:
    # The image itself, not the page around it, so text drawn over it is not read
    # twice.
    pixmap = pymupdf.Pixmap(document, xref)
    smask = document.extract_image(xref).get("smask", 0)
    if smask:
        pixmap = pymupdf.Pixmap(pixmap, pymupdf.Pixmap(document, smask))
    return pixmap_pixels(pixmap)


def area_pixels(page: pymupdf.Page, bbox: pymupdf.Rect, width_px: int) -> Pixels | None:
    if bbox.is_empty:
        return None
    zoom = max(OCR_DPI / 72, width_px / bbox.width)
    zoom = min(zoom, MAX_SIDE_PX / max(bbox.width, bbox.height))
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(zoom, zoom),
        clip=bbox,
        colorspace=pymupdf.csRGB,
        alpha=False,
    )
    return pixmap_pixels(pixmap)
