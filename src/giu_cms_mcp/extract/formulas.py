"""Which PDF pages hold a formula whose text lost its layout (T144).

A PDF stores where each symbol is drawn, not what the formula means. Superscripts and
subscripts keep their order (`x2` for x squared), but the parts of a fraction, sum,
integral or matrix come out on separate lines, without the fraction bar, and older
LaTeX fonts name the sum and integral signs `X` and `Z`. Such pages get a `view_page`
hint; formulas aren't read by OCR.
"""

import re
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from typing import Any

# The fonts of LaTeX, Word (Cambria Math) and Equation Editor formulas. `Symbol` is
# left out: slides use it for bullets.
MATH_FONT = re.compile(
    r"math|^(?:[A-Z]{6}\+)?(?:CM(?:MI|SY|EX)|LM(?:MI|SY|EX)|MS[AB]M|MT-?Extra|MTEX"
    r"|(?:rtx|ntx|px|tx)(?:mi|sy|ex))",
    re.IGNORECASE,
)
# Fonts holding only large operators and the pieces of tall brackets.
EXTENSION_FONT = re.compile(
    r"CMEX|LMEX|MTEX|MathExt|(?:rtx|ntx|px|tx)ex", re.IGNORECASE
)
# Their old encoding: signs, roots and bracket pieces are letters and digits, and tall
# brackets are control characters and punctuation. `b` to `g` are wide hats and tildes,
# which are harmless.
EXTENSION_SYMBOL = re.compile("[\x12-\x1f!-9A-Zah-z]")
LARGE_OPERATORS = frozenset(
    "\N{N-ARY SUMMATION}\N{N-ARY PRODUCT}\N{INTEGRAL}\N{DOUBLE INTEGRAL}"
    "\N{CONTOUR INTEGRAL}\N{SQUARE ROOT}"
)
# The middle and corner pieces of brackets taller than one line.
BRACKET_PIECES = re.compile(
    "[\N{LEFT PARENTHESIS UPPER HOOK}-\N{RIGHT CURLY BRACKET LOWER HOOK}\uf8e6-\uf8fe]"
)
OPEN, CLOSE = "([{", ")]}"

# Bounds for crafted pages, far above what real ones hold.
MAX_MATRIX_LINES = 200
MAX_COMPARISONS = 2_000_000
MAX_FONT_SIZE = 100.0

# Lengths in points. A longer bar is a table or page rule.
MIN_BAR = 3.0
MAX_BAR = 300.0
BAR_HEIGHT = 1.5
EDGE = 2.0

type Bar = tuple[float, float, float]
"""A level line: its left end, right end and height on the page."""


def has_math_font(names: Iterable[str]) -> bool:
    return any(MATH_FONT.search(name) for name in names)


def has_large_symbols(lines: Sequence[dict[str, Any]]) -> bool:
    """A sum, integral, root or matrix in the page's `get_text("dict")` lines."""
    for line in lines:
        for span in line["spans"]:
            text = span["text"]
            if BRACKET_PIECES.search(text) or (
                MATH_FONT.search(span["font"]) and not LARGE_OPERATORS.isdisjoint(text)
            ):
                return True
            if EXTENSION_FONT.search(span["font"]) and EXTENSION_SYMBOL.search(text):
                return True
    return has_matrix(lines)


def has_matrix(lines: Sequence[dict[str, Any]]) -> bool:
    """A Word matrix: a bracket that closes three or more lines further down, with only
    short formula lines in between."""
    depths = [formula_depth(line["spans"]) for line in lines]
    for index in range(len(depths)):
        opened = 0
        for further, change in enumerate(depths[index : index + MAX_MATRIX_LINES]):
            if change is None:
                break
            opened += change
            if opened <= 0:
                if further >= 3:
                    return True
                break
    return False


def formula_depth(spans: Sequence[dict[str, Any]]) -> int | None:
    """How many brackets a formula line leaves open; `None` for any other line."""
    if not spans or not all(
        "math" in span["font"].lower() or not span["text"].strip() for span in spans
    ):
        return None
    return sum(depth(span["text"]) for span in spans)


def depth(text: str) -> int:
    return sum((char in OPEN) - (char in CLOSE) for char in text)


def has_fraction(
    lines: Iterable[dict[str, Any]], drawings: Iterable[dict[str, Any]]
) -> bool:
    """A short level line with text right above and right below that ends where the
    line does. Under a footnote rule or an underlined word the text runs on, and table
    rules share their ends with other lines."""
    bars = fraction_bars(drawings)
    if not bars:
        return False
    spans = [
        (span["bbox"][0], span["bbox"][2], span["origin"][1], span["size"])
        for line in lines
        for span in line["spans"]
        if span["text"].strip() and span["size"] <= MAX_FONT_SIZE
    ]
    for left, right, y in bars[: MAX_COMPARISONS // max(len(spans), 1)]:
        above = [span for span in spans if 0 < y - span[2] < 0.9 * span[3]]
        below = [span for span in spans if 0 < span[2] - y < 1.7 * span[3]]
        if fits(above, left, right) and fits(below, left, right):
            return True
    return False


def fits(
    spans: Sequence[tuple[float, float, float, float]], left: float, right: float
) -> bool:
    """Whether some of `spans` are within the bar and none on the same baseline
    continues past its ends."""
    inside = {
        round(baseline)
        for x0, x1, baseline, _ in spans
        if x0 >= left - EDGE and x1 <= right + EDGE
    }
    return any(
        not any(
            abs(other - baseline) <= 1
            and (x0 < left - EDGE or x1 > right + EDGE)
            and x0 < right + size / 2
            and x1 > left - size / 2
            for x0, x1, other, size in spans
        )
        for baseline in inside
    )


def fraction_bars(drawings: Iterable[dict[str, Any]]) -> list[Bar]:
    """The short level lines that aren't part of a table."""
    levels: list[Bar] = []
    corners: set[tuple[int, int]] = set()
    for x0, y0, x1, y1 in straight_boxes(drawings):
        if y1 - y0 <= BAR_HEIGHT and x1 - x0 >= MIN_BAR:
            levels.append((x0, x1, (y0 + y1) / 2))
        elif x1 - x0 <= BAR_HEIGHT:
            corners |= {(round(x0), round(y0)), (round(x0), round(y1))}
    same = Counter((round(left), round(right)) for left, right, _ in levels)
    longest: dict[int, float] = {}
    for left, right, _ in levels:
        for end in (round(left), round(right)):
            longest[end] = max(longest.get(end, 0), right - left)
    return [
        (left, right, y)
        for left, right, y in levels
        if right - left <= MAX_BAR
        and same[round(left), round(right)] < 3
        and all(
            longest[end] < 1.5 * (right - left) and (end, round(y)) not in corners
            for end in (round(left), round(right))
        )
    ]


def straight_boxes(
    drawings: Iterable[dict[str, Any]],
) -> Iterator[tuple[float, float, float, float]]:
    for drawing in drawings:
        for item in drawing["items"]:
            if item[0] == "l":
                (ax, ay), (bx, by) = item[1], item[2]
                yield min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)
            elif item[0] == "re":
                x0, y0, x1, y1 = item[1]
                yield x0, y0, x1, y1
