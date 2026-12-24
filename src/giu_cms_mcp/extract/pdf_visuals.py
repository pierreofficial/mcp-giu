"""The level of every page of a PDF, a little at a time (T145).

`pdf_levels` needs seconds for a long book, so it is a generator: the worker takes a few
steps, serves whatever students are waiting for, and comes back. It is best effort. A
page that can't be read is `maybe`, so `read_file` lists it and nothing is lost.
"""

from collections.abc import Iterator

import pymupdf

from giu_cms_mcp.extract.embedded import is_read_on
from giu_cms_mcp.extract.pdf import (
    CROWDED_IMAGES,
    MAX_KEPT_PATHS,
    has_only_tiny_images,
    read_drawings,
    read_shapes,
)
from giu_cms_mcp.extract.visuals import (
    IsRead,
    Level,
    PageShapes,
    Picture,
    drawing_levels,
    page_level,
    page_pictures,
    repeated_keys,
)

type Measured = dict[int, tuple[PageShapes, list[Picture]]]


def pdf_levels(
    document: pymupdf.Document,
    is_read: IsRead = is_read_on,
    word_page_area: float | None = None,
) -> Iterator[tuple[int, Level] | None]:
    """`(page number, level)` for each page, and `None` after each page that was only
    measured: what the file repeats is known once all its pages are. A file that draws
    a lot is decided in parts, so that its shapes never fill the memory.

    `is_read` says which pictures OCR reads, for a document made from another format.
    `word_page_area` is the size of a normal page when each page holds only the
    pictures of a Word page, however many."""
    measured: Measured = {}
    crowded = False
    kept = 0
    for index in range(document.page_count):
        try:
            page = document[index]
            shapes = read_shapes(page, read_drawings(page))
            pictures: list[Picture] = []
            if not (crowded and has_only_tiny_images(page)):
                pictures = page_pictures(page, is_read, word_page_area)
                crowded = crowded or len(pictures) > CROWDED_IMAGES
        except Exception:  # noqa: BLE001
            yield index + 1, "maybe"
            continue
        measured[index] = shapes, pictures
        kept += len(shapes.shapes) + len(pictures)
        yield None
        if kept > MAX_KEPT_PATHS:
            yield from decide(document, measured, word_page_area is not None)
            measured, kept = {}, 0
    yield from decide(document, measured, word_page_area is not None)


def decide(
    document: pymupdf.Document, measured: Measured, only_pictures: bool
) -> Iterator[tuple[int, Level]]:
    try:
        levels = drawing_levels([shapes for shapes, _ in measured.values()])
    except Exception:  # noqa: BLE001
        levels = ["maybe"] * len(measured)
    repeated = repeated_keys([{p.key for p in found} for _, found in measured.values()])
    for (index, (_, pictures)), drawn in zip(measured.items(), levels, strict=True):
        try:
            page = document[index]
            level = page_level(page, drawn, pictures, repeated, only_pictures)
        except Exception:  # noqa: BLE001
            level = "maybe"
        yield index + 1, level
