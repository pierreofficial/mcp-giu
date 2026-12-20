"""One PDF page to PNG with PyMuPDF, for `view_page` (D07, D12).

The page is rendered at about 150 DPI, scaled down so its long side is at most about
1600 px (T037 Q2); small pages are not scaled up. The pixel count is capped, so a
damaged or oddly sized page can't make a huge image.
"""

import pymupdf

TARGET_DPI = 150
MAX_LONG_SIDE = 1600
# Hard cap on the image's pixels (about 16 MB as RGB). A long side of 1600 px stays
# under it; it stops a caller's other sizes from allocating a huge image.
MAX_PIXELS = 4_000_000
# PDF user space units per inch.
POINTS_PER_INCH = 72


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
        page = document[page_no - 1]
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
        pixmap = page.get_pixmap(matrix=matrix, alpha=False)
        png: bytes = pixmap.tobytes("png")
    return png
