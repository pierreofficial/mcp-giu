"""The lossless check (T083, D14 decision 2).

For a file, every normalised non-empty line of its stored page text
(`file_pages.text`) must appear in the output of a full read: the calls from page 1
to "End of file", concatenated. Normalised means whitespace collapsed, and a Markdown
table row without its trailing empty cells (D14 lets compact tables drop them). The
output is matched with its whitespace collapsed too, so a later change may join or
re-wrap lines.

A line that the D14 header/footer rule removes from its page is matched with its
digits masked, as the rule groups it (`Page 5 of 40` is shown once as one of the
`Page n of 40` lines). Any other line, even one repeated on every page, must appear
as it is.
"""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

# The D14 header/footer rule: the first or last `EDGE_LINES` lines of a page, when
# the same line (whitespace and digits ignored) is in that position on at least
# `REPEAT_SHARE` of the file's pages and on at least `REPEAT_PAGES` pages.
EDGE_LINES = 2
REPEAT_SHARE = 0.6
REPEAT_PAGES = 3

_SPACE = re.compile(r"\s+")
_DIGITS = re.compile(r"\d+")
_TRAILING_EMPTY_CELLS = re.compile(r"(?:\|\s*)+\|$")


def normalise(text: str) -> str:
    """`text` with each run of whitespace made one space, and trimmed."""
    return _SPACE.sub(" ", text).strip()


def normalise_line(line: str) -> str:
    """A stored line as matched: whitespace collapsed, and a table row without its
    trailing empty cells."""
    line = normalise(line)
    if line.startswith("|"):
        line = _TRAILING_EMPTY_CELLS.sub("|", line)
    return line


def mask_digits(text: str) -> str:
    return _DIGITS.sub("#", text)


def page_lines(page: str) -> list[str]:
    """A stored page's normalised non-empty lines."""
    return [line for line in (normalise_line(raw) for raw in page.split("\n")) if line]


def _edge_key(line: str) -> str:
    """A line as the header/footer rule compares it: no whitespace, no digits."""
    return _DIGITS.sub("", _SPACE.sub("", line))


def _edges(count: int) -> tuple[range, range]:
    """Indexes of the first and the last `EDGE_LINES` lines of a page of `count`
    lines; a line in both counts as a first line."""
    top = range(min(EDGE_LINES, count))
    return top, range(max(count - EDGE_LINES, len(top)), count)


def header_footer_lines(pages: Sequence[str]) -> set[tuple[int, int]]:
    """`(page index, line index)` of the lines the D14 rule would remove, the line
    index counting the page's lines as `page_lines` gives them."""
    split = [page_lines(page) for page in pages]
    top_count: Counter[str] = Counter()
    bottom_count: Counter[str] = Counter()
    for lines in split:
        top, bottom = _edges(len(lines))
        top_count.update({_edge_key(lines[i]) for i in top})
        bottom_count.update({_edge_key(lines[i]) for i in bottom})
    needed = max(REPEAT_PAGES, REPEAT_SHARE * len(pages))

    removed: set[tuple[int, int]] = set()
    for page_index, lines in enumerate(split):
        top, bottom = _edges(len(lines))
        for indexes, counts in ((top, top_count), (bottom, bottom_count)):
            for i in indexes:
                key = _edge_key(lines[i])
                if key and counts[key] >= needed:
                    removed.add((page_index, i))
    return removed


@dataclass(frozen=True)
class Coverage:
    """How much of a file's stored text a read showed: `lines_found` of `lines`
    stored lines, `markers_found` of the `markers` marker words in the stored text,
    and the stored lines not found (`missing`)."""

    lines: int
    lines_found: int
    markers: int
    markers_found: int
    missing: tuple[str, ...]

    @property
    def line_share(self) -> float:
        return 1.0 if self.lines == 0 else self.lines_found / self.lines

    @property
    def marker_share(self) -> float:
        return 1.0 if self.markers == 0 else self.markers_found / self.markers

    @property
    def complete(self) -> bool:
        return self.lines_found == self.lines


def coverage(
    stored: Iterable[Sequence[str]], output: str, markers: Iterable[str] = ()
) -> Coverage:
    """The coverage of `output` over `stored`: one sequence of page texts per stored
    document (a file, or a ZIP's listing and each file in it), each grouped by the
    header/footer rule on its own. `markers` are the marker words to look for; only
    those in the stored text count."""
    shown = normalise(output)
    shown_masked = mask_digits(shown)
    total = found = 0
    missing: list[str] = []
    stored_text: list[str] = []
    for pages in stored:
        removable = header_footer_lines(pages)
        for page_index, page in enumerate(pages):
            stored_text.append(page)
            for line_index, line in enumerate(page_lines(page)):
                total += 1
                if line in shown or (
                    (page_index, line_index) in removable
                    and mask_digits(line) in shown_masked
                ):
                    found += 1
                else:
                    missing.append(line)
    joined = "\n".join(stored_text)
    present = [marker for marker in set(markers) if has_word(joined, marker)]
    return Coverage(
        lines=total,
        lines_found=found,
        markers=len(present),
        markers_found=sum(1 for marker in present if has_word(shown, marker)),
        missing=tuple(missing),
    )


def has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text) is not None
