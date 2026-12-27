"""Images embedded in PDF pages, slides and Word files, which of them OCR reads, and
their text (T074, P04 R15).

An image is large when it covers at least `MIN_AREA_SHARE` of its page or slide, or is
at least `MIN_SIDE_PX` x `MIN_SIDE_PX` pixels; Word files have no fixed pages, so only
the pixel size counts there. Large images are always read.

A smaller one is read too when it looks like content (T164): a diagram, a few lines of
code or a small table, not a logo, an icon or a bullet. It covers at least
`SMALL_AREA_SHARE` of its page, is on at most `MAX_SMALL_PAGES` pages of the file, and
its page has at most `MAX_PAGE_PICTURES` images: more are icons, or the pieces of one
image. A title or closing page shows the logo larger than the others do, so on the
file's first and last page it covers at least `COVER_AREA_SHARE`.

The choice needs the whole file, so extraction and the `ocr` job both make it with
`pictures_to_read` from the same pages. Extraction counts each page's images and the
job reads them by number, so the numbers match.

The text is stored in `file_pages.text`, after the page's own text under
`[Image text, page n]` (PDF) or `[Image text, slide n]` (PPTX), and in Word files after
the paragraph or table holding the image under `[Image text]`. Images that the 5-minute
OCR limit for the file left unread are noted in their place. `ocr` stays false: it
means that the whole page came from OCR (T031).
"""

import logging
from collections import Counter
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pymupdf

from giu_cms_mcp.extract.base import clean_text
from giu_cms_mcp.extract.ocr import MAX_SIDE_PX

MIN_AREA_SHARE = 0.25
MIN_SIDE_PX = 300
SMALL_AREA_SHARE = 0.0125
COVER_AREA_SHARE = 0.05
MAX_SMALL_PAGES = 2
MAX_PAGE_PICTURES = 20
# Not decoded at all: about 200 MB of RGBA pixels, far past any useful screenshot.
MAX_IMAGE_PIXELS = 50_000_000

# How the text of an image starts in `file_pages.text`, in every kind of file.
IMAGE_TEXT = "[Image text"
LIMIT_REACHED = "OCR reached the 5-minute limit for this file"

Pixels = np.ndarray[Any, np.dtype[np.uint8]]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmbeddedPicture:
    """An image to OCR. Pictures with the same `key` (not `None`) in one document are
    the same image, so it is read once."""

    key: Hashable
    decode: Callable[[], Pixels | None]

    def load(self) -> Pixels | None:
        """The image's pixels, or `None`, with a line in the log, if it can't be
        read."""
        try:
            pixels = self.decode()
        # The file is untrusted, and its images are decoded by several libraries.
        except Exception as exc:  # noqa: BLE001
            log_unreadable([type(exc).__name__])
            return None
        if pixels is None:
            log_unreadable(["not decoded"])
        return pixels


@dataclass(frozen=True)
class ShownPicture:
    """An image where a page shows it. `index` is its place in the page's list, `key`
    the same wherever the file shows it, and `share` the part of the page it covers, 0
    if not known."""

    index: int
    key: Hashable
    large: bool
    share: float


def log_unreadable(errors: Sequence[str]) -> None:
    """Without the errors' messages and the file's name: they could quote the file."""
    if errors:
        logger.warning(
            "pictures_not_read",
            extra={"pictures": len(errors), "error": ", ".join(sorted(set(errors)))},
        )


def candidates(pictures: list[ShownPicture]) -> list[ShownPicture]:
    """A page's pictures that can be read at all: only its large ones when it has many.
    Also keeps the list short for a file with thousands of them on every page."""
    if len(pictures) <= MAX_PAGE_PICTURES:
        return pictures
    return [picture for picture in pictures if picture.large]


def pictures_to_read(pages: Sequence[Sequence[ShownPicture]]) -> list[list[int]]:
    """The `index` of the images OCR reads on each page, from the `candidates` of all
    the file's pages."""
    shown_on = Counter(key for page in pages for key in {image.key for image in page})
    chosen = []
    for number, page in enumerate(pages):
        cover = number in (0, len(pages) - 1)
        least = COVER_AREA_SHARE if cover else SMALL_AREA_SHARE
        chosen.append(
            [
                image.index
                for image in page
                if image.large
                or (image.share >= least and shown_on[image.key] <= MAX_SMALL_PAGES)
            ]
        )
    return chosen


def is_large(width: int, height: int, area_share: float | None = None) -> bool:
    """Whether an image of `width` x `height` pixels covering `area_share` of its
    page (`None` when the format has no pages) is always OCR'd."""
    if area_share is not None and area_share >= MIN_AREA_SHARE:
        return True
    return width >= MIN_SIDE_PX and height >= MIN_SIDE_PX


def is_large_on(page: pymupdf.Page, info: dict[str, Any]) -> bool:
    """`is_large` for an image of a PDF page; `info` is its `get_image_info` entry."""
    return is_large(info["width"], info["height"], share_of(page, info))


def share_of(page: pymupdf.Page, info: dict[str, Any]) -> float:
    area = page.rect.width * page.rect.height
    shown = pymupdf.Rect(info["bbox"]) & page.rect
    return 0.0 if shown.is_empty or not area else shown.get_area() / area


def is_read_on(page: pymupdf.Page, info: dict[str, Any]) -> bool:
    """Whether OCR always reads this image of a page with text: a large one, unless
    `pixmap_pixels` refuses it. A mask has no colours, which MuPDF reports as 0. The
    smaller images OCR also reads (`pictures_to_read`) don't count here, so a page
    whose small diagram has more than its words is still named as one to look at."""
    return (
        is_large_on(page, info)
        and info["colorspace"] > 0
        and info["width"] * info["height"] <= MAX_IMAGE_PIXELS
    )


def picture_pixels(data: bytes) -> Pixels | None:
    """The RGB pixels of a picture file (PNG, JPEG, GIF, BMP, TIFF...), or `None` if it
    can't be decoded or is too large to decode."""
    try:
        pixmap = pymupdf.Pixmap(data)
    except Exception:  # noqa: BLE001
        # Formats PyMuPDF can't decode (EMF, WMF, damaged files) raise its own errors.
        return None
    return pixmap_pixels(pixmap)


def pixmap_pixels(pixmap: pymupdf.Pixmap) -> Pixels | None:
    """RGB pixels with transparency on white, no larger than `MAX_SIDE_PX` on its
    longest side. `None` for masks with no colours and images too large to read."""
    if pixmap.colorspace is None or pixmap.width * pixmap.height > MAX_IMAGE_PIXELS:
        return None
    if pixmap.colorspace.n != 3:
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pixmap)
    longest = max(pixmap.width, pixmap.height)
    if longest > MAX_SIDE_PX:
        scale = MAX_SIDE_PX / longest
        pixmap = pymupdf.Pixmap(
            pixmap,
            max(round(pixmap.width * scale), 1),
            max(round(pixmap.height * scale), 1),
            None,
        )
    samples = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
        pixmap.height, pixmap.width, pixmap.n
    )
    if not pixmap.alpha:
        return samples[:, :, :3].copy()
    alpha = samples[:, :, 3:4].astype(np.float32) / 255
    blended = samples[:, :, :3] * alpha + 255 * (1 - alpha)
    return blended.round().astype(np.uint8)


def image_section(label: str, texts: Sequence[str | None]) -> str:
    """The text of a page's or slide's images under `[Image text, <label>]`;
    `None` marks an image left unread by the time limit."""
    read = [text for text in texts if text]
    skipped = sum(1 for text in texts if text is None)
    parts = []
    if read:
        parts.append(f"{IMAGE_TEXT}, {label}]\n" + "\n\n".join(read))
    if skipped:
        images = "1 image" if skipped == 1 else f"{skipped} images"
        parts.append(f"{IMAGE_TEXT}, {label}: {images} not read, {LIMIT_REACHED}]")
    return "\n\n".join(parts)


def inline_image_text(text: str | None) -> str:
    """A Word image's text, placed where the image is."""
    if text is None:
        return f"{IMAGE_TEXT}: not read, {LIMIT_REACHED}]"
    return f"{IMAGE_TEXT}]\n{text}" if text else ""


def stored_image_text(text: str) -> str:
    """The images' text in a page's stored text: everything from the header
    `image_section` writes, or each paragraph `inline_image_text` writes."""
    paragraphs = text.split("\n\n")
    found = []
    for index, paragraph in enumerate(paragraphs):
        if paragraph.startswith(f"{IMAGE_TEXT},"):
            found += paragraphs[index:]
            break
        if paragraph.startswith(IMAGE_TEXT):
            found.append(paragraph)
    return "\n\n".join(found)


def picture_texts(section: str) -> list[str]:
    """The text of each picture in `stored_image_text`'s result, without the headers
    and the notes about images not read. OCR'd text has no empty lines, so every
    paragraph is one picture's."""
    texts = []
    for paragraph in section.split("\n\n"):
        if paragraph.startswith(IMAGE_TEXT):
            paragraph = paragraph.partition("\n")[2]
        if paragraph:
            texts.append(paragraph)
    return texts


def with_section(text: str, section: str) -> str:
    return clean_text("\n\n".join(part for part in (text, section) if part))
