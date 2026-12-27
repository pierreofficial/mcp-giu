"""OCR of generated scanned PDF pages (D07). Runs the real models."""

import importlib
import shutil
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from generated_files import FakePage, make_pdf

from giu_cms_mcp.extract import ocr
from giu_cms_mcp.extract.ocr import ModelSize, ocr_engine, ocr_image, ocr_pdf_pages
from giu_cms_mcp.extract.ocr_models import (
    MODELS_DIR,
    SHA256,
    OcrModelError,
    check_models,
)


def test_scanned_pages_return_their_text() -> None:
    data = make_pdf(
        [
            FakePage("Fake scanned exam question one", scanned=True),
            FakePage("Typed page"),
            FakePage("Second fake page: x = 42", scanned=True),
        ]
    )

    assert ocr_pdf_pages(data, [1, 3]) == {
        1: "Fake scanned exam question one",
        3: "Second fake page: x = 42",
    }


def test_blank_page_returns_no_text() -> None:
    assert ocr_pdf_pages(make_pdf([FakePage()]), [1]) == {1: ""}


@pytest.mark.parametrize("size", ["tiny", "small"])
def test_each_model_is_the_shipped_one_on_one_thread(size: ModelSize) -> None:
    # Read from the loaded models: RapidOCR ignores arguments it doesn't know, and
    # loads its own older models when it gets no path.
    engine = ocr_engine(size)
    sessions = {
        "detection": engine.text_det.infer.session,
        "direction": engine.text_cls.infer.session,
        "recognition": engine.text_rec.args[0].session.session,
    }
    options = {name: s.get_session_options() for name, s in sessions.items()}

    assert {
        name: (o.intra_op_num_threads, o.inter_op_num_threads)
        for name, o in options.items()
    } == {"detection": (1, 1), "direction": (1, 1), "recognition": (1, 1)}
    assert Path(sessions["detection"]._model_path) == (
        MODELS_DIR / f"PP-OCRv6_det_{size}.onnx"
    )
    assert Path(sessions["recognition"]._model_path) == (
        MODELS_DIR / f"PP-OCRv6_rec_{size}.onnx"
    )


def test_a_small_line_alone_on_a_page_is_read() -> None:
    # The small models find nothing here.
    data = make_pdf([FakePage("Heat flow in watts")])

    assert ocr_pdf_pages(data, [1]) == {1: "Heat flow in watts"}


@pytest.mark.parametrize("size", ["tiny", "small"])
@pytest.mark.parametrize("quarter_turns", [1, 2, 3])
def test_turned_text_is_read(size: ModelSize, quarter_turns: int) -> None:
    page = FakePage("Heat flow in watts", scanned=True)
    with pymupdf.open(stream=make_pdf([page])) as pdf:
        image = np.rot90(ocr.render_page(pdf[0]), quarter_turns).copy()

    assert "Heat flow in watts" in ocr_image(image, size)


def test_scanned_pages_and_pictures_use_their_own_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sizes: list[str] = []

    def fake_engine(size: ModelSize) -> object:
        sizes.append(size)
        return lambda image: ([[None, "Fake line", 1.0]] * 3, None)

    monkeypatch.setattr(ocr, "ocr_engine", fake_engine)
    ocr_pdf_pages(make_pdf([FakePage()]), [1])
    ocr_image(np.zeros((8, 8, 3), dtype=np.uint8))

    assert sizes == ["small", "tiny"]


def test_the_check_names_a_missing_or_changed_model(tmp_path: Path) -> None:
    for name in SHA256:
        shutil.copy(MODELS_DIR / name, tmp_path)
    check_models(tmp_path)

    model = tmp_path / "PP-OCRv6_rec_tiny.onnx"
    model.write_bytes(model.read_bytes()[:-1])
    with pytest.raises(OcrModelError, match="PP-OCRv6_rec_tiny.onnx has the wrong"):
        check_models(tmp_path)
    model.unlink()
    with pytest.raises(OcrModelError, match="PP-OCRv6_rec_tiny.onnx can't be read"):
        check_models(tmp_path)


def test_ocr_does_not_import_with_a_bad_model(monkeypatch: pytest.MonkeyPatch) -> None:
    # So the worker doesn't start. An error later, while it reads a picture, would only
    # count as a picture with no text.
    monkeypatch.setitem(SHA256, "PP-OCRv6_det_small.onnx", "0" * 64)

    with pytest.raises(OcrModelError):
        importlib.reload(ocr)
