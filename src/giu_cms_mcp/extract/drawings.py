"""Signs of a vector drawing on a PDF page (T144), one part of the rule in `visuals.py`:
a page with only these signs is `maybe`.

A PDF draws table lines, coloured boxes and slide decoration with the same commands as
diagrams and plots, so `drawing_pages` looks for what only a drawing has:

- arrowheads at the end of lines;
- several slanted or curved strokes over a real area (plots, trees, diamonds);
- small symbols with a wire on two opposite sides (circuits, block diagrams);
- many small marks spread over an area (scatter plots, text drawn as outlines);
- bars of one width standing on one line with different heights.

Straight lines and boxes (with rounded or cut corners too), page backgrounds, bullets,
and shapes at the same place on many pages (a template's corner or logo) don't count. A
diagram made only of large boxes and straight lines looks like a table, so it isn't
found.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

type Box = tuple[float, float, float, float]

# Lengths are in points (1/72 inch).
STRAIGHT = 1.0
THIN = 3.0
TOUCH = 4.0
MAX_ARROWHEAD = 16.0
MIN_STROKE = 18.0
MIN_SIDE = 36.0
MIN_AREA_SHARE = 0.015
BACKGROUND_SHARE = 0.8
# Eight corner curves and the sides between them, some drawn in two parts.
MAX_BOX_ITEMS = 16

# The size of a circuit symbol, and how far from its corners a wire meets its side.
MIN_SYMBOL = 6.0
MAX_SYMBOL = 60.0
CORNER_GAP = 3.0
MIN_WIRE = 5.0
# In one grid cell. A bound for crafted pages.
MAX_WIRE_ENDS = 100

MIN_ARROWS = 2
MIN_SYMBOLS = 2
MIN_SLANTED = 8
MIN_MARKS = 30
MIN_MARK_PLACES = 10
MIN_BARS = 4

# A shape at the same place on this share of the pages, and on at least `MIN_REPEATS`
# of them, belongs to the template.
REPEAT_SHARE = 0.3
MIN_REPEATS = 3


@dataclass(frozen=True)
class Shape:
    """One drawn path. `slanted` counts its slanted and curved segments; it is 0 for
    a filled upright rectangle, the only other kind kept."""

    box: Box
    slanted: int


@dataclass(frozen=True)
class PageShapes:
    area: float
    shapes: tuple[Shape, ...]
    # The boxes of strokes that can be the shaft of an arrow.
    shafts: tuple[Box, ...]
    # How many small symbols have a wire on two opposite sides.
    symbols: int = 0


def page_shapes(area: float, drawings: Iterable[dict[str, Any]]) -> PageShapes:
    """What `drawing_pages` needs of a page of `area` square points and its
    `Page.get_cdrawings()`."""
    shapes: list[Shape] = []
    shafts: list[Box] = []
    symbols: set[Box] = set()
    for drawing in drawings:
        items = drawing["items"]
        x0, y0, x1, y1 = drawing["rect"]
        box = (x0, y0, x1, y1)
        filled = "f" in drawing["type"]
        slanted = 0 if is_box(items, box) else sum(map(is_slanted, items))
        if (slanted or is_closed(items)) and MIN_SYMBOL <= min(x1 - x0, y1 - y0) <= max(
            x1 - x0, y1 - y0
        ) <= MAX_SYMBOL:
            symbols.add((round(x0), round(y0), round(x1), round(y1)))
        if slanted:
            shapes.append(Shape(box, slanted))
            if not filled:
                shafts.append(box)
        elif filled and len(items) == 1 and items[0][0] == "re":
            shapes.append(Shape(box, 0))
            if min(x1 - x0, y1 - y0) <= THIN:
                shafts.append(box)
        else:
            shafts += [segment_box(*item[1:3]) for item in items if item[0] == "l"]
    return PageShapes(area, tuple(shapes), tuple(shafts), count_wired(symbols, shafts))


def drawing_pages(pages: Sequence[PageShapes]) -> list[bool]:
    """For each page, whether it holds a drawing."""
    places = Counter(
        place for page in pages for place in {place_of(shape) for shape in page.shapes}
    )
    template = max(MIN_REPEATS, REPEAT_SHARE * len(pages))
    return [
        has_drawing(
            page,
            [shape for shape in page.shapes if places[place_of(shape)] < template],
        )
        for page in pages
    ]


def has_drawing(page: PageShapes, shapes: Iterable[Shape]) -> bool:
    strokes: list[Shape] = []
    marks: list[Box] = []
    bars: list[Box] = []
    for shape in shapes:
        x0, y0, x1, y1 = shape.box
        if (x1 - x0) * (y1 - y0) > BACKGROUND_SHARE * page.area:
            continue
        longest = max(x1 - x0, y1 - y0)
        if not shape.slanted:
            bars.append(shape.box)
        elif longest >= MIN_STROKE:
            strokes.append(shape)
        elif longest <= MAX_ARROWHEAD:
            marks.append(shape.box)
    return (
        (
            sum(shape.slanted for shape in strokes) >= MIN_SLANTED
            and covers_area([shape.box for shape in strokes], page.area)
        )
        or count_arrows(marks, page.shafts) >= MIN_ARROWS
        or page.symbols >= MIN_SYMBOLS
        or are_scattered(marks, page.area)
        or are_bars(bars)
    )


def place_of(shape: Shape) -> tuple[int, ...]:
    return (*(round(value / 2) for value in shape.box), shape.slanted)


def segment_box(start: Sequence[float], end: Sequence[float]) -> Box:
    return (
        min(start[0], end[0]),
        min(start[1], end[1]),
        max(start[0], end[0]),
        max(start[1], end[1]),
    )


def is_slanted(item: Sequence[Any]) -> bool:
    """Whether a path item is a curve or a line that is neither level nor upright."""
    if item[0] == "c":
        return True
    if item[0] == "l":
        (x0, y0), (x1, y1) = item[1:3]
    elif item[0] == "qu":
        (x0, y0), (x1, y1) = item[1][:2]
    else:
        return False
    return bool(abs(x1 - x0) > STRAIGHT and abs(y1 - y0) > STRAIGHT)


def is_closed(items: Sequence[Sequence[Any]]) -> bool:
    """Whether a path without slanted parts is an outline, not a line."""
    return items[0][0] == "re" or len(items) >= 4


def is_box(items: Sequence[Sequence[Any]], box: Box) -> bool:
    """A box with rounded or cut corners, at most two pieces a corner. A circle, or the
    half circle of a logic gate, isn't one."""
    # Plots have thousands of short strokes: most are ruled out by their length.
    if not 2 <= len(items) <= MAX_BOX_ITEMS:
        return False
    corners = [item for item in items if is_slanted(item)]
    if not corners or len(corners) > 8 or len(corners) == len(items):
        return False
    # A slanted `qu` is four sides, such as a diamond, not a corner.
    if any(item[0] == "qu" for item in corners):
        return False
    x0, y0, x1, y1 = box
    short, long = sorted((x1 - x0, y1 - y0))
    largest = 0.0
    for item in corners:
        start, end = item[1], item[4] if item[0] == "c" else item[2]
        size = max(abs(end[0] - start[0]), abs(end[1] - start[1]))
        reach = short / (2 if item[0] == "c" else 4) + STRAIGHT
        if size > reach or any(
            min(x - x0, x1 - x) > reach or min(y - y0, y1 - y) > reach
            for x, y in (start, end)
        ):
            return False
        largest = max(largest, size)
    return largest < 0.45 * short or (len(corners) >= 4 and long >= 1.5 * short)


def covers_area(boxes: Sequence[Box], page_area: float) -> bool:
    width = max(box[2] for box in boxes) - min(box[0] for box in boxes)
    height = max(box[3] for box in boxes) - min(box[1] for box in boxes)
    return (
        min(width, height) >= MIN_SIDE and width * height >= MIN_AREA_SHARE * page_area
    )


def count_arrows(heads: Iterable[Box], shafts: Iterable[Box]) -> int:
    """How many of `heads` are at the end of a shaft. The ends are looked up in a
    grid, so a plot with thousands of marks and lines stays cheap."""
    ends = set()
    for x0, y0, x1, y1 in shafts:
        if max(x1 - x0, y1 - y0) >= MAX_ARROWHEAD:
            # The box doesn't say which diagonal the line follows.
            ends |= {cell(x0, y0), cell(x1, y1), cell(x0, y1), cell(x1, y0)}
    count = 0
    for x0, y0, x1, y1 in heads:
        left, top = cell(x0, y0)
        right, bottom = cell(x1, y1)
        count += any(
            (column, row) in ends
            for column in range(left - 1, right + 2)
            for row in range(top - 1, bottom + 2)
        )
    return count


def count_wired(symbols: Iterable[Box], lines: Iterable[Box]) -> int:
    """How many of `symbols` have a line ending at two opposite sides, away from the
    corners, where a table's lines meet its cells."""
    ends: dict[tuple[str, int, int], list[tuple[float, float]]] = {}

    def add(end: str, x: float, y: float) -> None:
        places = ends.setdefault((end, *cell(x, y)), [])
        if len(places) < MAX_WIRE_ENDS:
            places.append((x, y))

    for x0, y0, x1, y1 in lines:
        if y1 - y0 <= STRAIGHT and x1 - x0 >= MIN_WIRE:
            add("left", x0, y0)
            add("right", x1, y0)
        elif x1 - x0 <= STRAIGHT and y1 - y0 >= MIN_WIRE:
            add("top", x0, y0)
            add("bottom", x0, y1)

    def meets(end: str, x0: float, y0: float, x1: float, y1: float) -> bool:
        left, top = cell(x0, y0)
        right, bottom = cell(x1, y1)
        return any(
            x0 <= x <= x1 and y0 <= y <= y1
            for column in range(left, right + 1)
            for row in range(top, bottom + 1)
            for x, y in ends.get((end, column, row), ())
        )

    near, gap = TOUCH / 2, CORNER_GAP
    return sum(
        (
            meets("right", x0 - near, y0 + gap, x0 + near, y1 - gap)
            and meets("left", x1 - near, y0 + gap, x1 + near, y1 - gap)
        )
        or (
            meets("bottom", x0 + gap, y0 - near, x1 - gap, y0 + near)
            and meets("top", x0 + gap, y1 - near, x1 - gap, y1 + near)
        )
        for x0, y0, x1, y1 in symbols
    )


def cell(x: float, y: float) -> tuple[int, int]:
    return int(x // TOUCH), int(y // TOUCH)


def are_scattered(marks: Sequence[Box], page_area: float) -> bool:
    """Many marks at many different places both across and down, unlike bullets."""
    return (
        len(marks) >= MIN_MARKS
        and len({round(mark[0] / TOUCH) for mark in marks}) >= MIN_MARK_PLACES
        and len({round(mark[1] / TOUCH) for mark in marks}) >= MIN_MARK_PLACES
        and covers_area(marks, page_area)
    )


def are_bars(boxes: Iterable[Box]) -> bool:
    heights: dict[tuple[int, int], set[int]] = {}
    for x0, y0, x1, y1 in boxes:
        if x1 - x0 > THIN and y1 - y0 > THIN:
            foot = (round(y1), round(x1 - x0))
            heights.setdefault(foot, set()).add(round(y1 - y0))
    return any(len(found) >= MIN_BARS for found in heights.values())
