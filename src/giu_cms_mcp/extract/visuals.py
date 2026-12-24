"""Which pages of a PDF show something their text can't carry (T145, D07).

One rule for every faculty, used twice. The text extraction asks only about the lines
and shapes a page draws (`drawing_levels`), which costs no rendering, so a new file's
first reply can already point to them. The background work (`worker.visuals`) asks
about the pictures as well (`page_level`, called by `pdf_visuals`) and decides which
pages `read_file` shows.

- `important`: the page shows a diagram, plot, circuit, structure or picture that means
  something. Its image is attached to the page's text.
- `maybe`: only the weaker signs were found, some of them by `drawings.py`, or a
  picture of text that OCR leaves unread, such as a small screenshot of code or an
  equation. The page is listed, not attached.
- `none`: text, tables, boxes, bullets, logos and other decoration.

What the same file repeats on many pages (a logo, a template's lines) is ignored.
Lengths are in points, sizes of picture parts in pixels of a page drawn `CROP_SIDE`
high or wide. The limits come from labelled pages of real lectures in ten fields; the
results are in docs/tasks/T145-lecture-images-with-text.md.
"""

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import cv2
import numpy as np
import pymupdf
from numpy.typing import NDArray

from giu_cms_mcp.extract import drawings as signs
from giu_cms_mcp.extract.embedded import is_read_on

Level = Literal["none", "maybe", "important"]
Box = tuple[float, float, float, float]
Key = tuple[Any, ...]
Pixels = NDArray[np.uint8]
# Whether OCR reads an image of the page (a `get_image_info` entry).
type IsRead = Callable[[pymupdf.Page, dict[str, Any]], bool]

# A page that draws more than this holds a plot, a map or a technical drawing. Its
# shapes aren't looked at one by one.
HEAVY_CONTENT_BYTES = 500_000
HEAVY_PATHS = 1_500
# On this share of the file's pages, and at least 3, a shape belongs to the template.
REPEATED_SHARE = 0.2
REPEATED_PAGES = 3

# A picture smaller than this on the page, or in its own pixels, is an icon.
MIN_PICTURE_SHARE = 0.012
MIN_PICTURE_PIXELS = 60
MIN_PICTURE_WIDTH = 40
MIN_PICTURE_HEIGHT = 25
MAX_PICTURES = 12
MIN_CROP = 20
# A picture with this many of the page's own words on it is a background or a scan
# with a text layer.
WORDS_ON_PICTURE = 3
# How far a picture may stick out of the one that hides it.
HIDDEN_MARGIN = 2.0
CROP_SIDE = 1100
# Pictures this close, with the same edges, are one picture saved in strips.
STRIP_GAP = 1.5

# Shapes this close on all four sides are one shape drawn twice (fill and outline).
SAME_SHAPE = 6
MAX_COMPARED = 80


@dataclass(frozen=True, slots=True)
class Shape:
    """One drawn path: its box and what it is made of."""

    box: Box
    curves: int
    lines: int
    # Lines clearly off the horizontal and vertical, and their total length.
    slanted: int
    slanted_length: float
    # Lines a little off, as in the small steps of a curve drawn with lines.
    tilted: int
    # Rectangles and quads.
    rects: int


@dataclass(frozen=True, slots=True)
class PageShapes:
    width: float
    height: float
    shapes: list[tuple[Key, Shape]]
    # What `drawings.py` keeps of the page, or `None` when it draws too much.
    signs: signs.PageShapes | None

    @property
    def heavy(self) -> bool:
        return self.signs is None


@dataclass(frozen=True, slots=True)
class Picture:
    key: Key
    box: Box
    # Share of the page's area.
    share: float
    width_px: int
    height_px: int
    # OCR reads it, so the page's stored text has its text.
    read: bool


@dataclass(frozen=True, slots=True)
class ShapeCounts:
    boxes: int
    lines: int
    # Arrow heads and dots, without those lined up in a column (bullets).
    tips: int
    dots: int
    # Every arrow head, lined up or not.
    all_tips: int
    ellipses: int
    slants: int
    long_slants: int
    outlines: int
    curves: int
    large_curves: int


@dataclass(frozen=True, slots=True)
class PictureFeatures:
    share: float
    # Colours that cover more than 0.2% of the picture, the share of the most common
    # one and of strong colours.
    colours: int
    background: float
    colourful: float
    # Share of the ink in letter-sized parts, and in large parts that are not straight
    # horizontal or vertical strokes (table and frame lines).
    text_ink: float
    free_ink: float
    small_parts: int
    large_parts: int


# Lines and shapes ----------------------------------------------------------------


def page_shapes(
    width: float, height: float, drawings: list[dict[str, Any]] | None
) -> PageShapes:
    """`drawings` is the page's `get_cdrawings()`, or `None` when it draws too much to
    be read."""
    if drawings is None or len(drawings) > HEAVY_PATHS:
        return PageShapes(width, height, [], None)
    return PageShapes(
        width,
        height,
        [read_shape(path) for path in drawings],
        signs.page_shapes(width * height, drawings),
    )


def read_shape(path: dict[str, Any]) -> tuple[Key, Shape]:
    curves = lines = slanted = tilted = rects = 0
    length = 0.0
    for item in path["items"]:
        if item[0] == "c":
            curves += 1
        elif item[0] == "l":
            lines += 1
            (x0, y0), (x1, y1) = item[1], item[2]
            dx, dy = abs(x1 - x0), abs(y1 - y0)
            if dx > 3 and dy > 3:
                slanted += 1
                length += (dx * dx + dy * dy) ** 0.5
            elif dx > 0.8 and dy > 0.8:
                tilted += 1
        else:
            rects += 1
    box: Box = tuple(path["rect"])
    key = ("shape", rounded(box), len(path["items"]))
    return key, Shape(box, curves, lines, slanted, length, tilted, rects)


def rounded(box: Box) -> tuple[int, ...]:
    return tuple(round(side / 4) for side in box)


def count_shapes(
    shapes: Iterable[Shape], page_width: float, page_height: float
) -> ShapeCounts:
    boxes: list[Box] = []
    ellipses: list[Box] = []
    tips: list[Box] = []
    dots: list[Box] = []
    lines = slants = long_slants = outlines = curves = large_curves = 0
    for shape in shapes:
        width, height = shape.box[2] - shape.box[0], shape.box[3] - shape.box[1]
        long, short = max(width, height), min(width, height)
        straight = not shape.slanted
        if (
            long > 0.9 * max(page_width, page_height)
            and shape.rects
            and not shape.curves
            and straight
        ):
            continue  # The page's background.
        if shape.rects and not shape.curves and not shape.lines:
            if long > 14:
                if short > 8:
                    boxes.append(shape.box)
                else:
                    lines += 1
            continue
        if shape.curves > 40 or (shape.curves >= 6 and long < 14):
            # A round dot, or letters drawn as shapes.
            if 2 < long < 14 and shape.curves <= 32 and not shape.lines:
                dots.append(shape.box)
            continue
        if long < 14 and short > 1.2:
            if is_tip(shape):
                tips.append(shape.box)
            elif shape.curves in (4, 5) and not shape.lines:
                dots.append(shape.box)
            continue
        if not shape.lines and shape.curves in (4, 5, 8, 12) and short >= 8:
            ellipses.append(shape.box)
            continue
        if shape.curves > shape.lines and short > 25 and long > 60:
            large_curves += 1
        if shape.slanted_length > 60:
            long_slants += 1
        if straight and shape.tilted < 3 and shape.curves <= 8 and shape.lines <= 12:
            if not shape.curves and short <= 2:
                lines += 1
            elif short > 8:
                if not shape.curves or shape.lines >= 2 or shape.curves in (4, 5):
                    boxes.append(shape.box)
                else:
                    curves += 1
        elif shape.slanted_length > 18:
            if shape.slanted + shape.tilted >= 6:
                outlines += 1
            else:
                slants += 1
        elif shape.tilted >= 6 and long > 30:
            outlines += 1
        elif shape.curves and short > 8:
            curves += 1
    return ShapeCounts(
        boxes=count_different(boxes),
        lines=lines,
        tips=count_free(tips, 4),
        dots=count_free(dots, 3),
        all_tips=count_different(tips),
        ellipses=count_different(ellipses),
        slants=slants,
        long_slants=long_slants,
        outlines=outlines,
        curves=curves,
        large_curves=large_curves,
    )


def is_tip(shape: Shape) -> bool:
    """Whether a small shape can be the head of an arrow."""
    if not shape.curves:
        return 2 <= shape.lines <= 4 and bool(shape.slanted or shape.tilted)
    return (
        shape.curves <= 4 and shape.lines <= 2 and (shape.curves < 4 or shape.lines > 0)
    )


def count_free(boxes: list[Box], column: int) -> int:
    """How many of `boxes` are not in a column of at least `column` boxes with the same
    left edge, as bullets are."""
    lefts = Counter(round(box[0] / 3) for box in boxes)
    return sum(1 for box in boxes if lefts[round(box[0] / 3)] < column)


def count_different(boxes: list[Box]) -> int:
    different: list[Box] = []
    for box in boxes[:MAX_COMPARED]:
        if not any(
            all(abs(a - b) < SAME_SHAPE for a, b in zip(box, other, strict=True))
            for other in different
        ):
            different.append(box)
    return len(different)


def shapes_level(counts: ShapeCounts) -> Level:
    straight = counts.boxes + counts.lines
    if (
        (counts.tips >= 2 and straight >= 2)
        or counts.outlines
        or counts.slants >= 4
        or (counts.curves >= 3 and straight and counts.tips)
        or (counts.dots >= 6 and counts.boxes >= 2)
    ):
        return "important"
    if (
        counts.long_slants
        or counts.large_curves
        or counts.ellipses >= 6
        or (counts.all_tips >= 2 and straight >= 2)
        or counts.lines >= 60
    ):
        return "maybe"
    return "none"


def drawing_levels(pages: Sequence[PageShapes]) -> list[Level]:
    """The level of each page of a file by its lines and shapes alone."""
    repeated = repeated_keys([{key for key, _ in page.shapes} for page in pages])
    levels = [drawing_level(page, repeated) for page in pages]
    read = [index for index, page in enumerate(pages) if not page.heavy]
    found = signs.drawing_pages([page.signs for page in pages if page.signs])
    for index, has_signs in zip(read, found, strict=True):
        if has_signs and levels[index] == "none":
            levels[index] = "maybe"
    return levels


def drawing_level(page: PageShapes, repeated: set[Key]) -> Level:
    if page.heavy:
        return "important"
    own = [shape for key, shape in page.shapes if key not in repeated]
    return shapes_level(count_shapes(own, page.width, page.height))


def repeated_keys(pages: Sequence[set[Key]]) -> set[Key]:
    """What the file's template repeats: the keys found on many of `pages`."""
    limit = max(REPEATED_PAGES, REPEATED_SHARE * len(pages))
    counts = Counter(key for page in pages for key in page)
    return {key for key, count in counts.items() if count >= limit}


# Pictures ------------------------------------------------------------------------


def page_pictures(
    page: pymupdf.Page, is_read: IsRead = is_read_on, area: float | None = None
) -> list[Picture]:
    """The pictures the page shows, in drawing order. Their share is of `area`, the
    page's own if not given."""
    pictures = []
    area = area or page.rect.get_area() or 1
    # Not `xrefs=True`, which decodes every picture the page could use: LibreOffice
    # gives each slide all the pictures of its deck.
    for info in page.get_image_info(hashes=True):
        shown = pymupdf.Rect(info["bbox"]) * page.rotation_matrix & page.rect
        if shown.is_empty:
            continue
        box: Box = tuple(shown)
        pictures.append(
            Picture(
                key=("picture", info["digest"], rounded(box)),
                box=box,
                share=shown.get_area() / area,
                width_px=info["width"],
                height_px=info["height"],
                read=is_read(page, info),
            )
        )
    return pictures


def candidate_pictures(pictures: list[Picture], repeated: set[Key]) -> list[Picture]:
    """The pictures worth looking at: not repeated by the template, not too small, each
    place once, at most `MAX_PICTURES`."""
    own = [picture for picture in pictures if picture.key not in repeated]
    places = set()
    candidates = []
    for picture in join_strips(own):
        place = rounded(picture.box)
        if place not in places and not is_small(picture):
            places.add(place)
            candidates.append(picture)
    return candidates[:MAX_PICTURES]


def is_small(picture: Picture) -> bool:
    x0, y0, x1, y1 = picture.box
    return (
        picture.share < MIN_PICTURE_SHARE
        or min(picture.width_px, picture.height_px) < MIN_PICTURE_PIXELS
        or x1 - x0 < MIN_PICTURE_WIDTH
        or y1 - y0 < MIN_PICTURE_HEIGHT
    )


def join_strips(pictures: list[Picture]) -> list[Picture]:
    """Some programs save one picture as many thin strips, each too small to count.
    Strips that touch and have the same edges become one picture."""
    whole = [picture for picture in pictures if not is_small(picture)]
    strips = [picture for picture in pictures if is_small(picture)]
    for low, high in ((0, 1), (1, 0)):  # Stacked strips, then strips side by side.
        joined: list[Picture] = []
        order = (low, low + 2, high)
        for strip in sorted(strips, key=lambda p: [round(p.box[i]) for i in order]):
            last = joined[-1] if joined else None
            if (
                last is not None
                and abs(strip.box[low] - last.box[low]) < STRIP_GAP
                and abs(strip.box[low + 2] - last.box[low + 2]) < STRIP_GAP
                and abs(strip.box[high] - last.box[high + 2]) < STRIP_GAP
            ):
                joined[-1] = join(last, strip, stacked=high == 1)
            else:
                joined.append(strip)
        strips = joined
    return whole + strips


def join(first: Picture, second: Picture, stacked: bool) -> Picture:
    a, b = first.box, second.box
    if stacked:
        width = max(first.width_px, second.width_px)
        height = first.height_px + second.height_px
    else:
        width = first.width_px + second.width_px
        height = max(first.height_px, second.height_px)
    return Picture(
        key=first.key,
        box=(min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])),
        share=first.share + second.share,
        width_px=width,
        height_px=height,
        read=first.read and second.read,
    )


def look_at_pictures(
    page: pymupdf.Page, pictures: list[Picture]
) -> tuple[Level, list[Picture]]:
    """The highest level of the page's candidate `pictures`, seen as the page shows
    them (labels drawn over a picture count as part of it), and those with something in
    them that OCR doesn't read."""
    if not pictures:
        return "none", []
    zoom = CROP_SIDE / max(page.rect.width, page.rect.height)
    pixmap = page.get_pixmap(
        matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False
    )
    drawn = np.frombuffer(pixmap.samples, np.uint8).reshape(
        pixmap.height, pixmap.width, 3
    )
    level: Level = "none"
    unread = []
    for picture in pictures:
        x0, y0, x1, y1 = (max(int(side * zoom), 0) for side in picture.box)
        crop = drawn[y0:y1, x0:x1]
        if min(crop.shape[:2]) < MIN_CROP:
            if not picture.read:
                unread.append(picture)
            continue
        features = picture_features(crop, picture.share)
        found = picture_level(features)
        if found == "important":
            return found, []
        if found == "maybe":
            level = found
        if not (picture.read or is_qr_code(features) or is_icon(features)):
            unread.append(picture)
    return level, unread


def is_hidden(picture: Picture, pictures: list[Picture]) -> bool:
    """Whether a picture that OCR reads is drawn over this one. One drawn under it
    hides nothing: OCR reads each image as the file stores it, without what the page
    draws on top."""
    keys = [other.key for other in pictures]
    x0, y0, x1, y1 = picture.box
    margin = HIDDEN_MARGIN
    return any(
        other.read
        and other.box[0] <= x0 + margin
        and other.box[1] <= y0 + margin
        and other.box[2] >= x1 - margin
        and other.box[3] >= y1 - margin
        for other in pictures[keys.index(picture.key) + 1 :]
    )


def is_missing_from_text(page: pymupdf.Page, pictures: list[Picture]) -> bool:
    """Whether one of `pictures`, which OCR doesn't read, shows something the page's
    text can't have. A page without a text layer is OCR'd whole."""
    words = [
        pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2) * page.rotation_matrix
        for x0, y0, x1, y1, *_ in page.get_text("words")
    ]
    return bool(words) and any(
        sum(point in pymupdf.Rect(picture.box) for point in words) < WORDS_ON_PICTURE
        for picture in pictures
    )


def picture_features(crop: Pixels, share: float) -> PictureFeatures:
    height, width = crop.shape[:2]
    area = height * width
    # Colours in steps of 16, as one number each.
    steps = (crop >> 4).astype(np.int32)
    colours = np.bincount(
        ((steps[..., 0] << 8) | (steps[..., 1] << 4) | steps[..., 2]).ravel(),
        minlength=4096,
    )
    common = int(colours.argmax())
    paper = np.array([common >> 8 & 15, common >> 4 & 15, common & 15]) * 16 + 8
    ink = np.abs(crop.astype(np.int16) - paper).max(2) > 48
    strength = crop.max(2).astype(np.int16) - crop.min(2)
    _count, labels, stats, _ = cv2.connectedComponentsWithStats(
        ink.astype(np.uint8), connectivity=8
    )
    widths = stats[1:, cv2.CC_STAT_WIDTH]
    heights = stats[1:, cv2.CC_STAT_HEIGHT]
    areas = stats[1:, cv2.CC_STAT_AREA]
    longest = np.maximum(widths, heights)
    large = (longest >= 60) | (np.minimum(widths, heights) >= 30)
    free_ink = 0
    for index in np.flatnonzero(large):
        x, y, w, h, _ = stats[index + 1]
        part = labels[y : y + h, x : x + w] == index + 1
        straight = (part.sum(1) > 0.7 * w)[:, None] | (part.sum(0) > 0.7 * h)[None, :]
        free_ink += int((part & ~straight).sum())
    total = max(int(ink.sum()), 1)
    return PictureFeatures(
        share=round(share, 3),
        colours=int((colours > area * 0.002).sum()),
        background=round(float(colours[common]) / area, 3),
        colourful=round(float((strength > 60).mean()), 3),
        text_ink=round(float(areas[longest <= 34].sum()) / total, 2),
        free_ink=round(free_ink / total, 2),
        small_parts=int(((heights >= 3) & (heights <= 30) & ~large).sum()),
        large_parts=int(large.sum()),
    )


def picture_level(features: PictureFeatures) -> Level:
    if not (
        is_qr_code(features)
        or is_icon(features)
        or is_only_text(features)
        or features.large_parts == 0
    ):
        return "important"
    is_photo = (
        features.share >= 0.04
        and features.background < 0.6
        and features.colours >= 18
        and features.colourful > 0.3
    )
    return "maybe" if is_photo else "none"


def is_qr_code(features: PictureFeatures) -> bool:
    return (
        features.colours <= 3
        and 0.4 < features.background < 0.75
        and features.text_ink < 0.1
        and features.large_parts >= 4
        and features.colourful < 0.02
    )


def is_icon(features: PictureFeatures) -> bool:
    return features.share < 0.035 and features.small_parts <= 6


def is_only_text(features: PictureFeatures) -> bool:
    return features.free_ink <= 0.05 and (
        features.text_ink >= 0.6
        or (features.large_parts <= 2 and features.small_parts >= 60)
    )


# A whole page --------------------------------------------------------------------


def page_level(
    page: pymupdf.Page,
    drawn: Level,
    pictures: list[Picture],
    repeated: set[Key],
    only_pictures: bool = False,
) -> Level:
    """The level of a page by everything it shows. `drawn` is its `drawing_levels`, and
    `repeated` the `repeated_keys` of the pictures of the file's pages. `only_pictures`
    says that the page's text is elsewhere, as for Word."""
    if drawn == "important":
        return drawn
    level, unread = look_at_pictures(page, candidate_pictures(pictures, repeated))
    if level != "none" or drawn != "none":
        return level if level != "none" else drawn
    unread = [picture for picture in unread if not is_hidden(picture, pictures)]
    if unread and (only_pictures or is_missing_from_text(page, unread)):
        return "maybe"
    return "none"
