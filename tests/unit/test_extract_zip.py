"""ZIP archives: generated archives with supported, unsupported and hostile entries."""

import stat
import zipfile
from collections.abc import Sequence
from io import BytesIO

import pytest
from generated_files import FakeHeading, FakePage, make_docx, make_pdf, plain_image

from giu_cms_mcp.extract import Page, extract_file
from giu_cms_mcp.extract.base import PAGE_CHARS, ExtractError
from giu_cms_mcp.extract.zip import (
    DAMAGED_MEMBER,
    MAX_ENTRIES,
    MISSING_MEMBER,
    TOO_MANY_ENTRIES,
    UNREADABLE,
    read_member,
    read_zip,
)

Entry = tuple[str | zipfile.ZipInfo, bytes]

LISTING_HEADER = "| Path | Size | Pages | Status |\n| --- | --- | --- | --- |"


def make_zip(entries: Sequence[Entry]) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return buffer.getvalue()


def mark_encrypted(data: bytes, name: bytes) -> bytes:
    """`data` with the encrypted flag set on the entry `name`, in its local and its
    central directory headers (`zipfile` can't write encrypted entries)."""
    patched = bytearray(data)
    for signature, flag_offset, name_offset in (
        (b"PK\x03\x04", 6, 30),
        (b"PK\x01\x02", 8, 46),
    ):
        index = patched.find(signature)
        while index != -1:
            if patched[index + name_offset :].startswith(name):
                patched[index + flag_offset] |= 0x1
            index = patched.find(signature, index + 1)
    return bytes(patched)


def listing(*rows: str, files: int) -> str:
    plural = "" if files == 1 else "s"
    return f"# ZIP listing: {files} file{plural}\n\n{LISTING_HEADER}\n" + "\n".join(
        rows
    )


def test_listing_and_each_inner_file_by_its_own_type() -> None:
    pdf = make_pdf([FakePage("Fake lecture one"), FakePage("Fake lecture two")])
    docx = make_docx([FakeHeading("Fake lab"), "Do this."])
    data = make_zip(
        [
            ("lab5/manual.pdf", pdf),
            ("lab5/spec.docx", docx),
            ("lab5/Main.java", b"class Main {}\n"),
            ("lab5/", b""),
            ("lab5/data.bin", b"\x00\x01"),
        ]
    )

    pages = extract_file("zip", data)

    assert pages == [
        Page(
            1,
            listing(
                f"| lab5/manual.pdf | {len(pdf) / 1024:.1f} KB | 2 | read |",
                f"| lab5/spec.docx | {len(docx) / 1024:.1f} KB | 1 | read |",
                "| lab5/Main.java | 14 B | 1 | read |",
                "| lab5/data.bin | 2 B |  | unsupported file type |",
                files=4,
            ),
        ),
        Page(1, "Fake lecture one", inner_path="lab5/manual.pdf"),
        Page(2, "Fake lecture two", inner_path="lab5/manual.pdf"),
        Page(1, "# Fake lab\n\nDo this.", inner_path="lab5/spec.docx"),
        Page(1, "class Main {}", inner_path="lab5/Main.java"),
    ]
    assert read_member(data, "lab5/spec.docx") == docx


def test_inner_images_are_returned_with_their_bytes() -> None:
    png = plain_image().tobytes("png")

    contents = read_zip(make_zip([("figures/plot.png", png)]))

    assert contents.pages[1:] == [
        Page(1, "", has_images=True, inner_path="figures/plot.png", large_images=1)
    ]
    assert contents.images == {"figures/plot.png": png}


@pytest.mark.parametrize(
    "name",
    [
        "../escape.txt",
        "lab/../../escape.txt",
        "/etc/escape.txt",
        "C:/Windows/escape.txt",
        "C:escape.txt",
        "..\\escape.txt",
        "lab\\..\\..\\escape.txt",
        "\\\\server\\share\\escape.txt",
        "lab/new\nline.txt",
    ],
)
def test_path_traversal_entries_are_rejected(name: str) -> None:
    data = make_zip([(name, b"Fake escape"), ("lab/ok.txt", b"Fake text")])

    pages = read_zip(data).pages

    assert (
        pages[0].text.splitlines()[4].endswith(" | 11 B |  | not read: unsafe path |")
    )
    assert [(page.inner_path, page.text) for page in pages[1:]] == [
        ("lab/ok.txt", "Fake text")
    ]
    with pytest.raises(ExtractError, match=MISSING_MEMBER):
        read_member(data, name)


def test_backslashes_are_read_as_folders_and_dot_parts_are_dropped() -> None:
    data = make_zip([("lab\\src\\Main.java", b"class Main {}"), ("./a//b.txt", b"B")])

    pages = read_zip(data).pages

    assert [page.inner_path for page in pages[1:]] == ["lab/src/Main.java", "a/b.txt"]
    assert read_member(data, "lab/src/Main.java") == b"class Main {}"


def test_symbolic_links_are_listed_but_not_read() -> None:
    link = zipfile.ZipInfo("lab/passwd.txt")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16

    pages = read_zip(make_zip([(link, b"/etc/passwd")])).pages

    assert pages == [
        Page(
            1,
            listing("| lab/passwd.txt | 11 B |  | not read: symbolic link |", files=1),
        )
    ]


def test_encrypted_nested_and_duplicate_entries_are_listed_but_not_read() -> None:
    data = make_zip(
        [
            ("secret.txt", b"Fake"),
            ("starter.zip", make_zip([("inner.txt", b"Fake")])),
            ("notes.txt", b"First"),
            ("./notes.txt", b"Second"),
            ("__MACOSX/._notes.txt", b"\x00\x05\x16\x07"),
        ]
    )

    pages = read_zip(mark_encrypted(data, b"secret.txt")).pages

    rows = pages[0].text.splitlines()[4:]
    assert rows[0] == "| secret.txt | 4 B |  | not read: encrypted |"
    assert rows[1].startswith("| starter.zip |")
    assert rows[1].endswith("|  | not read: ZIP inside a ZIP, not opened |")
    assert rows[2:] == [
        "| notes.txt | 5 B | 1 | read |",
        "| notes.txt | 6 B |  | not read: duplicate path |",
    ]
    assert [(page.inner_path, page.text) for page in pages[1:]] == [
        ("notes.txt", "First")
    ]


def test_names_without_the_utf8_flag_are_decoded() -> None:
    # `zipfile` sets the UTF-8 flag for non-ASCII names, so the names are patched in.
    data = make_zip([("cafe_.txt", b"UTF-8 name"), ("legacy_.txt", b"cp437 name")])
    data = data.replace(b"cafe_", "café".encode()).replace(b"legacy_", b"legacy\xe9")

    pages = read_zip(data).pages

    assert [(page.inner_path, page.text) for page in pages[1:]] == [
        ("café.txt", "UTF-8 name"),
        ("legacyΘ.txt", "cp437 name"),
    ]
    assert read_member(data, "café.txt") == b"UTF-8 name"


def test_entries_compressed_too_much_are_not_read() -> None:
    pages = read_zip(make_zip([("zeros.txt", b"0" * (2 * 1024 * 1024))])).pages

    assert pages == [
        Page(
            1,
            listing(
                "| zeros.txt | 2.0 MB |  | not read: compressed too much to be safe |",
                files=1,
            ),
        )
    ]


def test_archive_larger_than_the_limit_unpacked_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("giu_cms_mcp.extract.zip.MAX_FILE_BYTES", 1500)
    data = make_zip([("a.txt", b"a" * 1000), ("b.txt", b"b" * 1000)])

    with pytest.raises(ExtractError, match="larger than 100 MB unpacked"):
        read_zip(data)


def test_archive_with_too_many_entries_is_refused() -> None:
    data = make_zip([(f"{number}.txt", b"") for number in range(MAX_ENTRIES + 1)])

    with pytest.raises(ExtractError, match=TOO_MANY_ENTRIES):
        read_zip(data)


def test_damaged_entry_is_listed_as_unreadable() -> None:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("broken.txt", b"Fake original text")
        archive.writestr("ok.txt", b"Fine")
    data = buffer.getvalue().replace(b"Fake original text", b"Fake changed! text")

    pages = read_zip(data).pages

    assert pages[0].text.splitlines()[4:] == [
        f"| broken.txt | 18 B |  | unreadable: {DAMAGED_MEMBER} |",
        "| ok.txt | 4 B | 1 | read |",
    ]
    with pytest.raises(ExtractError, match=DAMAGED_MEMBER):
        read_member(data, "broken.txt")


def test_inner_file_that_fails_extraction_is_listed_as_unreadable() -> None:
    pages = read_zip(make_zip([("slides.pdf", b"not a pdf")])).pages

    assert pages[1:] == []
    assert (
        pages[0].text.splitlines()[4].startswith("| slides.pdf | 9 B |  | unreadable: ")
    )


def test_long_listing_is_split_into_pages() -> None:
    entries = [(f"src/module_{number:04}.py", b"x = 1") for number in range(200)]

    pages = read_zip(make_zip(entries)).pages
    listing_pages = [page for page in pages if page.inner_path == ""]

    assert len(listing_pages) > 1
    assert [page.page_no for page in listing_pages] == list(
        range(1, len(listing_pages) + 1)
    )
    for page in listing_pages:
        assert page.text.startswith(f"# ZIP listing: 200 files\n\n{LISTING_HEADER}\n")
        assert len(page.text) < PAGE_CHARS + 200
    rows = [line for page in listing_pages for line in page.text.splitlines()[4:]]
    assert len(rows) == 200


def test_empty_archive_has_an_empty_listing() -> None:
    assert read_zip(make_zip([])).pages == [
        Page(1, "# ZIP listing: 0 files\n\nThe ZIP is empty.")
    ]


def test_a_file_that_is_not_a_zip_raises_a_clear_error() -> None:
    with pytest.raises(ExtractError, match=UNREADABLE):
        read_zip(b"not a zip")
