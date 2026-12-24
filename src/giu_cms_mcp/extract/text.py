"""Code, plain text and CSV files, as-is (D07).

The bytes are decoded without ever failing on an unknown encoding: a byte-order mark
(UTF-8, UTF-16 or UTF-32) decides first, then UTF-16 without a mark (recognised by its
zero bytes), then strict UTF-8, and anything else is read as Windows-1252 with
undecodable bytes replaced by `U+FFFD`. A file that still looks like binary data (zero
bytes or many control characters) raises `ExtractError` instead of storing garbage.

The text is returned as written: CSV files are not turned into tables, and indentation
is kept. Only line endings are normalised to `\\n`, zero characters (which Postgres
refuses) are removed, and blank lines at the start and end of each page are dropped.
A text longer than about `PAGE_CHARS` characters is split between lines into several
pages (a single line longer than a page is cut), so page `n` is the same in
`read_file`, search hits and `view_page`.
"""

import codecs
import re

from giu_cms_mcp.extract.base import PAGE_CHARS, ExtractError, Page

# Plain text, data and the code languages taught at GIU, lower case without the dot
# as in `files.ext`. Notebooks (`.ipynb`) have their own extractor: as-is they are
# mostly JSON and embedded images.
# fmt: off
TEXT_EXTENSIONS = frozenset(
    {
        # Plain text and data.
        "txt", "text", "md", "csv", "tsv", "json", "xml", "yaml", "yml", "tex",
        # Web.
        "html", "htm", "css", "js", "jsx", "ts", "tsx", "php",
        # Programming languages.
        "py", "java", "c", "h", "cpp", "cc", "hpp", "cs", "go", "rs", "kt",
        "swift", "rb", "scala", "hs", "pl", "m", "r", "sql", "sh", "bat",
        # Assembly and hardware description.
        "asm", "s", "v", "sv", "vhd", "vhdl",
    }
)
# fmt: on

BINARY_FILE = "The file is not a readable text file: it looks like binary data."

# Longest marks first: the UTF-32 LE mark starts with the UTF-16 LE one.
BYTE_ORDER_MARKS = (
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)
# Binary detection looks at the start of the file only, so it stays cheap for large
# files.
SAMPLE_SIZE = 64 * 1024
# Control characters other than tab, line feed, vertical tab, form feed, carriage
# return and escape (used by coloured logs).
CONTROL = re.compile(r"[\x00-\x08\x0e-\x1a\x1c-\x1f\x7f]")
MAX_CONTROL_SHARE = 0.05


def extract_text(data: bytes) -> list[Page]:
    text = decode(data)
    sample = text[:SAMPLE_SIZE]
    if len(CONTROL.findall(sample)) > MAX_CONTROL_SHARE * len(sample):
        raise ExtractError(BINARY_FILE)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    pages = [trim(page) for page in split_text(text)]
    return [
        Page(page_no=number, text=page)
        for number, page in enumerate([page for page in pages if page] or [""], 1)
    ]


def decode(data: bytes) -> str:
    for mark, encoding in BYTE_ORDER_MARKS:
        if data.startswith(mark):
            return data[len(mark) :].decode(encoding, errors="replace")
    sample = data[:SAMPLE_SIZE]
    if b"\x00" in sample:
        utf16 = utf16_without_mark(sample)
        if utf16 is None:
            raise ExtractError(BINARY_FILE)
        return data.decode(utf16, errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        # Windows-1252 is what Windows editors used before UTF-8; the replacement
        # keeps its five undefined bytes from failing the decode.
        return data.decode("cp1252", errors="replace")


def utf16_without_mark(sample: bytes) -> str | None:
    """`utf-16-le` or `utf-16-be` when the zero bytes are the high bytes of mostly
    ASCII characters, as in UTF-16 text with no byte-order mark; `None` otherwise."""
    even, odd = sample[0::2], sample[1::2]
    if not odd:
        return None
    even_zeros, odd_zeros = even.count(0) / len(even), odd.count(0) / len(odd)
    if odd_zeros > 0.4 and even_zeros < 0.05:
        return "utf-16-le"
    if even_zeros > 0.4 and odd_zeros < 0.05:
        return "utf-16-be"
    return None


def split_text(text: str) -> list[str]:
    """Pages of at most `PAGE_CHARS` characters, split between lines; a longer line is
    cut into pieces of `PAGE_CHARS` characters."""
    pages: list[str] = []
    page: list[str] = []
    size = 0
    for line in text.split("\n"):
        while len(line) > PAGE_CHARS:
            if page:
                pages.append("\n".join(page))
                page, size = [], 0
            pages.append(line[:PAGE_CHARS])
            line = line[PAGE_CHARS:]
        if page and size + 1 + len(line) > PAGE_CHARS:
            pages.append("\n".join(page))
            page, size = [], 0
        size += len(line) + (1 if page else 0)
        page.append(line)
    pages.append("\n".join(page))
    return pages


def trim(page: str) -> str:
    """The page without blank lines at its start and end, keeping the first line's
    indentation (unlike `clean_text`), and without trailing whitespace."""
    return re.sub(r"\A(?:[^\S\n]*\n)+", "", page).rstrip()
