"""PDF text per page with PyMuPDF (D07).

A page with no text layer (for example a scanned page) is marked `needs_ocr`; OCR runs
later in its own job (T031). On pages that do have text, large embedded images are
counted for the same job, which reads their text (T074). Pages are not rendered here:
images are rendered on demand from the kept original (D12).

A page holding a vector drawing (`drawings.py`) counts as having images, and one whose
formulas lost their layout (`formulas.py`) sets `has_formula`, so both point the reader
to `view_page` (T144).
"""

import re
from dataclasses import replace
from functools import partial
from typing import Any

import pymupdf

from giu_cms_mcp.extract.base import ExtractError, Page, clean_text
from giu_cms_mcp.extract.drawings import PageShapes, drawing_pages, page_shapes
from giu_cms_mcp.extract.embedded import (
    EmbeddedPicture,
    Pixels,
    is_large,
    pixmap_pixels,
)
from giu_cms_mcp.extract.formulas import has_fraction, has_large_symbols, has_math_font
from giu_cms_mcp.extract.ocr import MAX_SIDE_PX, OCR_DPI

# `get_image_info` decodes every image, which takes seconds on a page made of thousands
# of tiny ones. A page with more images than this is crowded.
CROWDED_IMAGES = 300
# Just under `is_large`'s share, so that rounding can't hide a large image.
TINY_SHARE = 0.24
# The size of an inline image, which `get_images` doesn't list.
LARGE_INLINE_IMAGE = re.compile(rb"/(?:W|H|Width|Height)\s+(?:[3-9]\d\d|\d{4,})")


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
        # Pages with no picture, whose drawings decide whether they get the hint.
        drawn: dict[int, PageShapes] = {}
        for index in range(document.page_count):
            page = document[index]
            # One text page serves both reads, so the page is interpreted once.
            textpage = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
            text = clean_text(page.get_text(textpage=textpage))
            # Image XObjects and inline images both count.
            if crowded and has_only_tiny_images(page):
                has_images, large = True, 0
            else:
                images = page.get_image_info()
                has_images, large = bool(images), len(only_large(page, images))
                crowded = crowded or len(images) > CROWDED_IMAGES
            drawings = None
            if not has_images:
                drawings = page.get_cdrawings()
                area = page.rect.width * page.rect.height
                drawn[index] = page_shapes(area, drawings)
            pages.append(
                Page(
                    page_no=index + 1,
                    text=text,
                    has_images=has_images,
                    needs_ocr=not text,
                    # A page with no text layer is OCR'd whole instead (T031).
                    large_images=large if text else 0,
                    has_formula=has_broken_formula(page, textpage, drawings),
                )
            )
    for index, found in zip(drawn, drawing_pages(list(drawn.values())), strict=True):
        if found:
            pages[index] = replace(pages[index], has_images=True)
    return pages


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
    page: pymupdf.Page,
    textpage: pymupdf.TextPage,
    drawings: list[dict[str, Any]] | None,
) -> bool:
    """`drawings` is the page's `get_cdrawings()` when it was already read."""
    if not has_math_font(font[3] for font in page.get_fonts()):
        return False
    lines = [
        line
        for block in page.get_text("dict", textpage=textpage)["blocks"]
        for line in block.get("lines", ())
    ]
    return has_large_symbols(lines) or has_fraction(
        lines, page.get_cdrawings() if drawings is None else drawings
    )


def large_images(page: pymupdf.Page, xrefs: bool = False) -> list[dict[str, Any]]:
    """The page's large images (`get_image_info` entries) in drawing order. `xrefs`
    adds each image's `xref`, which takes longer."""
    return only_large(page, page.get_image_info(xrefs=xrefs))


def only_large(
    page: pymupdf.Page, images: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    page_area = page.rect.width * page.rect.height
    large = []
    for info in images:
        shown = pymupdf.Rect(info["bbox"]) & page.rect
        share = 0.0 if shown.is_empty or not page_area else shown.get_area() / page_area
        if is_large(info["width"], info["height"], share):
            large.append(info)
    return large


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
