"""OCR of PDF pages with no text layer, with `rapidocr-onnxruntime` (D07).

English text only for now (P04 R14). The models are the ones bundled in the
`rapidocr-onnxruntime` wheel, so nothing is downloaded at runtime. Runs in the worker
only and never touches the database, the volume or the network.
"""

from collections.abc import Sequence
from functools import cache
from typing import Any

import numpy as np
import pymupdf

from giu_cms_mcp.extract.base import clean_text

# Enough for small print on a scanned A4 page (A4 is about 1654 x 2339 px at 200 DPI).
OCR_DPI = 200
# Caps the image size, and so the memory, for very large pages such as posters.
MAX_SIDE_PX = 2400


@cache
def ocr_engine() -> Any:
    """Loaded once per process: loading the models takes a few seconds. Imported here
    so that only the process that runs OCR loads OpenCV and ONNX Runtime."""
    from rapidocr_onnxruntime import RapidOCR

    # ONNX Runtime starts a thread per physical core it sees. The production worker sees
    # two but may use one CPU, so the threads only compete for it.
    return RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1)


def ocr_pdf_pages(data: bytes, page_nos: Sequence[int]) -> dict[int, str]:
    """The OCR'd text of each page in `page_nos` (1-based), one line of text per line."""
    texts = {}
    with pymupdf.open(stream=data, filetype="pdf") as document:
        for page_no in page_nos:
            texts[page_no] = ocr_image(render_page(document[page_no - 1]))
    return texts


def render_page(page: pymupdf.Page) -> np.ndarray[Any, np.dtype[np.uint8]]:
    zoom = min(OCR_DPI / 72, MAX_SIDE_PX / max(page.rect.width, page.rect.height, 1))
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False
    )
    return np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
        pixmap.height, pixmap.width, 3
    )


def ocr_image(image: np.ndarray[Any, np.dtype[np.uint8]]) -> str:
    # `None` when no text is found; otherwise `[box, text, score]` per line, in
    # reading order.
    lines, _ = ocr_engine()(image)
    return clean_text("\n".join(line[1] for line in lines or []))
