"""Large images embedded in PDF pages, slides and Word files, and their OCR'd text
(T074, P04 R15).

An image is large when it covers at least `MIN_AREA_SHARE` of its page or slide, or is
at least `MIN_SIDE_PX` x `MIN_SIDE_PX` pixels; Word files have no fixed pages, so only
the pixel size counts there. Extraction counts the large images of each page with the
same selection the `ocr` job uses later to read them (`pdf.large_images`,
`pptx.large_pictures`, `docx.large_images`), so the job's image numbers match.

The text is stored in `file_pages.text`, after the page's own text under
`[Image text, page n]` (PDF) or `[Image text, slide n]` (PPTX), and in Word files after
the paragraph or table holding the image under `[Image text]`. Images that the 5-minute
OCR limit for the file left unread are noted in their place. `ocr` stays false: it
means that the whole page came from OCR (T031).
"""

from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pymupdf

from giu_cms_mcp.extract.base import clean_text
from giu_cms_mcp.extract.ocr import MAX_SIDE_PX

MIN_AREA_SHARE = 0.25
MIN_SIDE_PX = 300
# Not decoded at all: about 200 MB of RGBA pixels, far past any useful screenshot.
MAX_IMAGE_PIXELS = 50_000_000

# How the text of an image starts in `file_pages.text`, in every kind of file.
IMAGE_TEXT = "[Image text"
LIMIT_REACHED = "OCR reached the 5-minute limit for this file"

Pixels = np.ndarray[Any, np.dtype[np.uint8]]


@dataclass(frozen=True)
class EmbeddedPicture:
    """A large image to OCR. `load` decodes it only when it is read. Pictures with the
    same `key` (not `None`) in one document are the same image, so it is read once."""

    key: Hashable
    load: Callable[[], Pixels | None]


def is_large(width: int, height: int, area_share: float | None = None) -> bool:
    """Whether an image of `width` x `height` pixels covering `area_share` of its
    page (`None` when the format has no pages) is OCR'd."""
    if area_share is not None and area_share >= MIN_AREA_SHARE:
        return True
    return width >= MIN_SIDE_PX and height >= MIN_SIDE_PX


def is_large_on(page: pymupdf.Page, info: dict[str, Any]) -> bool:
    """`is_large` for an image of a PDF page; `info` is its `get_image_info` entry."""
    area = page.rect.width * page.rect.height
    shown = pymupdf.Rect(info["bbox"]) & page.rect
    share = 0.0 if shown.is_empty or not area else shown.get_area() / area
    return is_large(info["width"], info["height"], share)


def is_read_on(page: pymupdf.Page, info: dict[str, Any]) -> bool:
    """Whether OCR reads this image of a page with text: a large one, unless
    `pixmap_pixels` refuses it. A mask has no colours, which MuPDF reports as 0."""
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
    """The text of a page's or slide's large images under `[Image text, <label>]`;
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
