"""Small synthetic files generated at test time (docs/engineering/testing.md#fixtures).

Text is fake; nothing here comes from the CMS.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import pymupdf

TEXT_POSITION = pymupdf.Point(72, 72)
IMAGE_RECT = pymupdf.Rect(72, 300, 272, 500)


@dataclass(frozen=True)
class FakePage:
    """`text` goes in the text layer, unless `scanned`: then it is only drawn inside
    an image of the page, like a scan, and the page has no text layer.
    `image` adds a small plain picture."""

    text: str = ""
    image: bool = False
    scanned: bool = False


def make_pdf(pages: Sequence[FakePage], password: str | None = None) -> bytes:
    with pymupdf.open() as document:
        for spec in pages:
            page = document.new_page()
            if spec.scanned:
                page.insert_image(page.rect, pixmap=text_image(spec.text))
            elif spec.text:
                page.insert_text(TEXT_POSITION, spec.text)
            if spec.image:
                page.insert_image(IMAGE_RECT, pixmap=plain_image())
        data: bytes
        if password is None:
            data = document.tobytes()
        else:
            data = document.tobytes(
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                user_pw=password,
                owner_pw=password,
            )
        return data


def text_image(text: str) -> pymupdf.Pixmap:
    """A rendered page holding `text`, as a picture."""
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text(TEXT_POSITION, text, fontsize=20)
        pixmap: pymupdf.Pixmap = page.get_pixmap(dpi=150)
        return pixmap


def plain_image() -> pymupdf.Pixmap:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    pixmap.clear_with(200)
    return pixmap
