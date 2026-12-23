"""Word text extraction on generated DOCX files."""

import zipfile
from io import BytesIO

import docx
import pytest
from docx.oxml import parse_xml
from generated_files import (
    QUADRATIC,
    QUADRATIC_TEXT,
    FakeHeading,
    FakeImage,
    FakeSlide,
    FakeTable,
    make_docx,
    make_pptx,
    plain_image,
)

from giu_cms_mcp.extract import Page, extract_file, extractor_for
from giu_cms_mcp.extract.base import PAGE_CHARS, ExtractError
from giu_cms_mcp.extract.docx import (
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


# Text python-docx skips (T144) -----------------------------------------------------


def docx_text(body_xml: str) -> str:
    document = docx.Document()
    body = document.element.body
    root = parse_xml(
        "<root "
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        f"{body_xml}</root>"
    )
    for index, element in enumerate(list(root)):
        body.insert(index, element)
    output = BytesIO()
    document.save(output)
    (page,) = extract_docx(output.getvalue())
    return page.text


def p(*content: str) -> str:
    return f"<w:p>{''.join(content)}</w:p>"


def run(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def math(text: str) -> str:
    return f"<m:r><m:t>{text}</m:t></m:r>"


def table(*cells: str) -> str:
    return (
        "<w:tbl><w:tblPr/><w:tblGrid><w:gridCol/><w:gridCol/></w:tblGrid><w:tr>"
        + "".join(f"<w:tc>{cell}</w:tc>" for cell in cells)
        + "</w:tr></w:tbl>"
    )


def text_box(*content: str) -> str:
    box = f"<w:txbxContent>{p(*content)}</w:txbxContent>"
    return (
        '<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
        f"{box}</w:drawing></mc:Choice><mc:Fallback><w:pict>{box}</w:pict>"
        "</mc:Fallback></mc:AlternateContent></w:r>"
    )


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (p(run("Fake text"), text_box(run("Fake box"))), "Fake text\n\nFake box"),
        (
            p(
                run("Fake "),
                f"<w:ins>{run('new ')}</w:ins>",
                "<w:del><w:r><w:delText>old </w:delText></w:r></w:del>",
                f"<w:sdt><w:sdtPr/><w:sdtContent>{run('field')}</w:sdtContent></w:sdt>",
            ),
            "Fake new field",
        ),
        (
            f"<w:sdt><w:sdtContent>{p(run('Fake block'))}</w:sdtContent></w:sdt>",
            "Fake block",
        ),
        (
            p(run("Fake text"), text_box(run("outer"), text_box(run("inner")))),
            "Fake text\n\nouter\ninner",
        ),
        (
            p(run("Fake text"), f"<w:del>{text_box(run('deleted'))}</w:del>"),
            "Fake text",
        ),
        (p(f"<m:oMath><w:del>{math('5')}</w:del>{math('7')}</m:oMath>"), "7"),
        (p(run("Roots: "), QUADRATIC), f"Roots: {QUADRATIC_TEXT}"),
        (
            table(
                p(run("Fake cell")) + table(p(run("a")), p(run("b"))) + p(),
                p(text_box(run("Fake box"))),
            ),
            "| Fake cell a, b | Fake box |\n| --- | --- |",
        ),
    ],
)
def test_text_outside_plain_paragraphs_is_read_once(body: str, expected: str) -> None:
    assert docx_text(body) == expected
