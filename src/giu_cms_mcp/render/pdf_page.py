"""One PDF page to an image with PyMuPDF, for `view_page` and `read_file` (D07, D12).

The page is rendered at about 150 DPI, scaled down so its long side is at most about
1600 px (T037 Q2); small pages are not scaled up. The pixel count is capped, so a
damaged or oddly sized page can't make a huge image.

The images the worker draws in advance (T145) are the same, except that a page of photos
or scans is a JPEG (`page_image`): about half the size of its PNG, or less. Drawings and
text stay PNG, where thin lines and small labels are exact and the JPEG saves little.
"""

import pymupdf

TARGET_DPI = 150
MAX_LONG_SIDE = 1600
# Hard cap on the image's pixels (about 16 MB as RGB). A long side of 1600 px stays
# under it; it stops a caller's other sizes from allocating a huge image.
MAX_PIXELS = 4_000_000
# PDF user space units per inch.
POINTS_PER_INCH = 72
JPEG_QUALITY = 85
# A JPEG is used only when it is smaller than this share of the PNG.
JPEG_SHARE = 0.7


class RenderError(Exception):
    """A page that can't be rendered. The message is safe to store: it never quotes
    the file's content."""


def render_pdf_page(
    data: bytes,
    page_no: int,
    dpi: int = TARGET_DPI,
    max_long_side: int = MAX_LONG_SIDE,
) -> bytes:
    """The PNG of page `page_no` (1-based) of the PDF `data`. Only that page is
    rendered."""
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except RuntimeError:
        # PyMuPDF's errors for empty or damaged files are RuntimeErrors.
        raise RenderError("The file is not a readable PDF.") from None
    with document:
        if document.needs_pass:
            raise RenderError("The PDF is password-protected.")
        if not 1 <= page_no <= document.page_count:
            raise RenderError("The PDF has no such page.")
        pixmap = draw_page(document[page_no - 1], dpi, max_long_side)
        png: bytes = pixmap.tobytes("png")
    return png


def draw_page(
    page: pymupdf.Page, dpi: int = TARGET_DPI, max_long_side: int = MAX_LONG_SIDE
) -> pymupdf.Pixmap:
    # `rect` is the page as shown, rotation included.
    rect = page.rect
    long_side = max(rect.width, rect.height)
    if rect.is_empty or rect.is_infinite or long_side <= 0:
        raise RenderError("The page has no size.")
    zoom = min(dpi / POINTS_PER_INCH, max_long_side / long_side)
    matrix = pymupdf.Matrix(zoom, zoom)
    size = pymupdf.IRect(rect * matrix)
    if size.width * size.height > MAX_PIXELS:
        raise RenderError("The page is too large to render.")
    return page.get_pixmap(matrix=matrix, alpha=False)


def page_image(page: pymupdf.Page, dpi: int = TARGET_DPI) -> bytes:
    """The page as a PNG, or as a JPEG when that is much smaller."""
    pixmap = draw_page(page, dpi)
    png: bytes = pixmap.tobytes("png")
    jpeg: bytes = pixmap.tobytes("jpeg", jpg_quality=JPEG_QUALITY)
    return jpeg if len(jpeg) < JPEG_SHARE * len(png) else png
