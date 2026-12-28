"""Synthetic course files for the reading benchmark (T083, D14 decision 1).

F1-F7 are one file of each shape `read_file` meets, and course C is 18 files on one
course page, as in docs/tasks/T083-reading-benchmark.md (How step 1). Everything is
generated with `tests/generated_files.py`: the text is fake, and each distinct piece of
content carries a unique marker word (`fact0412`), so a check can tell which content
reached the reader. The load test (T102) can build its courses from the same files.
"""

import datetime
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial

from fake_cms import FakeCms, Page
from file_reading import PDF_URL, PPTX_URL, ZIP_URL
from generated_files import (
    FakeBlock,
    FakeCellValue,
    FakeHeading,
    FakePage,
    FakeSheet,
    FakeSlide,
    FakeTable,
    make_docx,
    make_pdf,
    make_pptx,
    make_xlsx,
    make_zip,
)
from tool_harness import HTML, fixture

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.course_page import COURSE_PAGE_PATH
from giu_cms_mcp.parsers.home import HOME_PATH

COURSE_ID = 2617
SEASON_ID = 70
COURSE = {"course": COURSE_ID, "season": SEASON_ID}

# The kinds results are grouped by.
LECTURE_PDF = "lecture PDF"
LECTURE_PPTX = "lecture PPTX"
SCANNED_PDF = "scanned lecture PDF"
LAB_PDF = "lab sheet PDF"
WORD = "Word assignment"
EXCEL = "Excel sheet"
ZIP = "ZIP"
KINDS = (LECTURE_PDF, LECTURE_PPTX, SCANNED_PDF, LAB_PDF, WORD, EXCEL, ZIP)

HEADER = "CSEN 000 \N{EN DASH} Example Course"


class Markers:
    """Unique marker words, `fact0001` upwards (or from `start`), and the ones
    handed out so far."""

    def __init__(self, start: int = 1) -> None:
        self.next = start
        self.issued: list[str] = []

    def __call__(self) -> str:
        marker = f"fact{self.next:04d}"
        self.next += 1
        self.issued.append(marker)
        return marker


@dataclass(frozen=True)
class ReadingFixture:
    """One synthetic course file: `name` is its fixture name (`lecture_builds.pdf`),
    `title` its item title on the course page, `markers` the marker words put in it."""

    name: str
    kind: str
    title: str
    ext: str
    data: bytes
    markers: tuple[str, ...]


def _build(
    markers: Markers,
    name: str,
    kind: str,
    title: str,
    ext: str,
    make: Callable[[Markers], bytes],
) -> ReadingFixture:
    first = len(markers.issued)
    data = make(markers)
    return ReadingFixture(name, kind, title, ext, data, tuple(markers.issued[first:]))


# Lecture PDF (F1)


def _lecture_page(body: Sequence[str], number: int, total: int) -> FakePage:
    footer = f"Dr. Example \N{MIDDLE DOT} Page {number} of {total}"
    return FakePage("\n".join([HEADER, *body, footer]))


def _build_page(body: Sequence[str], picture: str, total: int, number: int) -> FakePage:
    return FakePage(_lecture_page(body, number, total).text, picture=picture)


def lecture_pdf_pages(m: Markers, total: int = 40, topic: str = "Sorting") -> bytes:
    """A lecture of `total` pages (at least 24), shaped like F1: header and footer on
    every text page, three animation build groups (the second adds a picture on its
    last step), two empty pages, two picture-only pages, a formula page, `Example:`
    lines in the body and a closing "Questions?" page."""
    specs: list[Callable[[int], FakePage]] = []

    def text(*body: str) -> None:
        specs.append(lambda n: _lecture_page(body, n, total))

    def build(steps: int, picture_last: bool = False) -> None:
        bullets = [f"- Step {i + 1} of the idea {m()}" for i in range(steps)]
        heading = f"Build {m()}"
        for step in range(1, steps + 1):
            shown = (heading, *bullets[:step])
            picture = f"Diagram {m()}" if picture_last and step == steps else ""
            specs.append(partial(_build_page, shown, picture, total))

    def empty() -> None:
        specs.append(lambda n: FakePage(""))

    def picture_only() -> None:
        label = f"Chart {m()}"
        specs.append(lambda n: FakePage(picture=label))

    text(f"Lecture: {topic} {m()}", f"Course overview {m()}")
    build(4)
    text("Example:", f"Sort the list 5 3 8 1 with insertion sort {m()}")
    empty()
    build(3, picture_last=True)
    # Scattered math characters, as PDF extraction gives a formula.
    text("x", "2", "+", "y", "2", "=", "r", "2", f"Circle equation {m()}")
    picture_only()
    build(5)
    picture_only()
    empty()
    fixed = len(specs) + 2  # the summary and the closing page
    for index in range(total - fixed):
        if index % 3 == 0:
            text(
                f"Topic {index + 1} {m()}",
                "Example:",
                f"A worked case for topic {index + 1} {m()}",
            )
        else:
            text(f"Topic {index + 1} {m()}", f"Key point of topic {index + 1} {m()}")
    text(f"Summary {m()}", f"Read chapter 4 before the next lecture {m()}")
    text("Questions?")
    return make_pdf([spec(number) for number, spec in enumerate(specs, start=1)])


# Lecture PPTX (F2)


def lecture_pptx_slides(m: Markers, total: int = 30) -> bytes:
    """A deck of `total` slides (at least 16), shaped like F2: build steps as
    duplicated slides, a footer drawn as a plain text box, a table and speaker
    notes on some slides."""
    slides: list[Callable[[int], FakeSlide]] = []

    def footer(n: int) -> str:
        return f"CSEN 000 \N{MIDDLE DOT} Dr. Example \N{MIDDLE DOT} {n}"

    def add(
        title: str,
        texts: Sequence[str] = (),
        table: Sequence[Sequence[str]] = (),
        notes: str = "",
    ) -> None:
        def slide(n: int) -> FakeSlide:
            return FakeSlide(
                title=title, texts=(*texts, footer(n)), table=table, notes=notes
            )

        slides.append(slide)

    def build(steps: int) -> None:
        title = f"Build {m()}"
        bullets = [f"Point {i + 1} {m()}" for i in range(steps)]
        for step in range(1, steps + 1):
            add(title, bullets[:step])

    add(f"Lecture slides {m()}", notes=f"Welcome the class {m()}")
    build(4)
    add(
        f"Complexity {m()}",
        table=[
            ["Algorithm", "Best", "Worst"],
            [f"Insertion {m()}", "n", "n^2"],
            [f"Merge {m()}", "n log n", "n log n"],
        ],
    )
    build(3)
    add(f"Example {m()}", ["Example:", f"Trace merge sort on 4 2 7 1 {m()}"])
    build(4)
    fixed = len(slides) + 1
    for index in range(total - fixed):
        notes = f"Remind them of topic {index + 1} {m()}" if index % 4 == 0 else ""
        add(f"Topic {index + 1} {m()}", [f"Detail {index + 1} {m()}"], notes=notes)
    add("Questions?")
    return make_pptx([spec(number) for number, spec in enumerate(slides, start=1)])


# Scanned lecture (F3)


def scanned_pdf_pages(m: Markers, total: int = 8) -> bytes:
    """`total` scanned pages: text drawn in a page image only, read by OCR."""
    return make_pdf(
        [
            FakePage(f"Scanned page {n}\nHandout note {m()}", scanned=True)
            for n in range(1, total + 1)
        ]
    )


# Lab sheet (F4)


def lab_sheet_pdf_pages(m: Markers, total: int = 6, lab: int = 3) -> bytes:
    """A lab or tutorial sheet of `total` pages, shaped like F4: a course header on
    every page, numbered exercises with an `Exercise` label in the body, and code."""
    header = f"CSEN 000 \N{EN DASH} Lab {lab}"
    pages = []
    for number in range(1, total + 1):
        body = [header, f"Exercise {number}", f"Write a function for case {m()}"]
        if number % 2 == 1:
            body += [
                f"def solve_{number}(items):",
                "    total = 0",
                "    for item in items:",
                f"        total += item  # {m()}",
                "    return total",
            ]
        else:
            body += [f"Explain the output of the code above {m()}"]
        pages.append(FakePage("\n".join(body)))
    return make_pdf(pages)


# Word assignment (F5)


def assignment_docx_blocks(m: Markers, sections: int = 12) -> bytes:
    """About 8 pages (of `PAGE_CHARS`) with 12 sections: headings, paragraphs, a
    numbered list and a table."""
    blocks: list[FakeBlock] = [FakeHeading(f"Assignment {m()}", 0)]
    filler = "The answer should explain each step and give a short example. " * 5
    for section in range(1, sections + 1):
        blocks.append(FakeHeading(f"Part {section} {m()}"))
        for paragraph in range(5):
            blocks.append(
                f"Paragraph {paragraph + 1} of part {section} {m()}. {filler}"
            )
        if section == 2:
            blocks += [f"{n}. Submit item {n} {m()}" for n in range(1, 6)]
        if section == 4:
            blocks.append(
                FakeTable(
                    [
                        ["Task", "Weight", "Due"],
                        [f"Report {m()}", "40%", "Week 10"],
                        [f"Code {m()}", "60%", "Week 12"],
                    ]
                )
            )
    return make_docx(blocks)


# Excel sheet (F6)


def grades_xlsx_sheets(m: Markers, rows: int = 220) -> bytes:
    """Two sheets: `Grades` with `rows` rows, long enough to span several pages, with
    an empty row and an empty column, short rows and formula cells; and a short
    `Summary`."""
    grades: list[list[FakeCellValue]] = [
        ["Student", "Quiz 1", None, "Quiz 2", "Project", "Total"]
    ]
    for row in range(2, rows + 2):
        if row % 25 == 0:
            grades.append([])
            continue
        if row % 17 == 0:
            grades.append([f"Student {m()}", row % 10])
            continue
        formula = f"=B{row}+D{row}+E{row}" if row % 30 == 0 else row % 7
        grades.append([f"Student {m()}", row % 10, None, row % 9, row % 20, formula])
    summary: list[list[FakeCellValue]] = [
        ["Item", "Value"],
        [f"Average {m()}", 7.5],
        [f"Updated {m()}", datetime.date(2026, 12, 1)],
    ]
    return make_xlsx([FakeSheet("Grades", grades), FakeSheet("Summary", summary)])


# ZIP (F7)


def lab_files_zip_entries(m: Markers, lab: int = 3) -> bytes:
    """A PDF, a `.py` file with indentation and a `.txt` file."""
    code = "\n".join(
        [
            f"# Lab {lab} starter code {m()}",
            "class Queue:",
            "    def __init__(self):",
            "        self.items = []",
            "",
            "    def push(self, item):",
            f"        self.items.append(item)  # {m()}",
            "",
            "    def pop(self):",
            "        if not self.items:",
            f"            raise IndexError('empty {m()}')",
            "        return self.items.pop(0)",
        ]
    )
    readme = f"Lab {lab} files\nRun the tests before you submit {m()}\n"
    return make_zip(
        [
            (f"lab{lab}/sheet.pdf", lab_sheet_pdf_pages(m, total=2, lab=lab)),
            (f"lab{lab}/queue.py", code.encode()),
            (f"lab{lab}/README.txt", readme.encode()),
        ]
    )


def single_fixtures() -> list[ReadingFixture]:
    """F1-F7, with markers from `fact0001`."""
    m = Markers()
    return [
        _build(
            m,
            "lecture_builds.pdf",
            LECTURE_PDF,
            "Lecture 1 slides",
            "pdf",
            lecture_pdf_pages,
        ),
        _build(
            m,
            "lecture_builds.pptx",
            LECTURE_PPTX,
            "Lecture 2 slides",
            "pptx",
            lecture_pptx_slides,
        ),
        _build(
            m,
            "lecture_scanned.pdf",
            SCANNED_PDF,
            "Lecture 3 handout",
            "pdf",
            scanned_pdf_pages,
        ),
        _build(m, "lab_sheet.pdf", LAB_PDF, "Lab 1 sheet", "pdf", lab_sheet_pdf_pages),
        _build(
            m, "assignment.docx", WORD, "Assignment 1", "docx", assignment_docx_blocks
        ),
        _build(m, "grades_sheet.xlsx", EXCEL, "Grades", "xlsx", grades_xlsx_sheets),
        _build(m, "lab_files.zip", ZIP, "Lab 1 files", "zip", lab_files_zip_entries),
    ]


def course_c() -> list[ReadingFixture]:
    """Course C, with markers from `fact5001`: 11 lectures (variants of F1, F2 and
    F3), 5 labs (F4 and F7) and 2 sheets (F5, F6). The scanned lecture is short, to
    keep OCR time down."""
    m = Markers(5001)
    files: list[ReadingFixture] = []
    for week, pages in enumerate((40, 36, 32, 28, 24, 30), start=1):
        files.append(
            _build(
                m,
                f"c_lecture{week}.pdf",
                LECTURE_PDF,
                f"Lecture {week} slides",
                "pdf",
                partial(lecture_pdf_pages, total=pages, topic=f"Topic {week}"),
            )
        )
    for week, slides in enumerate((30, 26, 22, 18), start=7):
        files.append(
            _build(
                m,
                f"c_lecture{week}.pptx",
                LECTURE_PPTX,
                f"Lecture {week} slides",
                "pptx",
                partial(lecture_pptx_slides, total=slides),
            )
        )
    files.append(
        _build(
            m,
            "c_lecture11.pdf",
            SCANNED_PDF,
            "Lecture 11 handout",
            "pdf",
            partial(scanned_pdf_pages, total=3),
        )
    )
    for lab, pages in enumerate((6, 5, 4), start=1):
        files.append(
            _build(
                m,
                f"c_lab{lab}.pdf",
                LAB_PDF,
                f"Lab {lab} sheet",
                "pdf",
                partial(lab_sheet_pdf_pages, total=pages, lab=lab),
            )
        )
    for lab in (4, 5):
        files.append(
            _build(
                m,
                f"c_lab{lab}.zip",
                ZIP,
                f"Lab {lab} files",
                "zip",
                partial(lab_files_zip_entries, lab=lab),
            )
        )
    files.append(
        _build(
            m, "c_assignment.docx", WORD, "Assignment", "docx", assignment_docx_blocks
        )
    )
    files.append(
        _build(m, "c_grades.xlsx", EXCEL, "Grades", "xlsx", grades_xlsx_sheets)
    )
    return files


# The course page


@dataclass(frozen=True)
class CourseItem:
    """A fixture placed on the course page."""

    fixture: ReadingFixture
    content_id: int
    url: str


def place(
    fixtures: Sequence[ReadingFixture], first_content_id: int, folder: int
) -> list[CourseItem]:
    """Content IDs from `first_content_id` up and upload URLs in `folder`."""
    return [
        CourseItem(
            fixture,
            first_content_id + index,
            f"/Uploads/{SEASON_ID}/{COURSE_ID}/{folder}/"
            f"GIU_{COURSE_ID}_{SEASON_ID}_{folder}_20261130{index:06d}.{fixture.ext}",
        )
        for index, fixture in enumerate(fixtures)
    ]


def _card(item: CourseItem, number: int) -> str:
    content_id, url = item.content_id, item.url
    return (
        f'<div class="card mb-2"><div class="card-body">'
        f'<div id="content{content_id}"><strong>{number} - {item.fixture.title}'
        f"</strong> (Lecture slides)</div><div></div><div><div>"
        f'<a href="{url}" id="download" download class="btn btn-primary contentbtn" '
        f'data-contentid="{content_id}" data-seen="yes">Download Content</a>'
        f'<input id="" type="button" value="Watch Video" '
        f'class="btn btn-primary vodbutton contentbtn" data-url="{url}" '
        f'style="display:none;" data-contentid="{content_id}" data-seen="yes" />'
        f"</div></div></div></div>\n"
    )


def _content_label(week: int) -> str:
    return (
        f'<span id="ContentPlaceHolderright_ContentPlaceHoldercontent_r1_contentlable_'
        f'{week}">Content</span></strong>\n'
    )


def publish(fake_cms: FakeCms, items: Sequence[CourseItem]) -> None:
    """The course page now lists exactly `items`, and the CMS has their files. The
    fixture's own files become videos, which are never downloaded."""
    body = course_page([items])
    for url in (PDF_URL, ZIP_URL, PPTX_URL):
        body = body.replace(url, url.rsplit(".", 1)[0] + ".mp4")
    fake_cms.pages[COURSE_PAGE_PATH] = Page(body=body, headers=HTML)
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )
    fake_cms.pages[HOME_PATH] = Page(body=fixture("normal"), headers=HTML)
    for item in items:
        fake_cms.pages[item.url] = Page(body=item.fixture.data)


def course_page(weeks: Sequence[Sequence[CourseItem]]) -> str:
    """The course page fixture with `weeks[i]`'s items added to week `i` (at most
    two weeks, as in the fixture)."""
    body = fixture("normal", page="course_page")
    number = 10
    for week, items in enumerate(weeks):
        label = _content_label(week)
        assert body.count(label) == 1, "the course page fixture changed"
        cards = []
        for item in items:
            number += 1
            cards.append(_card(item, number))
        body = body.replace(label, label + "".join(cards))
    return body


def serve_course(fake_cms: FakeCms, weeks: Sequence[Sequence[CourseItem]]) -> None:
    """Serve the course page with `weeks` added, and every item's file."""
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )
    fake_cms.pages[COURSE_PAGE_PATH] = Page(body=course_page(weeks), headers=HTML)
    for items in weeks:
        for item in items:
            fake_cms.pages[item.url] = Page(body=item.fixture.data)
