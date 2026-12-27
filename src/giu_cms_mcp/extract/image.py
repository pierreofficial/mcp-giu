"""PNG and JPG files, returned as images and OCR'd for their text (D07).

An image file is one page that has images, and the worker points that page's
`image_path` at the kept original (D12), so `view_page` returns the file itself and
nothing is rendered or copied. Only the file's signature is checked here: decoding a
large image just to validate it would cost the worker far more memory than the file.

The whole image is the page's one large image (T074): the `ocr` job reads it with the
same engine, size cap (`MAX_IMAGE_PIXELS`) and 5-minute limit per file as large
embedded images, and stores its text as the page's text under `[Image text]`. An image
over the size cap is not decoded and gets no text; one not reached within the time
limit is noted in its place.
"""

from collections.abc import Sequence

from giu_cms_mcp.extract.base import ExtractError, Page, clean_text
from giu_cms_mcp.extract.embedded import (
    MAX_IMAGE_PIXELS,
    EmbeddedPicture,
    Pixels,
    inline_image_text,
    picture_pixels,
)

IMAGE_EXTENSIONS = frozenset({"png", "jpg", "jpeg"})

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"
# Start-of-frame markers, which hold the image size; C4, C8 and CC are not frames.
JPEG_FRAME_MARKERS = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
# Markers with no length field.
JPEG_STANDALONE_MARKERS = frozenset({0x01, *range(0xD0, 0xD9)})
UNREADABLE = "The file is not a readable PNG or JPG image."


def is_image(ext: str) -> bool:
    return ext.lower().lstrip(".") in IMAGE_EXTENSIONS


def extract_image(data: bytes) -> list[Page]:
    # Either signature is accepted for either extension: a renamed JPG is still an
    # image that `view_page` can return (with the type read from the bytes).
    if not data.startswith((PNG_SIGNATURE, JPEG_SIGNATURE)):
        raise ExtractError(UNREADABLE)
    return [Page(page_no=1, text="", has_images=True, large_images=1)]


def image_file_pictures(data: bytes, page_no: int) -> list[EmbeddedPicture]:
    """The image file itself as the one large picture of its only page."""
    if page_no != 1:
        return []
    return [EmbeddedPicture(key=None, decode=lambda: image_file_pixels(data))]


def image_file_pixels(data: bytes) -> Pixels | None:
    """The image's pixels for OCR, or `None` if it can't be read or its header gives
    more than `MAX_IMAGE_PIXELS`, in which case it is not decoded at all."""
    size = image_size(data)
    if size is not None and size[0] * size[1] > MAX_IMAGE_PIXELS:
        return None
    return picture_pixels(data)


def image_size(data: bytes) -> tuple[int, int] | None:
    """`(width, height)` from a PNG or JPEG header, `None` if not found."""
    if data.startswith(PNG_SIGNATURE):
        if len(data) < 24 or data[12:16] != b"IHDR":
            return None
        return int.from_bytes(data[16:20]), int.from_bytes(data[20:24])
    if not data.startswith(JPEG_SIGNATURE):
        return None
    at = 2
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            return None
        marker = data[at + 1]
        if marker == 0xFF:  # Fill byte before a marker.
            at += 1
            continue
        if marker in JPEG_STANDALONE_MARKERS:
            at += 2
            continue
        length = int.from_bytes(data[at + 2 : at + 4])
        if marker in JPEG_FRAME_MARKERS:
            if at + 9 > len(data):
                return None
            height = int.from_bytes(data[at + 5 : at + 7])
            return int.from_bytes(data[at + 7 : at + 9]), height
        at += 2 + length
    return None


def image_file_text(texts: Sequence[str | None]) -> str:
    """The page text of an image file from its OCR'd text (`None` if not read)."""
    return clean_text("\n\n".join(inline_image_text(text) for text in texts))
