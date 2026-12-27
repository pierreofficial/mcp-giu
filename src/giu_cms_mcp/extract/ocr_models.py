"""The OCR models in `models/`, checked against their SHA-256 (D07, T155).

`models/README.md` says where they come from and gives their licence. The check runs
when `extract.ocr` is imported, so a process with a missing or changed model doesn't
start. Later would be too late: RapidOCR uses its own older models when it gets no
path, and an error while a picture is read counts as a picture with no text.
"""

import hashlib
from pathlib import Path

MODELS_DIR = Path(__file__).parent / "models"

SHA256 = {
    "PP-OCRv6_det_small.onnx": (
        "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f"
    ),
    "PP-OCRv6_det_tiny.onnx": (
        "f42c0fbd294d95eac1a550e131b277dac97462c8025fa4b6c3cec1b7894bd3d5"
    ),
    "PP-OCRv6_rec_small.onnx": (
        "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884"
    ),
    "PP-OCRv6_rec_tiny.onnx": (
        "e16e242de5937ad92609223f19bc2aff3727ee40b095f996907c24749bad251b"
    ),
}


class OcrModelError(RuntimeError):
    pass


def check_models(directory: Path = MODELS_DIR) -> None:
    """Raises `OcrModelError` when a model is missing or isn't the expected file."""
    for name, expected in SHA256.items():
        try:
            digest = hashlib.sha256((directory / name).read_bytes()).hexdigest()
        except OSError as exc:
            raise OcrModelError(f"The OCR model {name} can't be read.") from exc
        if digest != expected:
            raise OcrModelError(f"The OCR model {name} has the wrong SHA-256.")
