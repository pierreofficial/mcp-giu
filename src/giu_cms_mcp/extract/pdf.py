"""PDF text per page with PyMuPDF (D07).

A page with no text layer (for example a scanned page) is marked `needs_ocr`; OCR runs
later in its own job (T031). Pages are not rendered here: images are rendered on demand
from the kept original (D12).
"""

import pymupdf

from giu_cms_mcp.extract.base import ExtractError, Page, clean_text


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
                )
            )
    return pages
