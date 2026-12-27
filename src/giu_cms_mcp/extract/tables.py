"""Tables of a PDF page as Markdown tables (T150).

A PDF doesn't say what is a table: it draws lines and puts words between them, so the
text of a table comes out as loose cells. This module finds the ruled lines, puts the
page's own words in the cells between them, and writes a Markdown table where those
words were. Two kinds are read:

- ruled tables, with level and upright lines (or filled cells);
- open tables, with level lines only, whose columns are the gaps between their texts.

A wrong table is worse than none. Whatever looks doubtful raises `Doubtful` and keeps
the text it had, and a table is only used if it holds exactly the words it replaces.
"""

import re
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from contextlib import suppress
from dataclasses import dataclass
from itertools import pairwise
from statistics import median
from typing import Any

from giu_cms_mcp.extract.markdown import markdown_table

# Bounds for crafted pages, far above what real ones hold. The work grows with them,
# so they are also the limit on the time one page can take.
MAX_ITEMS = 20_000
MAX_RULES = 1_500
MAX_CELLS = 2_500
MAX_COLUMNS = 60
MAX_WORDS = 6_000

# Lengths in points. Rules closer than `DOUBLE` are one double rule: no text fits.
THIN = 2.5
MIN_LEVEL = 12.0
MIN_UPRIGHT = 5.0
JOIN = 3.0
DOUBLE = 4.5
MIN_OPEN_WIDTH = 60.0
# Text this close to a table's side is an axis label or a pin of a drawing.
TOUCHING = 8.0
# How much of a cell's side a rule covers when it is its border.
COVERED = 0.7
# In text sizes: the gap that starts another piece of text, and the least gap between
# two columns.
WIDE_GAP = 0.9
COLUMN_GAP = 0.45
# In text sizes: a line of a cell shorter than this doesn't run on to the next one.
SHORT_LINE = 5.0
# A header with more lines than this is rows of a table without one.
MAX_HEADER_ROWS = 4
# A row this many times higher than its text holds a picture.
TALL_ROW = 7.0
# In text sizes: rows closer than this are a raised letter or a cell beside two rows.
CLOSE_ROWS = 0.75
# Four cells are as often a drawing with labels at its corners.
MIN_CELLS = 5
# A table with more words than this per cell is a page layout.
MAX_CELL_WORDS = 40

NUMBER = re.compile(
    r"[-+\N{MINUS SIGN}\N{PLUS-MINUS SIGN}~<>\N{LESS-THAN OR EQUAL TO}"
    r"\N{GREATER-THAN OR EQUAL TO}$\N{EURO SIGN}\N{POUND SIGN}(]*\d"
    r"[\d.,:/%)\N{PLUS-MINUS SIGN}\N{MULTIPLICATION SIGN}x^\N{MINUS SIGN}+-]*"
)

type Box = tuple[float, float, float, float]
type Rule = tuple[float, float, float]
"""A straight line: its height (level) or x (upright), its start and its end."""
type Group = tuple[list[Rule], list[Rule]]
"""Level and upright lines that touch or cross each other."""


class Doubtful(Exception):
    """This area may not be a table. The message is a fixed phrase, for debugging."""


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    box: Box
    order: int
    line: int
    size: float

    @property
    def middle(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self.box
        return (x0 + x1) / 2, (y0 + y1) / 2


@dataclass(frozen=True, slots=True)
class Piece:
    """Words of one line with no wide gap between them."""

    words: tuple[Word, ...]
    box: Box

    @property
    def middle(self) -> float:
        return (self.box[1] + self.box[3]) / 2

    @property
    def size(self) -> float:
        return self.words[0].size


@dataclass(frozen=True, slots=True)
class Table:
    box: Box
    rows: list[list[str]]
    words: list[Word]


@dataclass(frozen=True, slots=True)
class PageLines:
    """The lines of a page that could be tables."""

    ruled: list[Group]
    # Level lines that no upright line touches, and the places where three or more of
    # them start and end at the same x: its left, its right and their heights.
    loose: list[Rule]
    open: list[tuple[float, float, list[float]]]
    # Groups that also use the sides of filled boxes, which show cells without lines.
    filled: list[Group]


def table_lines(drawings: Iterable[dict[str, Any]]) -> PageLines | None:
    """The cheap check: the lines a table could be made of, from the page's
    `get_cdrawings()`, or `None` so that the page's words needn't be read."""
    drawn = find_rules(drawings)
    if drawn is None:
        return None
    level, upright, sides, edges = drawn
    ruled: list[Group] = []
    loose: list[Rule] = []
    for group in connected(joined(level, MIN_LEVEL), joined(upright, MIN_UPRIGHT)):
        if len(group[0]) < 2 or not group[1]:
            loose += group[0]
        elif may_be_grid(group) or len(wide_lines(group)) > 2:
            ruled.append(group)
    filled = []
    if sides:
        filled = [
            group
            for group in connected(
                joined(level + sides, MIN_LEVEL), joined(upright + edges, MIN_UPRIGHT)
            )
            if len(group[0]) > 1 and may_be_grid(group) and group not in ruled
        ]
    open_ones = same_width(loose)
    if not ruled and not open_ones and not filled:
        return None
    return PageLines(ruled, loose, open_ones, filled)


def text_with_tables(
    text: str,
    blocks: Sequence[dict[str, Any]],
    words: Sequence[tuple[Any, ...]],
    drawn: PageLines,
    page_size: tuple[float, float],
) -> str | None:
    """The page's text with its tables as Markdown, or `None` when it has none.

    `text`, `blocks` and `words` are one text page's `get_text("text")`, `("dict")` and
    `("words")`, and `drawn` is what `table_lines` found."""
    if len(words) > MAX_WORDS:
        return None
    lines = [
        ((block["number"], index), line)
        for block in blocks
        for index, line in enumerate(block.get("lines", ()))
    ]
    texts = text.split("\n")
    if texts and not texts[-1]:
        texts.pop()
    if len(texts) != len(lines):
        return None
    placed, unsure = placed_words(lines, texts, words)
    in_line = Counter(word.line for word in placed)
    first_lines: dict[int, Table] = {}
    used: set[int] = set()
    for table in find_tables(placed, drawn, page_size):
        inside = Counter(word.line for word in table.words)
        if (
            any(in_line[line] != count for line, count in inside.items())
            or any(turned(lines[line][1]) for line in inside)
            or any(overlaps(line["bbox"], table.box) for line in unsure)
            or not same_words(table)
        ):
            continue
        first_lines[min(inside)] = table
        used |= inside.keys()
    if not first_lines:
        return None
    parts = []
    for index, line_text in enumerate(texts):
        if index in first_lines:
            parts.append(f"\n{markdown_table(first_lines[index].rows)}\n")
        if index not in used:
            parts.append(line_text)
    return "\n".join(parts)


def placed_words(
    lines: Sequence[tuple[tuple[int, int], dict[str, Any]]],
    texts: Sequence[str],
    words: Iterable[tuple[Any, ...]],
) -> tuple[list[Word], list[dict[str, Any]]]:
    """The page's words, and the lines whose words aren't the ones of their text."""
    by_line: dict[tuple[int, int], list[tuple[Any, ...]]] = defaultdict(list)
    for word in words:
        by_line[word[5], word[6]].append(word)
    placed: list[Word] = []
    unsure = []
    for index, ((key, line), line_text) in enumerate(zip(lines, texts, strict=True)):
        found = [
            (part, word[:4])
            for word in by_line[key]
            if (part := " ".join(word[4].split()))
        ]
        if " ".join(part for part, _ in found) != " ".join(line_text.split()):
            unsure.append(line)
            continue
        size = max((span["size"] for span in line["spans"]), default=0.0)
        for part, box in found:
            placed.append(Word(part, box, len(placed), index, size))
    return placed, unsure


def turned(line: dict[str, Any]) -> bool:
    across, down = line["dir"]
    return bool(across < 0 or abs(down) > 0.01)


def same_words(table: Table) -> bool:
    return Counter(
        part for row in table.rows for cell in row for part in cell.split()
    ) == Counter(part for word in table.words for part in word.text.split())


def find_tables(
    words: Sequence[Word], drawn: PageLines, page_size: tuple[float, float]
) -> list[Table]:
    by_height = sorted(words, key=lambda word: word.middle[1])
    heights = [word.middle[1] for word in by_height]

    def between(top: float, bottom: float) -> list[Word]:
        return by_height[bisect_left(heights, top) : bisect_right(heights, bottom)]

    tables: list[Table] = []

    def add(table: Table, most_empty: float = 0.6) -> None:
        if not any(overlaps(table.box, other.box) for other in tables):
            check(table, page_size, most_empty)
            tables.append(table)

    for group in drawn.ruled:
        box = bounds(*group)
        nearby = between(box[1], box[3])
        try:
            add(ruled_table(*group, box, nearby))
        except Doubtful:
            with suppress(Doubtful):
                add(boxed_open_table(group, box, nearby))
    for left, right, ends in drawn.open:
        nearby = [
            word
            for word in between(ends[0] - 60, ends[-1] + 60)
            if left - JOIN <= word.middle[0] <= right + JOIN
        ]
        for start, end in open_areas(ends, nearby):
            with suppress(Doubtful):
                add(open_table((left, start, right, end), drawn.loose, nearby))
    for group in drawn.filled:
        box = bounds(*group)
        if any(overlaps(box, table.box) for table in tables):
            continue
        # Filled boxes are more often a slide's frame than cells.
        with suppress(Doubtful):
            add(ruled_table(*group, box, between(box[1], box[3])), 0.3)
    return tables


# --- Lines ---


def find_rules(
    drawings: Iterable[dict[str, Any]],
) -> tuple[list[Rule], list[Rule], list[Rule], list[Rule]] | None:
    """The level and upright lines, and the level and upright sides of filled boxes.
    `None` for a page that draws too much or too little for a table."""
    level: list[Rule] = []
    upright: list[Rule] = []
    sides: list[Rule] = []
    edges: list[Rule] = []
    items = 0
    for drawing in drawings:
        items += len(drawing["items"])
        if items > MAX_ITEMS:
            return None
        stroked = "s" in drawing["type"]
        for item in drawing["items"]:
            if item[0] == "l" and stroked:
                (x0, y0), (x1, y1) = item[1], item[2]
                x0, x1 = min(x0, x1), max(x0, x1)
                y0, y1 = min(y0, y1), max(y0, y1)
            elif item[0] == "re":
                x0, y0, x1, y1 = item[1]
            else:
                continue
            # Dashes and double lines come in short pieces: `joined` checks the length.
            if y1 - y0 <= min(THIN, x1 - x0):
                level.append(((y0 + y1) / 2, x0, x1))
            elif x1 - x0 <= THIN:
                upright.append(((x0 + x1) / 2, y0, y1))
            elif item[0] == "re":
                (level if stroked else sides).extend(((y0, x0, x1), (y1, x0, x1)))
                (upright if stroked else edges).extend(((x0, y0, y1), (x1, y0, y1)))
    if len(level) + len(sides) < 2:
        return None
    return level, upright, sides, edges


def joined(rules: list[Rule], least: float) -> list[Rule]:
    """Lines drawn in pieces, such as one per cell, as whole lines not under `least`."""
    rules.sort()
    whole: list[Rule] = []
    for group in close_groups(rules, 1.5):
        at = median(rule[0] for rule in group)
        pieces = sorted((start, end) for _, start, end in group)
        start, end = pieces[0]
        for next_start, next_end in pieces[1:]:
            if next_start > end + JOIN:
                whole.append((at, start, end))
                start, end = next_start, next_end
            end = max(end, next_end)
        whole.append((at, start, end))
    return [rule for rule in whole if rule[2] - rule[1] >= least]


def close_groups(rules: Sequence[Rule], most: float) -> Iterator[list[Rule]]:
    """Sorted rules in groups no wider than `most`."""
    group: list[Rule] = []
    for rule in rules:
        if group and rule[0] - group[0][0] > most:
            yield group
            group = []
        group.append(rule)
    if group:
        yield group


def grid_lines(rules: Iterable[Rule]) -> list[float]:
    return [
        median(rule[0] for rule in group)
        for group in close_groups(sorted(rules), DOUBLE)
    ]


def connected(level: Sequence[Rule], upright: Sequence[Rule]) -> list[Group]:
    if len(level) + len(upright) > MAX_RULES:
        return []
    parents = list(range(len(level) + len(upright)))

    def root(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    heights = [rule[0] for rule in level]
    for number, (x, top, bottom) in enumerate(upright, len(level)):
        for index in range(
            bisect_left(heights, top - DOUBLE), bisect_right(heights, bottom + DOUBLE)
        ):
            if level[index][1] - DOUBLE <= x <= level[index][2] + DOUBLE:
                parents[root(index)] = root(number)
    groups: dict[int, Group] = {}
    for index, rule in enumerate([*level, *upright]):
        group = groups.setdefault(root(index), ([], []))
        group[index >= len(level)].append(rule)
    return list(groups.values())


def bounds(level: Sequence[Rule], upright: Sequence[Rule]) -> Box:
    return (
        min(*(rule[1] for rule in level), *(rule[0] for rule in upright)),
        min(*(rule[0] for rule in level), *(rule[1] for rule in upright)),
        max(*(rule[2] for rule in level), *(rule[0] for rule in upright)),
        max(*(rule[0] for rule in level), *(rule[2] for rule in upright)),
    )


def may_be_grid(group: Group) -> bool:
    left, top, right, bottom = bounds(*group)
    columns = len(grid_sides(group[1], left, right)) - 1
    bands = len(grid_sides(group[0], top, bottom)) - 1
    return 2 <= columns <= MAX_COLUMNS and columns * bands <= MAX_CELLS


def grid_sides(rules: Iterable[Rule], start: float, end: float) -> list[float]:
    """The lines of the grid in one direction. A table can be open at its sides, and
    its upright lines can pass the level ones."""
    lines = grid_lines(rules)
    before = [start] * (lines[0] - start > DOUBLE)
    after = [end] * (end - lines[-1] > DOUBLE)
    return before + lines + after


def wide_lines(group: Group) -> list[float]:
    """The heights of the level lines from one side to the other."""
    left, _, right, _ = bounds(*group)
    return grid_lines(
        rule for rule in group[0] if rule[2] - rule[1] > 0.95 * (right - left)
    )


def overlaps(one: Sequence[float], other: Sequence[float]) -> bool:
    return (
        one[0] < other[2]
        and one[2] > other[0]
        and one[1] < other[3]
        and one[3] > other[1]
    )


# --- Text ---


def pieces_of(words: Iterable[Word]) -> list[Piece]:
    """`words` in reading order, cut at line ends and wide gaps."""
    pieces: list[Piece] = []
    current: list[Word] = []
    for word in sorted(words, key=lambda word: word.order):
        if current:
            gap = word.box[0] - current[-1].box[2]
            if (
                word.line != current[-1].line
                or gap > WIDE_GAP * word.size
                or gap < -2 * word.size
            ):
                pieces.append(piece(current))
                current = []
        current.append(word)
    if current:
        pieces.append(piece(current))
    return pieces


def piece(words: Sequence[Word]) -> Piece:
    return Piece(
        tuple(words),
        (
            min(word.box[0] for word in words),
            min(word.box[1] for word in words),
            max(word.box[2] for word in words),
            max(word.box[3] for word in words),
        ),
    )


def text_rows(pieces: Iterable[Piece]) -> list[list[Piece]]:
    """The pieces side by side, from top to bottom and from left to right."""
    rows: list[list[Piece]] = []
    for item in sorted(pieces, key=lambda item: item.middle):
        if rows:
            first = rows[-1][0]
            height = min(first.box[3] - first.box[1], item.box[3] - item.box[1])
            if item.middle - first.middle <= 0.45 * height:
                rows[-1].append(item)
                continue
        rows.append([item])
    return [sorted(row, key=lambda item: item.box[0]) for row in rows]


def cell_text(words: Iterable[Word]) -> str:
    return " ".join(word.text for word in sorted(words, key=lambda word: word.order))


def is_number(text: str) -> bool:
    parts = text.split()
    return bool(parts) and all(NUMBER.fullmatch(part) for part in parts)


def runs_on(one: Piece, following: Piece, room: float) -> bool:
    """Whether the line ended because the next word didn't fit in `room`."""
    word = following.words[0]
    width = one.box[2] - one.box[0]
    return (
        len(one.words) > 1
        and width > SHORT_LINE * one.size
        and not is_number(word.text)
        and width + word.box[2] - word.box[0] + 0.25 * one.size > room
    )


def check_not_crossed(
    words: Iterable[Word], level: Sequence[Rule], upright: Sequence[Rule]
) -> None:
    """Lines go around the words of a table, not through them."""
    level, upright = sorted(level), sorted(upright)
    heights = [rule[0] for rule in level]
    sides = [rule[0] for rule in upright]
    for word in words:
        x0, y0, x1, y1 = word.box
        third = (y1 - y0) / 3
        for rule in level[
            bisect_left(heights, y0 + third) : bisect_right(heights, y1 - third)
        ]:
            if min(rule[2], x1) - max(rule[1], x0) > (x1 - x0) / 3:
                raise Doubtful("a line through a word")
        for rule in upright[bisect_left(sides, x0 + 3) : bisect_right(sides, x1 - 3)]:
            if rule[1] < (y0 + y1) / 2 < rule[2]:
                raise Doubtful("a line through a word")


def check(table: Table, page_size: tuple[float, float], most_empty: float) -> None:
    """Raise `Doubtful` for what is more likely a box, a drawing or a page layout.
    `most_empty` is the share of rows that can have fewer than two cells."""
    width, height = page_size
    left, top, right, bottom = table.box
    if right - left > 0.95 * width and bottom - top > 0.7 * height:
        raise Doubtful("the whole page")
    rows = table.rows
    if len(rows) < 2 or len(rows[0]) < 2:
        raise Doubtful("one row or column")
    if len(rows) * len(rows[0]) < MIN_CELLS:
        raise Doubtful("four cells")
    filled = [sum(map(bool, row)) for row in rows]
    if sum(count >= 2 for count in filled) < max(2, (1 - most_empty) * len(rows)):
        raise Doubtful("few rows with two cells")
    if sum(sum(map(bool, column)) >= 2 for column in zip(*rows, strict=True)) < 2:
        raise Doubtful("one full column")
    if sum(filled) < 0.35 * len(rows) * len(rows[0]):
        raise Doubtful("mostly empty")
    if len(table.words) > MAX_CELL_WORDS * sum(filled):
        raise Doubtful("paragraphs")


def without_empty(rows: Sequence[Sequence[str]]) -> list[list[str]]:
    """The rows and columns that hold text."""
    columns = [
        index for index in range(len(rows[0])) if any(row[index] for row in rows)
    ]
    return [[row[index] for index in columns] for row in rows if any(row)]


# --- Ruled tables ---


def ruled_table(
    level: list[Rule], upright: list[Rule], box: Box, nearby: Sequence[Word]
) -> Table:
    if not may_be_grid((level, upright)):
        raise Doubtful("not a grid")
    left, top, right, bottom = box
    xs, ys = grid_sides(upright, left, right), grid_sides(level, top, bottom)
    columns, bands = len(xs) - 1, len(ys) - 1
    inside = [word for word in nearby if xs[0] - 1 <= word.middle[0] <= xs[-1] + 1]
    if not inside:
        raise Doubtful("no text")
    check_not_crossed(inside, level, upright)
    check_not_labelled(nearby, xs[0], xs[-1])
    ends = merged_cells(level, upright, xs, ys)
    cells: dict[tuple[int, int], list[Word]] = defaultdict(list)
    for word in inside:
        x, y = word.middle
        spot = (
            min(max(bisect_right(ys, y) - 1, 0), bands - 1),
            min(max(bisect_right(xs, x) - 1, 0), columns - 1),
        )
        start, end = ends[spot]
        if word.box[0] < xs[start[1]] - 3 or word.box[2] > xs[end[1] + 1] + 3:
            raise Doubtful("a word over a border")
        cells[start].append(word)
    lines = {spot: text_rows(pieces_of(words)) for spot, words in cells.items()}
    if any(len(row) > 1 for rows in lines.values() for row in rows):
        raise Doubtful("columns inside a cell")
    rows: list[list[str]] = []
    for band in range(bands):
        texts = {
            column: [row[0] for row in lines[band, column]]
            for column in range(columns)
            if (band, column) in lines
        }
        if not texts:
            continue
        spans = {column: ends[band, column][1] for column in texts}
        only = next(iter(texts))
        if not rows and len(texts) == 1 and only and spans[only][1] == only:
            raise Doubtful("a first row with one cell")
        text_height = max(
            sum(item.box[3] - item.box[1] for item in items) for items in texts.values()
        )
        last = max(end[0] for end in spans.values())
        if ys[last + 1] - ys[band] > TALL_ROW * text_height:
            raise Doubtful("a high row")
        rooms = {column: xs[spans[column][1] + 1] - xs[column] - 4 for column in texts}
        if last == band and are_rows(texts, rooms, first=not rows, bands=bands):
            for items in zip(*texts.values(), strict=True):
                row = [""] * columns
                for column, item in zip(texts, items, strict=True):
                    row[column] = cell_text(item.words)
                rows.append(row)
        else:
            row = [""] * columns
            for column in texts:
                row[column] = cell_text(cells[band, column])
            rows.append(row)
    return Table((xs[0], ys[0], xs[-1], ys[-1]), without_empty(rows), inside)


def check_not_labelled(nearby: Iterable[Word], left: float, right: float) -> None:
    """The labels of a chart's axis or a drawing's pins touch it from outside."""
    before = after = 0
    for word in nearby:
        before += 0 <= left - word.box[2] < TOUCHING
        after += 0 <= word.box[0] - right < TOUCHING
    if before > 1 or after > 1:
        raise Doubtful("labels beside it")


def merged_cells(
    level: Sequence[Rule],
    upright: Sequence[Rule],
    xs: Sequence[float],
    ys: Sequence[float],
) -> dict[tuple[int, int], tuple[tuple[int, int], tuple[int, int]]]:
    """For each place in the grid, the first and last place of the cell it is in: two
    places with no line between them are one cell."""
    columns, bands = len(xs) - 1, len(ys) - 1
    beside, below = by_grid_line(upright, xs), by_grid_line(level, ys)
    parents = list(range(columns * bands))

    def root(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for band in range(bands):
        for column in range(columns):
            index = band * columns + column
            if column + 1 < columns and not covers(
                beside[column + 1], ys[band], ys[band + 1]
            ):
                parents[root(index)] = root(index + 1)
            if band + 1 < bands and not covers(
                below[band + 1], xs[column], xs[column + 1]
            ):
                parents[root(index)] = root(index + columns)
    groups: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for index in range(columns * bands):
        groups[root(index)].append(divmod(index, columns))
    ends: dict[tuple[int, int], tuple[tuple[int, int], tuple[int, int]]] = {}
    for places in groups.values():
        start = min(place[0] for place in places), min(place[1] for place in places)
        end = max(place[0] for place in places), max(place[1] for place in places)
        if (end[0] - start[0] + 1) * (end[1] - start[1] + 1) != len(places):
            raise Doubtful("a cell that isn't a box")
        ends |= dict.fromkeys(places, (start, end))
    return ends


def by_grid_line(rules: Iterable[Rule], lines: Sequence[float]) -> list[list[Rule]]:
    found: list[list[Rule]] = [[] for _ in lines]
    for rule in rules:
        index = bisect_left(lines, rule[0])
        near = [i for i in (index - 1, index) if 0 <= i < len(lines)]
        found[min((abs(lines[i] - rule[0]), i) for i in near)[1]].append(rule)
    return found


def covers(rules: Iterable[Rule], start: float, end: float) -> bool:
    return any(
        min(rule[2], end) - max(rule[1], start) >= COVERED * (end - start)
        for rule in rules
    )


def are_rows(
    texts: dict[int, list[Piece]], rooms: dict[int, float], first: bool, bands: int
) -> bool:
    """Whether the lines of text between two level lines are rows of their own, as in
    a table ruled only under its header, and not cells whose text runs on."""
    if len(texts) < 2 or max(map(len, texts.values())) < 2:
        return False
    heights = [[item.middle for item in items] for items in texts.values()]
    level = all(
        len(other) == len(heights[0])
        and all(abs(a - b) < 3 for a, b in zip(other, heights[0], strict=True))
        for other in heights[1:]
    )
    numbers = any(
        len(items) > 1 and all(is_number(cell_text(item.words)) for item in items)
        for items in texts.values()
    )
    running = sum(
        any(runs_on(one, two, rooms[column]) for one, two in pairwise(items))
        for column, items in texts.items()
    )
    if not level:
        broken = sum(len(items) > 1 for items in texts.values()) - running
        if numbers or (broken > 1 and bands <= 3 and max(map(len, heights)) > 3):
            raise Doubtful("rows that don't line up")
        return False
    if numbers:
        return True
    return not first and (
        not running or (len(heights[0]) > 2 and len(texts) > 2 * running)
    )


# --- Open tables ---


def same_width(level: Iterable[Rule]) -> list[tuple[float, float, list[float]]]:
    """Three or more level lines that start and end at the same places."""
    groups: dict[tuple[float, float], list[Rule]] = defaultdict(list)
    for rule in sorted(level):
        if rule[2] - rule[1] < MIN_OPEN_WIDTH:
            continue
        for (left, right), rules in groups.items():
            if abs(left - rule[1]) <= JOIN and abs(right - rule[2]) <= JOIN:
                rules.append(rule)
                break
        else:
            groups[rule[1], rule[2]].append(rule)
    return [
        (left, right, heights)
        for (left, right), rules in groups.items()
        if len(heights := grid_lines(rules)) >= 3
    ]


def open_areas(
    heights: Sequence[float], words: Iterable[Word]
) -> Iterator[tuple[float, float]]:
    """The first and last line of each run of bands that read as rows of cells: two
    tables of the same width have text or a caption between them."""
    pieces = pieces_of(words)
    bands = [
        text_rows(item for item in pieces if top <= item.middle <= bottom)
        for top, bottom in pairwise(heights)
    ]
    start = 0
    while start < len(bands):
        end = start
        while end < len(bands) and (
            sum(len(row) > 1 for row in bands[end]) * 2 >= len(bands[end]) > 0
            or (end > start and len(bands[end]) == 1)
        ):
            end += 1
        if end - start >= 2:
            yield heights[start], heights[end]
        start = max(end, start + 1)


def boxed_open_table(group: Group, box: Box, nearby: Sequence[Word]) -> Table:
    """A table whose upright lines don't separate all its columns."""
    level, upright = group
    left, _, right, _ = box
    heights = wide_lines(group)
    if len(heights) < 3:
        raise Doubtful("few level lines")
    check_not_labelled(nearby, left, right)
    table = open_table((left, heights[0], right, heights[-1]), level, nearby, upright)
    if sum(map(bool, table.rows[0])) < 2 and not any(
        left + DOUBLE < rule[0] < right - DOUBLE for rule in upright
    ):
        raise Doubtful("boxes under each other")
    return table


def open_table(
    box: Box,
    level: Iterable[Rule],
    nearby: Iterable[Word],
    upright: Sequence[Rule] = (),
) -> Table:
    left, top, right, bottom = box
    words = [word for word in nearby if left - 3 <= word.middle[0] <= right + 3]
    inside = [word for word in words if top <= word.middle[1] <= bottom]
    rules = [
        rule
        for rule in level
        if top - DOUBLE <= rule[0] <= bottom + DOUBLE
        and rule[1] >= left - DOUBLE
        and rule[2] <= right + DOUBLE
    ]
    check_not_crossed(inside, rules, upright)
    whole = 0.95 * (right - left)
    wide = grid_lines(rule for rule in rules if rule[2] - rule[1] > whole)
    partial = [rule for rule in rules if rule[2] - rule[1] <= whole]
    pieces = pieces_of(inside)
    bands = [
        band
        for above, below in pairwise(wide)
        if (band := text_rows(it for it in pieces if above <= it.middle <= below))
    ]
    if len(bands) < 2:
        raise Doubtful("one band")
    check_spacing(bands)
    columns = open_columns(bands)
    if len(columns) > MAX_COLUMNS or len(columns) * sum(map(len, bands)) > MAX_CELLS:
        raise Doubtful("too many cells")
    if any(start + 2 < rule[0] < end - 2 for rule in upright for start, end in columns):
        raise Doubtful("a line through a column")
    header, *body = bands
    extra = rows_below(bottom, words, columns, bands)
    if extra:
        body.append(extra)
        inside += [word for row in extra for item in row for word in item.words]
        box = (left, top, right, max(item.box[3] for item in extra[-1]))
    if len(header) > MAX_HEADER_ROWS or has_numbers_under(header, columns):
        body.insert(0, header)
        rows = []
    else:
        rows = header_rows(header, columns, partial)
    for band in body:
        rows += body_rows(band, columns)
    texts = [[cell_text(cell) for cell in row] for row in rows]
    return Table(box, without_empty(texts), inside)


def check_spacing(bands: Iterable[Sequence[Sequence[Piece]]]) -> None:
    for one, two in pairwise(row for band in bands for row in band):
        distance = two[0].middle - one[0].middle
        height = max(item.box[3] - item.box[1] for item in (*one, *two))
        if distance > TALL_ROW * height:
            raise Doubtful("a high row")
        if distance < CLOSE_ROWS * min(item.size for item in (*one, *two)):
            raise Doubtful("rows that overlap")


def open_columns(
    bands: Sequence[Sequence[Sequence[Piece]]],
) -> list[tuple[float, float]]:
    """Where the columns start and end: the text of the fullest rows, header apart."""
    rows = [row for band in bands[1:] for row in band]
    most = max(len(row) for row in rows)
    if most < 2:
        raise Doubtful("one row or column")
    columns: list[tuple[float, float]] = []
    for start, end in sorted(
        (item.box[0], item.box[2])
        for row in rows
        if len(row) >= max(2, most - 1)
        for item in row
    ):
        if columns and start <= columns[-1][1] + 1:
            columns[-1] = columns[-1][0], max(columns[-1][1], end)
        else:
            columns.append((start, end))
    if len(columns) < most:
        raise Doubtful("columns that overlap")
    return columns


def rows_below(
    bottom: float,
    words: Iterable[Word],
    columns: Sequence[tuple[float, float]],
    bands: Sequence[Sequence[Sequence[Piece]]],
) -> list[list[Piece]]:
    """The rows under the last line, in a table without a line at its end."""
    middles = [row[0].middle for band in bands for row in band]
    pitch = median(b - a for a, b in pairwise(middles))
    previous = middles[-1]
    found: list[list[Piece]] = []
    for row in text_rows(pieces_of(word for word in words if word.middle[1] > bottom)):
        over = [touched(item, columns) for item in row]
        if (
            row[0].middle - previous > 1.8 * pitch
            or len(row) < max(2, len(columns) - 1)
            or any(len(places) != 1 for places in over)
            or len({places[0] for places in over}) < len(row)
        ):
            break
        found.append(row)
        previous = row[0].middle
    return found


def touched(item: Piece, columns: Sequence[tuple[float, float]]) -> list[int]:
    return [
        index
        for index, (start, end) in enumerate(columns)
        if item.box[0] < end + 1 and item.box[2] > start - 1
    ]


def in_columns(
    row: Iterable[Piece], columns: Sequence[tuple[float, float]]
) -> list[tuple[Piece, list[int]]]:
    """Each piece of a row with the columns it is over. One that joined the texts of
    neighbouring columns is cut at the gaps between them."""
    found = []
    for item in row:
        over = touched(item, columns)
        if not over:
            middle = (item.box[0] + item.box[2]) / 2
            distances = [abs(sum(column) / 2 - middle) for column in columns]
            over = [distances.index(min(distances))]
        if len(over) > 1:
            parts = cut(item, len(over))
            places = [touched(part, columns) for part in parts]
            if places == [[index] for index in over]:
                found += list(zip(parts, places, strict=True))
                continue
        found.append((item, over))
    return found


def cut(item: Piece, parts: int) -> list[Piece]:
    """`item` cut at its `parts - 1` widest gaps, if they are wider than the others."""
    gaps = sorted(
        (
            (two.box[0] - one.box[2], index)
            for index, (one, two) in enumerate(pairwise(item.words), 1)
        ),
        reverse=True,
    )
    cuts, rest = gaps[: parts - 1], gaps[parts - 1 :]
    if (
        len(cuts) < parts - 1
        or cuts[-1][0] < COLUMN_GAP * item.size
        or (rest and cuts[-1][0] < 1.3 * rest[0][0])
    ):
        return [item]
    places = [0, *sorted(index for _, index in cuts), len(item.words)]
    return [piece(item.words[start:end]) for start, end in pairwise(places)]


def has_numbers_under(
    band: Sequence[Sequence[Piece]], columns: Sequence[tuple[float, float]]
) -> bool:
    """Whether a column has two numbers under each other, as rows of values do."""
    numbers = Counter(
        index
        for row in band
        for item in row
        if is_number(cell_text(item.words))
        for index in touched(item, columns)
    )
    return any(count > 1 for count in numbers.values())


def header_rows(
    band: Sequence[Sequence[Piece]],
    columns: Sequence[tuple[float, float]],
    partial: Sequence[Rule],
) -> list[list[list[Word]]]:
    """The rows above the first line. Lines of one title are joined; a title over
    several columns goes in the first of them, in a row of its own."""
    rows: list[list[list[Word]]] = []
    grouped = False
    for number, row in enumerate(band):
        cells: list[list[Word]] = [[] for _ in columns]
        for item, found in in_columns(row, columns):
            over = found
            if number + 1 < len(band):
                over = titled(item, found, columns, partial, row, band[number + 1])
                grouped = grouped or len(over) > 1
            if cells[over[0]]:
                raise Doubtful("two texts in one cell")
            cells[over[0]] = list(item.words)
        rows.append(cells)
    if grouped:
        return rows
    return [[[word for row in rows for word in row[i]] for i in range(len(columns))]]


def titled(
    item: Piece,
    over: list[int],
    columns: Sequence[tuple[float, float]],
    partial: Sequence[Rule],
    row: Sequence[Piece],
    following: Sequence[Piece],
) -> list[int]:
    """The columns a title of the header is for: those of the short line under it, or
    those it is centred over."""
    middle = (item.box[0] + item.box[2]) / 2
    for at, start, end in partial:
        if 0 < at - item.middle < 2 * item.size and start <= middle <= end:
            return [
                index
                for index, column in enumerate(columns)
                if start - 3 <= sum(column) / 2 <= end + 3
            ] or over
    first, last = over[0], over[-1]
    beside = {
        index for other in row if other != item for index in touched(other, columns)
    }
    under = {index for other in following for index in touched(other, columns)}
    centred = [
        list(range(start, end + 1))
        for start in range(first + 1)
        for end in range(last, len(columns))
        if end > start
        and abs((columns[start][0] + columns[end][1]) / 2 - middle) < 3
        and beside.isdisjoint(range(start, end + 1))
        and under.issuperset(range(start, end + 1))
    ]
    if len(centred) > 1 or (centred and len(over) == 1):
        raise Doubtful("a title over unclear columns")
    return centred[0] if centred else over


def body_rows(
    band: Sequence[Sequence[Piece]], columns: Sequence[tuple[float, float]]
) -> list[list[list[Word]]]:
    rows: list[dict[int, Piece]] = []
    for row in band:
        cells: dict[int, Piece] = {}
        for item, over in in_columns(row, columns):
            # A heading over the rows that follow it can be wide.
            if len(over) > 1 and (len(row) > 1 or over[0]):
                raise Doubtful("a text over two columns")
            if over[0] in cells:
                raise Doubtful("two texts in one cell")
            cells[over[0]] = item
        rows.append(cells)
    running = 0
    for one, two in pairwise(rows):
        on = [
            index
            for index, item in two.items()
            if index in one
            and runs_on(one[index], item, columns[index][1] - columns[index][0])
        ]
        # Fewer texts that all run on from the row above are the rest of that row.
        if len(on) == len(two) < len(one) or (0 not in two and len(two) == 1):
            raise Doubtful("a text that runs on")
        running += any(two[index].words[0].text[:1].islower() for index in on)
    if running > 1 and running * 5 > len(rows):
        raise Doubtful("a text that runs on")
    return [
        [
            list(cells[index].words) if index in cells else []
            for index in range(len(columns))
        ]
        for cells in rows
    ]
