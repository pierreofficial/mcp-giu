"""Compact, lossless page text for `read_file` (P10 R2-R4, D14 decisions 2-4, T084).

`read_file` compacts the stored text of a whole file (or ZIP inner file, or archive
file) at read time, then shows the pages of one chunk. Nothing stored changes:
`file_pages.text`, `files.text_sha256` and `file_pages.tsv` stay as the worker wrote
them, so duplicate hiding and search are unaffected. A read of one page is never
compacted (`page_block` shows it as stored).

Only true noise is removed, per file type (`kind_of`):

- PDF and PowerPoint: lines repeated among the first or last 2 lines of most pages
  (`HEADER_LINES`, `MIN_SHARE`, `MIN_PAGES`) are removed and shown once per chunk;
  animation build steps with nothing to see but text are folded into their fullest
  page; pages with no text left and no images (closing pages included, their phrase
  quoted) are listed on one line; PDF pages that look like broken math get a
  `view_page` pointer.
- Word: empty pages and whitespace. Word headers and footers aren't extracted.
- Excel: consecutive pages of one sheet are joined, with the sheet heading and header
  row once per chunk, and trailing empty cells of a row are dropped.
- Text, code and notebooks: trailing spaces and runs of blank lines only; indentation is kept.
- Images and ZIP listings: unchanged.

Every stored line still reaches the reader, as the T083 lossless check
(`tests/benchmark/lossless.py`) proves: removed headers and footers are shown once as
stored, with the page number as `#` (the check matches them with digits masked as
`#`); a folded page's lines are all on the page shown; a closing page's phrase is
quoted on the empty-pages line; and a joined Excel page's own sheet heading is
named once after the table.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Literal

from giu_cms_mcp.extract.pptx import NOTES_HEADING
from giu_cms_mcp.extract.text import TEXT_EXTENSIONS
from giu_cms_mcp.store.reader import StoredPage, Visual
from giu_cms_mcp.tools.output import Markdown, code, compose, escape_markdown, heading

type Kind = Literal["pdf", "slides", "word", "sheet", "text", "plain"]
type Level = Literal["none", "maybe", "important"]
"""What there is to see on a page (T145): `important` pages are attached as images."""

HEADER_LINES = 2
"""A header or footer is among the first or last this many non-empty lines (Q1)."""
MIN_SHARE = 0.6
MIN_PAGES = 3
CLOSING_PHRASES = frozenset({"questions", "any questions", "thank you", "thanks"})
THANKS = re.compile(
    r"(?:many )?(?:thank you|thanks)(?: (?:all|everyone|so much|very much|a lot))?"
    r"(?: for (?:your )?(?:attention|listening|watching|coming))?"
    r"(?: (?:any )?questions)?"
)
"""A whole line that only thanks the audience."""
NAME_MAX_WORDS = 8
NAME_PARTICLES = frozenset({"and", "al", "el", "von", "van", "de", "bin", "ibn"})
_NAME_WORD = re.compile(r"[^\W\d_a-z](?:[^\W\d_]|[.'\u2019-])+")
_CONTACT = re.compile(r"\S+@\S+\.\S+|https?://|www\.|^\W*\d+\W*$")
"""A line with an email or web address, or only a page number."""
CLOSING_MAX_CHARS = 200
"""A closing slide is short: thanks, a name, a contact address (T147)."""
FORMULA_MIN_TOKENS = 20
FORMULA_MIN_SHARE = 0.3
MATH_SYMBOLS = frozenset(
    "=+\N{MINUS SIGN}\N{MULTIPLICATION SIGN}\N{DIVISION SIGN}^_"
    "\N{N-ARY SUMMATION}\N{INTEGRAL}\N{SQUARE ROOT}"
    "\N{LESS-THAN OR EQUAL TO}\N{GREATER-THAN OR EQUAL TO}\N{PLUS-MINUS SIGN}"
    "\N{PARTIAL DIFFERENTIAL}\N{INFINITY}"
)
"""Q5's math symbols; Greek letters are found by their code points."""

_EN_DASH = "\N{EN DASH}"
PAGE_NUMBER = "#"
"""Stands for the page number in a header or footer shown once."""
_SEPARATOR = " \N{MIDDLE DOT} "
_DIGITS = re.compile(r"\d+")
_BLANK_RUNS = re.compile(r"\n{3,}")
# A run of spaces inside a line that isn't already one plain space.
_INNER_SPACES = re.compile(r"(?<=\S)(?: [^\S\n]+|[^\S\n ][^\S\n]*)")
_IMAGE_LABEL = re.compile(r"^\[Image text, (?:page|slide) \d+")
_SHEET_HEADING = re.compile(r"^# Sheet: (?P<name>.*?)(?P<continued> \(continued\))?$")
# A math token (Q5): one letter or digit, or only math symbols and Greek letters.
# Bullets and dashes don't count, so bulleted slides aren't mistaken for formulas.
_MATH_TOKEN = re.compile(
    r"(?<!\S)(?:[^\W_]|["
    + re.escape("".join(sorted(MATH_SYMBOLS)))
    + "\N{GREEK CAPITAL LETTER ALPHA}-\N{GREEK SMALL LETTER OMEGA}]+)(?!\\S)"
)


def kind_of(ext: str) -> Kind:
    """How a file with extension `ext` (or a ZIP inner file's) is compacted."""
    ext = ext.lower().lstrip(".")
    if ext == "pdf":
        return "pdf"
    if ext == "pptx":
        return "slides"
    if ext == "docx":
        return "word"
    if ext == "xlsx":
        return "sheet"
    if ext == "ipynb" or ext in TEXT_EXTENSIONS:
        return "text"
    return "plain"


@dataclass(frozen=True)
class CompactPage:
    """One stored page after compaction."""

    page_no: int
    text: str
    ocr: bool
    level: Level = "none"
    visual: Visual = "off"
    removed: tuple[int, ...] = ()
    """Indexes in `CompactFile.shown_once` of the lines removed from this page."""
    kind: Kind = "plain"
    whole: str = ""
    """The page's tidied text before its headers and footers were removed: Q5
    counts a formula page's tokens on the whole page."""
    has_formula: bool = False
    """The extraction found a formula whose layout the text lost (T144)."""

    @property
    def has_images(self) -> bool:
        return self.level != "none"

    # Lazy: computed only for the pages a read renders.
    @cached_property
    def formula(self) -> bool:
        return self.has_formula or (
            self.kind == "pdf" and looks_like_formula(self.whole or self.text)
        )

    @cached_property
    def closing(self) -> str | None:
        """The page's only text when it is a closing phrase ("Questions?")."""
        return closing_phrase(self.text) if self.kind in ("pdf", "slides") else None

    @cached_property
    def lines(self) -> frozenset[str]:
        """The text's lines as `folds_into` compares them. Kept because sizing a book
        compares the same pages again for each chunk it tries."""
        lines = (" ".join(line.split()) for line in self.text.split("\n"))
        return frozenset(
            _DIGITS.sub("#", line) if _IMAGE_LABEL.match(line) else line
            for line in lines
            if line
        )

    @property
    def empty(self) -> bool:
        """No text left (or only a closing phrase) and no images."""
        return not self.has_images and (not self.text or self.closing is not None)


@dataclass(frozen=True)
class CompactFile:
    kind: Kind
    pages: dict[int, CompactPage]
    shown_once: tuple[str, ...] = field(default=())
    """The removed header and footer lines, the page number shown as `#`."""
    numbered: frozenset[int] = field(default=frozenset())
    """Indexes in `shown_once` of the lines that show the page number as `#`."""


@dataclass(frozen=True)
class Block:
    """A part of a chunk, and the page it shows when it shows one: that page's image
    comes right after it (T145)."""

    text: str
    page: int | None = None


def page_level(
    page: StoredPage, kind: Kind, text: str, *, closing: bool = False
) -> Level:
    """`page.visual`, or what the extraction saw while the worker hasn't looked at the
    page or lecture images are off. A page with a picture but no text is never `none`:
    it would read as an empty page. A closing slide (`text` is its text without headers
    and footers) is at most `maybe`: listed, but its image isn't attached (T147).
    `closing` says the rest of the file shows that it is one (`ends_with_questions`)."""
    if page.visual in ("maybe", "important"):
        if kind in ("pdf", "slides") and (closing or is_closing_slide(text)):
            return "maybe"
        return page.visual
    if not page.has_images or (page.visual == "none" and page.text.strip()):
        return "none"
    # In a file that isn't compacted, only a PNG or JPG file has images.
    if page.visual == "unchecked" and kind == "plain":
        return "important"
    return "maybe"


def compact(pages: Sequence[StoredPage], kind: Kind) -> CompactFile:
    """The whole file's pages, compacted for `kind`."""
    if kind == "plain":
        return CompactFile(
            kind,
            {
                page.page_no: CompactPage(
                    page.page_no,
                    page.text,
                    page.ocr,
                    page_level(page, kind, page.text),
                    page.visual,
                    has_formula=page.has_formula,
                )
                for page in pages
            },
        )
    texts = {page.page_no: tidy(page.text, kind) for page in pages}
    whole = texts
    removed: dict[int, tuple[int, ...]] = {}
    shown_once: tuple[str, ...] = ()
    numbered: frozenset[int] = frozenset()
    if kind in ("pdf", "slides"):
        texts, removed, shown_once, numbered = remove_headers_and_footers(texts)
    if kind == "sheet":
        texts = {number: drop_trailing_cells(text) for number, text in texts.items()}
    compacted = {}
    last = max(texts, default=0)
    opening = whole.get(1, "") if last > 1 else ""
    for page in pages:
        text = texts[page.page_no]
        closing = ends_with_questions(text, opening, 1 < last - 1 <= page.page_no)
        compacted[page.page_no] = CompactPage(
            page_no=page.page_no,
            text=text,
            ocr=page.ocr,
            level=page_level(page, kind, text, closing=closing),
            visual=page.visual,
            removed=removed.get(page.page_no, ()),
            kind=kind,
            whole=whole[page.page_no],
            has_formula=page.has_formula,
        )
    return CompactFile(kind, compacted, shown_once, numbered)


# Whitespace ------------------------------------------------------------------


def tidy(text: str, kind: Kind) -> str:
    """`text` without trailing spaces or runs of blank lines. Except in text and code
    files, runs of spaces inside a line become one space; leading indentation is
    kept everywhere."""
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    if kind != "text":
        text = _INNER_SPACES.sub(" ", text)
    return _BLANK_RUNS.sub("\n\n", text).strip("\n")


# Headers and footers -----------------------------------------------------------


def line_key(line: str) -> str:
    """A line as the header/footer rule compares it: whitespace collapsed and digits
    masked, so `Page 5 of 60` matches `Page 6 of 60`."""
    return _DIGITS.sub("#", " ".join(line.split()))


def zone(lines: Sequence[str]) -> tuple[list[int], list[int]]:
    """The indexes of the first and last `HEADER_LINES` non-empty lines of the whole
    page, as the lossless check counts them (a line in both is a first line). Only
    the page's own text can be removed: never its speaker notes, image text or a
    table row."""
    present = [index for index, line in enumerate(lines) if line.strip()]
    head = present[:HEADER_LINES]
    tail = present[max(len(present) - HEADER_LINES, len(head)) :]
    own_end = next(
        (
            index
            for index, line in enumerate(lines)
            if line.strip() == NOTES_HEADING or line.strip().startswith("[Image text")
        ),
        len(lines),
    )

    def removable(index: int) -> bool:
        return index < own_end and not lines[index].lstrip().startswith("|")

    return (
        [index for index in head if removable(index)],
        [index for index in tail if removable(index)],
    )


def remove_headers_and_footers(
    texts: dict[int, str],
) -> tuple[dict[int, str], dict[int, tuple[int, ...]], tuple[str, ...], frozenset[int]]:
    """The pages without their repeated headers and footers, the lines removed from
    each page (as indexes in the shown-once list), the shown-once list, and the
    indexes of its lines that show the page number."""
    split = {number: text.split("\n") for number, text in texts.items()}
    zones = {number: zone(lines) for number, lines in split.items()}
    found: tuple[dict[str, dict[int, str]], dict[str, dict[int, str]]] = ({}, {})
    for number, lines in split.items():
        for region, indexes in zip(found, zones[number], strict=True):
            for index in indexes:
                line = " ".join(lines[index].split())
                region.setdefault(line_key(line), {}).setdefault(number, line)
    needed = max(MIN_PAGES, MIN_SHARE * len(texts))
    repeated = [
        {
            key
            for key, pages in region.items()
            if len(pages) >= needed and numbers_are_page_numbers(pages)
        }
        for region in found
    ]

    order: list[str] = []
    occurrences: dict[str, list[str]] = {}
    kept: dict[int, str] = {}
    removed_keys: dict[int, list[str]] = {}
    for number in sorted(split):
        lines = split[number]
        drop: set[int] = set()
        for keys, indexes in zip(repeated, zones[number], strict=True):
            drop.update(index for index in indexes if line_key(lines[index]) in keys)
        if all(not line.strip() for i, line in enumerate(lines) if i not in drop):
            # A page that is only its header keeps it, so it never reads as empty.
            drop.clear()
        for index in sorted(drop):
            key = line_key(lines[index])
            if key not in occurrences:
                order.append(key)
                occurrences[key] = []
            occurrences[key].append(" ".join(lines[index].split()))
            removed_keys.setdefault(number, []).append(key)
        rest = "\n".join(line for i, line in enumerate(lines) if i not in drop)
        kept[number] = _BLANK_RUNS.sub("\n\n", rest).strip("\n")

    position = {key: index for index, key in enumerate(order)}
    removed = {
        number: tuple(dict.fromkeys(position[key] for key in keys))
        for number, keys in removed_keys.items()
    }
    shown = [shown_line(occurrences[key]) for key in order]
    numbered = frozenset(
        index for index, key in enumerate(order) if shows_page_number(occurrences[key])
    )
    return kept, removed, tuple(shown), numbered


def numbers_are_page_numbers(lines: dict[int, str]) -> bool:
    """Whether each digit run of a repeated line (by page) is either the same on
    every page or that page's own number, so the line shown once with `#` for the
    page number loses nothing. `Topic 3`, `Topic 7` on pages 1 and 2 is kept."""
    numbers = {page: _DIGITS.findall(line) for page, line in lines.items()}
    runs = {len(found) for found in numbers.values()}
    if len(runs) != 1:
        return False
    for index in range(runs.pop()):
        values = {page: int(found[index]) for page, found in numbers.items()}
        if len(set(values.values())) > 1 and any(
            value != page for page, value in values.items()
        ):
            return False
    return True


def shows_page_number(lines: Sequence[str]) -> bool:
    """Whether a removed line's digits differ between its pages."""
    return len({tuple(_DIGITS.findall(line)) for line in lines}) > 1


def shown_line(lines: Sequence[str]) -> str:
    """One removed line as shown once: a digit run that is the page number (it
    differs between pages) is `#`, one that is the same everywhere is kept
    (`Page # of 60`)."""
    parts = [_DIGITS.split(line) for line in lines]
    numbers = [_DIGITS.findall(line) for line in lines]
    shown = []
    for index, text in enumerate(parts[0]):
        shown.append(text)
        if index < len(numbers[0]):
            values = {found[index] for found in numbers}
            shown.append(numbers[0][index] if len(values) == 1 else PAGE_NUMBER)
    return "".join(shown)


# Closing pages and formulas ----------------------------------------------------


def closing_phrase(text: str) -> str | None:
    """`text` when it is only a closing phrase, case and punctuation ignored."""
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    if len(lines) != 1:
        return None
    return lines[0] if plain_words(lines[0]) in CLOSING_PHRASES else None


def is_closing_slide(text: str) -> bool:
    """Whether a short page thanks the audience on a line of its own, or holds nothing
    but closing phrases and contact lines. "Questions" next to other text can be a quiz
    with a figure."""
    if len(text) > CLOSING_MAX_CHARS:
        return False
    lines = [
        words
        for line in text.split("\n")
        if (words := plain_words(line)) and not _CONTACT.search(line)
    ]
    return any(THANKS.fullmatch(line) for line in lines) or (
        bool(lines) and all(line in CLOSING_PHRASES for line in lines)
    )


def ends_with_questions(text: str, opening: str, near_end: bool) -> bool:
    """Whether a short page asks for questions and otherwise holds only names, such as
    the lecturers' (T149). Labels of a quiz figure can look like names, so the page must
    also be one of the last two of its file, or its names be on `opening`, the first
    page's text."""
    if len(text) > CLOSING_MAX_CHARS:
        return False
    lines = [
        line
        for line in text.split("\n")
        if plain_words(line) and not _CONTACT.search(line)
    ]
    names = [line for line in lines if plain_words(line) not in CLOSING_PHRASES]
    if not names or len(names) == len(lines) or not all(map(looks_like_names, names)):
        return False
    first = {plain_words(line) for line in opening.split("\n")}
    return near_end or all(plain_words(name) in first for name in names)


def looks_like_names(line: str) -> bool:
    """Whether every word of a short line could be part of a person's name or title.
    A letter alone, as in "Circuit A", is a label unless a dot makes it an initial."""
    words = [
        word for word in re.split(r"[\s,&/|]+", line.strip("#*-_ \t\u2022")) if word
    ]
    return 0 < len(words) <= NAME_MAX_WORDS and all(
        word in NAME_PARTICLES or _NAME_WORD.fullmatch(word) for word in words
    )


def plain_words(line: str) -> str:
    """`line` in lower case, without punctuation or extra spaces."""
    return " ".join(re.sub(r"[^\w\s]", " ", line).casefold().split())


def looks_like_formula(text: str) -> bool:
    """At least `FORMULA_MIN_TOKENS` tokens, at least `FORMULA_MIN_SHARE` of them
    math tokens: what a formula's extracted text looks like."""
    tokens = len(text.split())
    if tokens < FORMULA_MIN_TOKENS:
        return False
    return len(_MATH_TOKEN.findall(text)) >= FORMULA_MIN_SHARE * tokens


# Excel -------------------------------------------------------------------------


def drop_trailing_cells(text: str) -> str:
    """Each table body row of an Excel page without its trailing empty cells. The
    header and separator rows keep every column."""
    lines = text.split("\n")
    table_rows = 0
    for index, line in enumerate(lines):
        if not line.startswith("| "):
            table_rows = 0
            continue
        table_rows += 1
        if table_rows > 2:
            while line.endswith(" | |"):
                line = line[:-2]
            lines[index] = line
    return "\n".join(lines)


def sheet_parts(text: str) -> tuple[str, bool, list[str], list[str]] | None:
    """An Excel page's sheet name, whether it is a continued page, its header and
    separator rows and its body rows; None if it isn't one sheet table."""
    lines = text.split("\n")
    match = _SHEET_HEADING.match(lines[0])
    if match is None or len(lines) < 4 or lines[1] != "":
        return None
    header = lines[2:4]
    if not all(line.startswith("|") for line in header):
        return None
    return match["name"], match["continued"] is not None, header, lines[4:]


# Chunks ------------------------------------------------------------------------


def render_chunk(
    file: CompactFile,
    first: int,
    last: int,
    view_call: Callable[[int], str] | None,
    slides: bool,
) -> list[Block]:
    """The blocks of pages `first` to `last`: the shown-once line, the pages (build
    steps folded, Excel sheets joined), then the empty pages on one line."""
    numbers = [number for number in range(first, last + 1) if number in file.pages]
    pages = [file.pages[number] for number in numbers]
    blocks: list[Block] = []
    removed = dict.fromkeys(index for page in pages for index in page.removed)
    if removed:
        # The lines as stored, like page text, so each matches its pages' lines.
        lines = _SEPARATOR.join(file.shown_once[index] for index in removed)
        label = "On every page (shown once"
        if any(index in file.numbered for index in removed):
            label += f", {PAGE_NUMBER} = page number"
        blocks.append(Block(Markdown(f"_{label}):_ {lines}")))

    if file.kind == "sheet":
        groups = sheet_groups(pages)
    elif file.kind in ("pdf", "slides"):
        groups = build_groups([page for page in pages if not page.empty])
    elif file.kind == "plain":
        groups = [[page] for page in pages]
    else:
        groups = [[page] for page in pages if not page.empty]
    by_first = {group[0].page_no: group for group in groups}
    for page in pages:
        group = by_first.get(page.page_no)
        if group is None:
            continue
        if file.kind == "sheet" and len(group) > 1:
            blocks.append(Block(joined_sheet(group)))
        elif len(group) > 1:
            blocks.append(
                Block(build_block(group, view_call, slides), group[-1].page_no)
            )
        else:
            shown = page_block(
                page.page_no,
                page.text,
                page.ocr,
                image_note(page.has_images, page.visual),
                view_call,
                slides,
                formula=page.formula,
            )
            blocks.append(Block(shown, page.page_no))
    empty = [page for page in pages if page.empty and file.kind != "plain"]
    empty_line = empty_pages_line(empty, slides)
    if empty_line:
        blocks.append(Block(empty_line))
    return blocks


def image_note(has_images: bool, visual: Visual) -> bool:
    """Whether a page's own block says it has images. With lecture images on, they are
    attached or listed at the end instead (T145)."""
    return has_images and visual == "off"


def page_block(
    page_no: int,
    text: str,
    ocr: bool,
    has_images: bool,
    view_call: Callable[[int], str] | None,
    slides: bool,
    *,
    formula: bool = False,
    title: str | None = None,
    shown: int | None = None,
) -> str:
    """One page (or build group) under its `### Page n` heading, with its notes.
    `shown` is the page the image and formula notes point at; `has_images` adds the
    image note. Without `view_call`, the app shows no page image (T149)."""
    unit = "slide" if slides else "page"
    marker = heading(title or f"{unit.title()} {page_no}", level=3)
    target = page_no if shown is None else shown
    notes = []
    if ocr:
        notes.append("_(text from OCR)_")
    if has_images:
        notes.append(
            f"_(this {unit} has images or drawings: use {code(view_call(target))} to "
            "see them)_"
            if view_call is not None
            else f"_(this {unit} has images or drawings this app doesn't show you: "
            "say so)_"
        )
    pointer = ""
    if formula:
        pointer = (
            f"_Formula \N{EM DASH} use {code(view_call(target))} for the exact form._"
            if view_call is not None
            else "_Formula \N{EM DASH} its layout may be lost here: say so if it matters._"
        )
    body = text.strip("\n") if text.strip() else f"_(no text on this {unit})_"
    return compose(marker, pointer, body, *notes)


def folds_into(earlier: CompactPage, later: CompactPage) -> bool:
    """Whether `earlier` is a build step of `later`: every line of it is on `later`,
    and it has nothing else to see. Nothing stored tells the same drawing from another
    one under the same title, so a page with one is never hidden (D14 decision 3)."""
    return (
        earlier.page_no + 1 == later.page_no
        and bool(earlier.text.strip())
        and not earlier.has_images
        and earlier.lines <= later.lines
    )


def build_groups(pages: Sequence[CompactPage]) -> list[list[CompactPage]]:
    """`pages` in runs of build steps, each folded into its last page."""
    groups: list[list[CompactPage]] = []
    for page in pages:
        if groups and folds_into(groups[-1][-1], page):
            groups[-1].append(page)
        else:
            groups.append([page])
    return groups


def build_block(
    group: Sequence[CompactPage],
    view_call: Callable[[int], str] | None,
    slides: bool,
) -> str:
    shown = group[-1]
    units = "Slides" if slides else "Pages"
    title = (
        f"{units} {group[0].page_no}{_EN_DASH}{shown.page_no} "
        "(build steps, fullest shown)"
    )
    return page_block(
        shown.page_no,
        shown.text,
        shown.ocr,
        image_note(shown.has_images, shown.visual),
        view_call,
        slides,
        formula=any(page.formula for page in group),
        title=title,
        shown=shown.page_no,
    )


def sheet_groups(pages: Sequence[CompactPage]) -> list[list[CompactPage]]:
    """Consecutive pages of one sheet, with the same header row, in runs."""
    groups: list[list[CompactPage]] = []
    previous = None
    for page in pages:
        parts = sheet_parts(page.text)
        if (
            groups
            and previous is not None
            and parts is not None
            and parts[1]
            and parts[0] == previous[0]
            and parts[2] == previous[2]
            and groups[-1][-1].page_no + 1 == page.page_no
        ):
            groups[-1].append(page)
        else:
            groups.append([page])
        previous = parts
    return groups


def joined_sheet(group: Sequence[CompactPage]) -> str:
    """The pages of one sheet as one table; a later page's own heading (`# Sheet:
    Grades (continued)`) is named once after it."""
    rows = [group[0].text]
    first_heading = group[0].text.split("\n", 1)[0]
    later: dict[str, list[int]] = {}
    for page in group[1:]:
        parts = sheet_parts(page.text)
        if parts is not None:
            rows.extend(parts[3])
        own_heading = page.text.split("\n", 1)[0]
        if own_heading != first_heading:
            later.setdefault(own_heading, []).append(page.page_no)
    title = f"Pages {group[0].page_no}{_EN_DASH}{group[-1].page_no}"
    notes = [
        Markdown(f"_{_numbers('Page', numbers)} joined above:_ {own_heading}")
        for own_heading, numbers in later.items()
    ]
    return compose(heading(title, level=3), "\n".join(rows), *notes)


def _numbers(unit: str, numbers: Sequence[int]) -> str:
    noun = unit if len(numbers) == 1 else f"{unit}s"
    return f"{noun} {', '.join(str(number) for number in numbers)}"


def empty_pages_line(pages: Sequence[CompactPage], slides: bool) -> str:
    """The chunk's empty pages on one line: `_Pages 12, 30: no text. Page 40:
    "Questions?" only._`"""
    unit = "Slide" if slides else "Page"
    blank = [page.page_no for page in pages if page.closing is None]
    closing = [page for page in pages if page.closing is not None]
    parts = []
    if blank:
        parts.append(f"{_numbers(unit, blank)}: no text.")
    parts.extend(
        f'{unit} {page.page_no}: "{escape_markdown(page.closing or "")}" only.'
        for page in closing
    )
    return Markdown(f"_{' '.join(parts)}_") if parts else ""


# Token budget ------------------------------------------------------------------

TOKEN_BUDGET = 10_000
"""About how many tokens one `read_file` call returns (D14 decision 5, T085 Q1)."""
CHARS_PER_TOKEN = 4
"""The server's token estimate is characters ÷ 4 (T085 Q2)."""


def estimate_tokens(text: str) -> int:
    return -(-len(text) // CHARS_PER_TOKEN)


def fits_budget(text: str) -> bool:
    return estimate_tokens(text) <= TOKEN_BUDGET


def chunk_units(file: CompactFile, first: int, last: int) -> list[tuple[int, int]]:
    """Pages `first` to `last` in the runs a chunk never splits: each folded build
    group, and every other page alone."""
    starts = set(range(first, last + 1))
    if file.kind in ("pdf", "slides"):
        pages = [
            file.pages[number]
            for number in range(first, last + 1)
            if number in file.pages and not file.pages[number].empty
        ]
        for group in build_groups(pages):
            starts.difference_update(page.page_no for page in group[1:])
    ordered = sorted(starts)
    return [
        (start, end - 1)
        for start, end in zip(ordered, [*ordered[1:], last + 1], strict=True)
    ]


def plan_chunk(
    units: Sequence[tuple[int, int]], fits: Callable[[int, int], bool]
) -> int:
    """The last page of the longest run of `units`, from the first, whose output
    `fits(first, last)`. At least the first unit, even when it doesn't fit."""
    start = units[0][0]

    def fit(count: int) -> bool:
        return fits(start, units[count - 1][1])

    # Gallop then halve, so only outputs about the size of a chunk are rendered.
    good, bad = 1, len(units) + 1
    probe = 2
    while probe <= len(units):
        if not fit(probe):
            bad = probe
            break
        good = probe
        probe *= 2
    else:
        if good < len(units):
            if fit(len(units)):
                good = len(units)
            else:
                bad = len(units)
    while bad - good > 1:
        middle = (good + bad) // 2
        if fit(middle):
            good = middle
        else:
            bad = middle
    return units[good - 1][1]


def plan_chunks(
    file: CompactFile, first: int, last: int, fits: Callable[[int, int], bool]
) -> list[tuple[int, int]]:
    """Pages `first` to `last` cut into the chunks a reader following the next
    calls gets, each the longest run of units that `fits`."""
    units = chunk_units(file, first, last)
    chunks = []
    while units:
        end = plan_chunk(units, fits)
        chunks.append((units[0][0], end))
        units = [unit for unit in units if unit[0] > end]
    return chunks


__all__ = [
    "CHARS_PER_TOKEN",
    "TOKEN_BUDGET",
    "CompactFile",
    "CompactPage",
    "Kind",
    "chunk_units",
    "compact",
    "estimate_tokens",
    "fits_budget",
    "kind_of",
    "page_block",
    "plan_chunk",
    "plan_chunks",
    "render_chunk",
]
