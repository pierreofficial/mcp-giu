"""PDF text extraction and the extractor dispatch, on generated PDFs."""

import pytest
from generated_files import FakePage, make_pdf

from giu_cms_mcp.extract import (
    ExtractError,
    Page,
    UnsupportedFileType,
    extract_file,
    extractor_for,
)
from giu_cms_mcp.extract.pdf import extract_pdf


def test_text_pdf_yields_one_page_per_page_with_its_text() -> None:
    data = make_pdf([FakePage("Fake lecture one"), FakePage("Fake lecture two")])
    assert extract_pdf(data) == [
        Page(page_no=1, text="Fake lecture one"),
        Page(page_no=2, text="Fake lecture two"),
    ]


def test_pages_with_images_are_flagged() -> None:
    data = make_pdf([FakePage("Text only"), FakePage("Diagram below", image=True)])
    assert [page.has_images for page in extract_pdf(data)] == [False, True]


def test_page_with_no_text_layer_needs_ocr() -> None:
    data = make_pdf([FakePage("Typed page"), FakePage("Fake scan", scanned=True)])
    typed, scanned = extract_pdf(data)
    assert (typed.needs_ocr, scanned.needs_ocr) == (False, True)
    assert (scanned.text, scanned.has_images) == ("", True)


def test_blank_page_needs_ocr() -> None:
    # No text layer at all: OCR decides whether there is anything to read (D07).
    (page,) = extract_pdf(make_pdf([FakePage()]))
    assert (page.text, page.has_images, page.needs_ocr) == ("", False, True)


@pytest.mark.parametrize("data", [b"", b"not a pdf", b"%PDF-1.7\n%broken"])
def test_unreadable_pdf_raises_a_safe_error(data: bytes) -> None:
    with pytest.raises(ExtractError, match=r"^The file is not a readable PDF\.$"):
        extract_pdf(data)


def test_password_protected_pdf_raises_a_safe_error() -> None:
    data = make_pdf([FakePage("Secret notes")], password="fake-password")
    with pytest.raises(ExtractError) as excinfo:
        extract_pdf(data)
    assert str(excinfo.value) == "The PDF is password-protected."


@pytest.mark.parametrize("ext", ["pdf", "PDF", ".pdf"])
def test_dispatch_by_extension(ext: str) -> None:
    assert extractor_for(ext) is extract_pdf
    assert extract_file(ext, make_pdf([FakePage("Fake")])) == [Page(1, "Fake")]


def test_unsupported_extension_raises_without_quoting_it() -> None:
    with pytest.raises(UnsupportedFileType) as excinfo:
        extractor_for("fake-ext")
    assert "fake-ext" not in str(excinfo.value)
