"""What every extractor returns and raises (D07)."""

from collections.abc import Callable
from dataclasses import dataclass

# About one printed page of text: the page size of formats with no fixed pages (Word,
# Excel sheets, text and code files).
PAGE_CHARS = 3000


@dataclass(frozen=True)
class Page:
    """One page or slide of extracted text, stored as a `file_pages` row.

    `needs_ocr` marks a page with no text layer: the worker queues it for OCR (T031).
    `inner_path` is `""` for the file itself and the path inside a ZIP otherwise (T036).
    `large_images` counts the embedded images, large or not (T164), whose text the
    worker reads by OCR and adds to the page (T074). `has_images` also covers drawings,
    charts and other content only `view_page` shows, and `has_formula` marks a page
    whose formulas lost their layout in the text (T144).
    """

    page_no: int
    text: str
    has_images: bool = False
    needs_ocr: bool = False
    inner_path: str = ""
    large_images: int = 0
    has_formula: bool = False


# Takes the file's bytes and returns its pages in order. Runs in the worker only and
# never touches the database, the volume or the network.
Extractor = Callable[[bytes], list[Page]]


class ExtractError(Exception):
    """The file can't be extracted. The message is safe to store and show.

    It must not quote file content, paths, credentials or personal data.
    """


def clean_text(text: str) -> str:
    """Text as stored in `file_pages.text`: no NUL characters, which Postgres refuses,
    and no surrounding whitespace."""
    return text.replace("\x00", "").strip()
