"""PDF text per page with PyMuPDF (D07).

A page with no text layer (for example a scanned page) is marked `needs_ocr`; OCR runs
later in its own job (T031). On pages that do have text, large embedded images are
counted for the same job, which reads their text (T074). Pages are not rendered here:
images are rendered on demand from the kept original (D12).
"""

from functools import partial
from typing import Any

import pymupdf

from giu_cms_mcp.extract.base import ExtractError, Page, clean_text
from giu_cms_mcp.extract.embedded import (
    EmbeddedPicture,
    Pixels,
    is_large,
    pixmap_pixels,
)
from giu_cms_mcp.extract.ocr import MAX_SIDE_PX, OCR_DPI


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
        for index in range(document.page_count):
            page = document[index]
            text = clean_text(page.get_text())
            pages.append(
                Page(
                    page_no=index + 1,
                    text=text,
                    # Image XObjects and inline images both count.
                    has_images=bool(page.get_image_info()),
                    needs_ocr=not text,
                    # A page with no text layer is OCR'd whole instead (T031).
                    large_images=len(large_images(page)) if text else 0,
                )
            )
    return pages


def large_images(page: pymupdf.Page, xrefs: bool = False) -> list[dict[str, Any]]:
    """The page's large images (`get_image_info` entries) in drawing order. `xrefs`
    adds each image's `xref`, which takes longer."""
    page_area = page.rect.width * page.rect.height
    images = []
    for info in page.get_image_info(xrefs=xrefs):
        shown = pymupdf.Rect(info["bbox"]) & page.rect
        share = 0.0 if shown.is_empty or not page_area else shown.get_area() / page_area
        if is_large(info["width"], info["height"], share):
            images.append(info)
    return images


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
