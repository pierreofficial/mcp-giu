"""OCR of generated scanned PDF pages (D07). Runs the bundled English models."""

from generated_files import FakePage, make_pdf

from giu_cms_mcp.extract.ocr import ocr_engine, ocr_pdf_pages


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


def test_each_model_runs_on_one_thread() -> None:
    # Read from the loaded models: RapidOCR ignores arguments it doesn't know.
    engine = ocr_engine()
    sessions = {
        "detection": engine.text_det.infer.session,
        "direction": engine.text_cls.infer.session,
        "recognition": engine.text_rec.session.session,
    }
    options = {name: s.get_session_options() for name, s in sessions.items()}

    assert {
        name: (o.intra_op_num_threads, o.inter_op_num_threads)
        for name, o in options.items()
    } == {"detection": (1, 1), "direction": (1, 1), "recognition": (1, 1)}
