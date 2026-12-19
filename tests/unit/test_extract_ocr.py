"""OCR of generated scanned PDF pages (D07). Runs the bundled English models."""

from generated_files import FakePage, make_pdf

from giu_cms_mcp.extract.ocr import ocr_pdf_pages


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
