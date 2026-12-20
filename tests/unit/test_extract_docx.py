"""Word text extraction on generated DOCX files."""

import zipfile
from io import BytesIO

import pytest
from generated_files import (
    FakeHeading,
    FakeImage,
    FakeSlide,
    FakeTable,
    make_docx,
    make_pptx,
    plain_image,
)

from giu_cms_mcp.extract import Page, extract_file, extractor_for
from giu_cms_mcp.extract.base import ExtractError
from giu_cms_mcp.extract.docx import (
    PAGE_CHARS,
    EmbeddedImage,
    docx_page_images,
    extract_docx,
)


def test_headings_paragraphs_and_tables_in_document_order() -> None:
    data = make_docx(
        [
            FakeHeading("Fake lab manual", level=0),
            "Read this first.",
            FakeHeading("Exercise 1"),
            "Write a fake loop.\nThen run it.",
            "",
            FakeTable([["Input", "Output"], ["1", "a | b"], ["2", "Two\nlines"]]),
            FakeHeading("Notes", level=2),
            "The end.",
        ]
    )
    assert extract_docx(data) == [
        Page(
            page_no=1,
            text=(
                "# Fake lab manual\n\n"
                "Read this first.\n\n"
                "# Exercise 1\n\n"
                "Write a fake loop.\nThen run it.\n\n"
                "| Input | Output |\n"
                "| --- | --- |\n"
                "| 1 | a \\| b |\n"
                "| 2 | Two lines |\n\n"
                "## Notes\n\n"
                "The end."
            ),
        )
    ]


def test_long_documents_are_split_between_blocks_keeping_headings_with_their_text() -> (
    None
):
    paragraph = "Fake sentence. " * 60  # about 900 characters
    data = make_docx(
        [
            FakeHeading("Part one"),
            paragraph,
            paragraph,
            paragraph,
            FakeHeading("Part two"),
            paragraph,
            paragraph,
        ]
    )
    pages = extract_docx(data)
    assert [page.page_no for page in pages] == [1, 2]
    assert pages[0].text.startswith("# Part one")
    assert pages[0].text.count("Fake sentence.") == 180
    assert pages[1].text.startswith("# Part two\n\nFake sentence.")
    assert all(len(page.text) <= PAGE_CHARS for page in pages)


def test_a_block_longer_than_a_page_stays_whole() -> None:
    long = "x" * (PAGE_CHARS + 100)
    pages = extract_docx(make_docx(["Before", long, "After"]))
    assert [page.text for page in pages] == ["Before", long, "After"]


def test_pages_with_pictures_are_flagged_and_their_pictures_returned() -> None:
    data = make_docx(
        [
            "Text only",
            "x" * PAGE_CHARS,
            FakeImage(),
            FakeTable([["Screenshot"], [""]], image=True),
        ]
    )
    pages = extract_docx(data)
    assert [(page.text, page.has_images) for page in pages] == [
        ("Text only", False),
        ("x" * PAGE_CHARS, True),
        ("| Screenshot |\n| --- |\n|  |", True),
    ]
    png = plain_image().tobytes("png")
    assert docx_page_images(data, 1) == []
    # One picture each: the same bytes are stored once in the file.
    assert docx_page_images(data, 2) == [EmbeddedImage("image/png", png)]
    assert docx_page_images(data, 3) == [EmbeddedImage("image/png", png)]


def test_a_document_with_only_a_picture_has_one_page() -> None:
    assert extract_docx(make_docx([FakeImage()])) == [
        Page(page_no=1, text="", has_images=True)
    ]
    assert extract_docx(make_docx([])) == [Page(page_no=1, text="")]


@pytest.mark.parametrize("page_no", [0, 2])
def test_images_of_a_missing_page_raise_a_safe_error(page_no: int) -> None:
    with pytest.raises(ExtractError) as excinfo:
        docx_page_images(make_docx(["Fake"]), page_no)
    assert str(excinfo.value) == "The Word file has no such page."


def damaged_document_xml() -> bytes:
    """A real document whose body XML is cut short."""
    source = zipfile.ZipFile(BytesIO(make_docx(["Fake"])))
    output = BytesIO()
    with source, zipfile.ZipFile(output, "w") as damaged:
        for item in source.infolist():
            data = source.read(item)
            if item.filename == "word/document.xml":
                data = data[: len(data) // 2]
            damaged.writestr(item, data)
    return output.getvalue()


# Password-protected Office files and old .doc files are OLE compound files.
OLE_FILE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 504


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not a docx",
        OLE_FILE,
        make_docx([])[:100],
        damaged_document_xml(),
        make_pptx([FakeSlide(title="Fake")]),
    ],
    ids=["empty", "text", "ole", "truncated", "damaged-xml", "pptx"],
)
def test_unreadable_docx_raises_a_safe_error(data: bytes) -> None:
    with pytest.raises(ExtractError) as excinfo:
        extract_docx(data)
    assert str(excinfo.value) == "The file is not a readable Word file."


@pytest.mark.parametrize("ext", ["docx", "DOCX", ".docx"])
def test_dispatch_by_extension(ext: str) -> None:
    assert extractor_for(ext) is extract_docx
    assert extract_file(ext, make_docx(["Fake"])) == [Page(1, "Fake")]
