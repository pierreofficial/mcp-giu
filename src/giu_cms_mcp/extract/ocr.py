"""OCR of scanned PDF pages and of pictures, with `rapidocr-onnxruntime` (D07).

English text only for now (P04 R14). The PP-OCRv6 models that find and read the text
are in this package (`ocr_models`), so nothing is downloaded at runtime. OCR runs in the
worker only and never touches the database, the volume or the network.
"""

from collections.abc import Sequence
from functools import cache, partial
from typing import Any, Literal

import numpy as np
import pymupdf

from giu_cms_mcp.extract.base import clean_text
from giu_cms_mcp.extract.ocr_models import MODELS_DIR, check_models

check_models()

ModelSize = Literal["tiny", "small"]

# OCR is the only text the AI gets from a scanned page, so it gets the more accurate
# models. Pictures are many more, and most come with their page's own text, so they get
# the fast ones (measured in T155).
SCANNED_PAGE_MODELS: ModelSize = "small"
PICTURE_MODELS: ModelSize = "tiny"

# The small models miss a line that is almost alone on its page; the tiny ones don't. A
# page with fewer lines than this is read with both.
FEW_LINES = 3

# A line read with less confidence than this is read again upside down.
SURE_SCORE = 0.8

# Enough for small print on a scanned A4 page (A4 is about 1654 x 2339 px at 200 DPI).
OCR_DPI = 200
# Caps the image size, and so the memory, for very large pages such as posters.
MAX_SIDE_PX = 2400


@cache
def ocr_engine(size: ModelSize) -> Any:
    """Loaded once per process and size, when first needed. Imported here so that only
    the process that runs OCR loads OpenCV and ONNX Runtime."""
    from rapidocr_onnxruntime import RapidOCR

    # ONNX Runtime starts a thread per physical core it sees. The production worker sees
    # two but may use one CPU, so the threads only compete for it.
    engine = RapidOCR(
        det_model_path=str(MODELS_DIR / f"PP-OCRv6_det_{size}.onnx"),
        rec_model_path=str(MODELS_DIR / f"PP-OCRv6_rec_{size}.onnx"),
        use_cls=False,
        intra_op_num_threads=1,
        inter_op_num_threads=1,
    )
    engine.text_rec = partial(read_lines, engine.text_rec)
    return engine


def read_lines(
    recognize: Any, images: list[Any], return_word_box: bool = False
) -> tuple[list[Any], float]:
    """Reads each line, and again upside down if the first reading is unsure, and keeps
    the surer one. RapidOCR turns every vertical line the same way, so half of them (the
    label of a chart's y axis) arrive upside down. The direction model it uses for this
    turns some upright lines over too, and those are lost (measured in T155)."""
    lines, seconds = recognize(images, return_word_box)
    unsure = [i for i, line in enumerate(lines) if line[1] < SURE_SCORE]
    if unsure:
        turned, more = recognize(
            [np.rot90(images[i], 2) for i in unsure], return_word_box
        )
        seconds += more
        for i, line in zip(unsure, turned, strict=True):
            if line[1] > lines[i][1]:
                lines[i] = line
    return lines, seconds


def ocr_pdf_pages(data: bytes, page_nos: Sequence[int]) -> dict[int, str]:
    """The OCR'd text of each page in `page_nos` (1-based), one line of text per line."""
    texts = {}
    with pymupdf.open(stream=data, filetype="pdf") as document:
        for page_no in page_nos:
            texts[page_no] = ocr_scanned_page(render_page(document[page_no - 1]))
    return texts


def ocr_scanned_page(image: np.ndarray[Any, np.dtype[np.uint8]]) -> str:
    text = ocr_image(image, SCANNED_PAGE_MODELS)
    if len(text.splitlines()) < FEW_LINES:
        text = max(text, ocr_image(image, PICTURE_MODELS), key=len)
    return text


def render_page(page: pymupdf.Page) -> np.ndarray[Any, np.dtype[np.uint8]]:
    zoom = min(OCR_DPI / 72, MAX_SIDE_PX / max(page.rect.width, page.rect.height, 1))
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False
    )
    return np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
        pixmap.height, pixmap.width, 3
    )


def ocr_image(
    image: np.ndarray[Any, np.dtype[np.uint8]], models: ModelSize = PICTURE_MODELS
) -> str:
    # `None` when no text is found; otherwise `[box, text, score]` per line, in
    # reading order.
    lines, _ = ocr_engine(models)(image)
    return clean_text("\n".join(line[1] for line in lines or []))
