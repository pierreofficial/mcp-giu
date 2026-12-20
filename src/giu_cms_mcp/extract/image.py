"""PNG and JPG files, returned as images (D07).

An image has no text (D07: images are not OCR'd). It is one page that has images, and
the worker points that page's `image_path` at the kept original (D12), so `view_page`
returns the file itself and nothing is rendered or copied. Only the file's signature
is checked here: decoding a large image just to validate it would cost the worker far
more memory than the file.
"""

from giu_cms_mcp.extract.base import ExtractError, Page

IMAGE_EXTENSIONS = frozenset({"png", "jpg", "jpeg"})

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"
UNREADABLE = "The file is not a readable PNG or JPG image."


def is_image(ext: str) -> bool:
    return ext.lower().lstrip(".") in IMAGE_EXTENSIONS


def extract_image(data: bytes) -> list[Page]:
    # Either signature is accepted for either extension: a renamed JPG is still an
    # image that `view_page` can return (with the type read from the bytes).
    if not data.startswith((PNG_SIGNATURE, JPEG_SIGNATURE)):
        raise ExtractError(UNREADABLE)
    return [Page(page_no=1, text="", has_images=True)]
