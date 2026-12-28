"""Course grade weights from the stored file text (T170). The page texts are made up, in
the forms real course files use."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fake_cms import FakeCms
from reading_fixtures import COURSE, CourseItem, ReadingFixture, publish
from sqlalchemy import Engine, false, insert, text, true
from tool_harness import call, dev_server
from tool_harness import text as result_text

from giu_cms_mcp.store.download import FileDownloader
from giu_cms_mcp.store.files import PAGE_NOT_READ, file_pages, files
from giu_cms_mcp.store.grade_weights import MAX_PAGES, find_weight_pages
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.tools.compact import estimate_tokens
from giu_cms_mcp.tools.grade_weights import PAGE_CHARS, SHOWN_PAGES, excerpt

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

LINES = "Grading\nQuizzes: 20%\nAssignments: 10%\nMid-Term: 30%\nFinal: 40%"
TENTATIVE = "Tentative grading\nQuiz (best 2 of 3) 15 %\nMidterm 35 %\nFinal 50 %"
OLD = "_20251001093000.pdf"
NEW = "_20261005093000.pdf"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine


class Course:
    """The fake course's page and the files stored for it."""

    def __init__(self, fake_cms: FakeCms, engine: Engine, folder: Path) -> None:
        self.cms, self.engine = fake_cms, engine
        self.items: list[CourseItem] = []
        reader = FileReader(FileDownloader(engine, FileStore(folder)), engine)
        self.server = dev_server(fake_cms, file_reader=reader)

    def link(self, name: str, folder: str = "70/2617/1") -> str:
        """Put a file on the course page; returns its URL."""
        number = len(self.items) + 1
        url = f"/Uploads/{folder}/{number}_{name}"
        fixture = ReadingFixture(name, "", f"File {number}", "pdf", b"", ())
        self.items.append(CourseItem(fixture, 7000 + number, url))
        publish(self.cms, self.items)
        return url

    def add(self, name: str, *pages: str, folder: str = "70/2617/1") -> str:
        """Put a file on the course page and store it as read, with `pages`."""
        url = self.link(name, folder)
        store_file(self.engine, url, *pages)
        return url

    def grades(self, **arguments: Any) -> str:
        """The reply of the grades task, without its rules."""
        result = call(self.server, "outline", task="grades", **(COURSE | arguments))
        assert not result.is_error, result_text(result)
        output = result_text(result)
        return output[output.index("## Grade weights") :]


@pytest.fixture
def course(fake_cms: FakeCms, engine: Engine, tmp_path: Path) -> Course:
    return Course(fake_cms, engine, tmp_path / "files")


def store_file(
    engine: Engine,
    url: str,
    *pages: str,
    status: str = "ready",
    first: int = 1,
    ocr: bool = False,
    inner_path: str = "",
) -> None:
    with engine.begin() as connection:
        file_id = connection.execute(
            insert(files)
            .values(
                url=url,
                ext=url.rsplit(".", 1)[-1].lower(),
                size_bytes=1,
                sha256="0" * 64,
                status=status,
                page_count=len(pages),
                error="The file is not a readable PDF." if status == "failed" else None,
                original_path="fake",
                source="cms",
            )
            .returning(files.c.id)
        ).scalar_one()
        for page_no, page in enumerate(pages, first):
            connection.execute(
                insert(file_pages).values(
                    file_id=file_id,
                    inner_path=inner_path,
                    page_no=page_no,
                    text=page,
                    ocr=ocr,
                    has_images=False,
                )
            )


# Which pages are picked ------------------------------------------------------------


@pytest.mark.parametrize(
    "page",
    [
        pytest.param(LINES, id="lines"),
        pytest.param(LINES + "\nTotal: 100%", id="total"),
        pytest.param(TENTATIVE, id="tentative-best-2-of-3"),
        pytest.param("Mid Term 25%, Final Exam 45%, Project 30%", id="one-line"),
        pytest.param(
            "| Item | Weight |\n|---|---|\n| Midterm | 30% |\n| Lab | 20% |\n"
            "| Final | 50% |",
            id="table",
        ),
        pytest.param(
            "GRADlNG\nQuizes 2O%  15 %\nMID-TERM  35 %\nFINAL 5O 50%", id="ocr"
        ),
    ],
)
def test_a_page_with_the_weights_is_found(engine: Engine, page: str) -> None:
    store_file(engine, "/a.pdf", "Welcome", page)

    found = find_weight_pages(engine, ["/a.pdf"], true())

    assert [(p.page_no, p.text) for p in found.pages] == [(2, page)]
    assert found.total == 1


@pytest.mark.parametrize(
    "page",
    [
        pytest.param("Growth was 12%, then 30%, at last 55%.", id="percentages"),
        pytest.param("Accuracy 91%, 93% and 95% in the final test", id="no-midterm"),
        pytest.param("The midterm covers 40% of the final's topics", id="too-few"),
        pytest.param("Midterm: week 7. Final: week 15.", id="dates"),
        pytest.param("Midterm 0.2 Quiz 0.4 Final 0.4", id="chart-is-not-supported"),
    ],
)
def test_another_page_is_not_picked(engine: Engine, page: str) -> None:
    store_file(engine, "/a.pdf", page)

    assert find_weight_pages(engine, ["/a.pdf"], true()).pages == []


def test_only_the_first_30_pages_of_readable_asked_files_count(engine: Engine) -> None:
    store_file(engine, "/a.pdf", LINES, first=30)
    store_file(engine, "/late.pdf", LINES, first=31)
    store_file(engine, "/other.pdf", LINES)
    asked = ["/a.pdf", "/late.pdf"]

    found = find_weight_pages(engine, asked, true())

    assert [(p.url, p.page_no) for p in found.pages] == [("/a.pdf", 30)]
    assert find_weight_pages(engine, asked, false()).pages == []


# The reply -------------------------------------------------------------------------


def test_the_reply_has_the_page_its_source_and_the_next_calls(course: Course) -> None:
    course.add(f"intro{NEW}", *["Topic"] * 24, LINES)

    output = course.grades()

    assert output == (
        "## Grade weights of CSEN 401 \N{EN DASH} Example Programming Lab "
        "(`courseId: 2617`) in Winter 2026 (`seasonId: 70`, current)\n\n"
        "This page of the course's files looks like its grade weights:"
        "\n\n"
        "### 11. File 1 (`contentId: 7001`), page 25\n\n"
        f"`1_intro{NEW}`, uploaded 2026-10-05\n\n"
        f"{LINES}\n\n"
        "Next: the student's grades with `get_midterm_results()` and "
        '`get_course_grades(course="CSEN 401")`, and changes to the weights with '
        "`get_announcements(course=2617, season=70)`."
    )
    assert estimate_tokens(output) < 300


def test_pages_that_disagree_are_all_shown_newest_file_first(course: Course) -> None:
    course.add(f"old{OLD}", LINES)
    course.add(f"new{NEW}", TENTATIVE)

    output = course.grades()

    assert "2 pages of the course's files look like its grade weights" in output
    assert "none of them is confirmed" in output
    assert output.index(TENTATIVE) < output.index(LINES)
    assert "uploaded 2025-10-01" in output


def test_after_the_first_pages_the_rest_are_calls(course: Course) -> None:
    course.add(f"many{NEW}", *[LINES] * (MAX_PAGES + 2))

    output = course.grades()

    assert output.count(LINES) == SHOWN_PAGES
    assert '`read_file(course=2617, season=70, contentId=7001, pages="6")`' in output
    assert " and 2 more." in output


def test_ocr_text_slides_and_zip_files_are_named(course: Course) -> None:
    store_file(course.engine, course.link("scan.pdf"), LINES, ocr=True)
    store_file(course.engine, course.link("deck.pptx"), LINES)
    store_file(course.engine, course.link("all.zip"), LINES, inner_path="info/a.pdf")

    output = course.grades()

    assert "`1_scan.pdf`, text from OCR" in output
    assert "(`contentId: 7002`), slide 1" in output
    assert '`3_all.zip`, `inner_path: "info/a.pdf"`' in output


def test_a_file_from_another_course_on_this_page_counts(course: Course) -> None:
    course.add("shared.pdf", LINES, folder="70/2999/4")

    assert LINES in course.grades()


def test_a_file_no_longer_on_the_course_page_is_not_used(course: Course) -> None:
    course.add("intro.pdf", LINES)
    course.add("lecture.pdf", "Topic")
    assert LINES in course.grades()
    course.items.pop(0)
    publish(course.cms, course.items)

    output = course.grades(refresh=True)

    assert LINES not in output
    assert "**No grade weights found.**" in output


def test_all_files_read_without_weights_says_so(course: Course) -> None:
    course.add("lecture.pdf", "Growth was 12%, then 30%, at last 55%.")

    output = course.grades()

    assert "**No grade weights found.**" in output
    assert '`search(query="midterm final quizzes", course=2617)`' in output
    assert "ask the student for the weights" in output
    assert "ot read yet" not in output
    assert "Not known" not in output


@pytest.mark.parametrize("state", ["queued", "processing", None])
def test_a_file_not_read_yet_is_never_no_weights(
    course: Course, state: str | None
) -> None:
    course.add("lecture.pdf", "Topic")
    url = course.link("intro.pdf")
    if state:
        store_file(course.engine, url, status=state)

    output = course.grades()

    assert "**Not known yet.**" in output
    assert "**Not read yet:** 1 file" in output
    assert "File 2 (`contentId: 7002`)" in output
    assert "No grade weights found" not in output


def test_found_weights_still_name_the_files_not_read(course: Course) -> None:
    course.add("intro.pdf", LINES)
    course.link(f"new{NEW}")

    output = course.grades()

    assert LINES in output
    assert "**Not read yet:** 1 file, which may have the weights or a newer" in output
    assert "Not known yet" not in output


def test_files_and_pages_that_cant_be_read_are_named(course: Course) -> None:
    store_file(course.engine, course.link("broken.pdf"), status="failed")
    course.add("scan.pdf", "Topic", PAGE_NOT_READ)

    output = course.grades()

    assert "**No grade weights found.**" in output
    assert "`contentId: 7001`): The file is not a readable PDF." in output
    assert "couldn't be read by OCR: 12. File 2 (`contentId: 7002`)." in output


def test_a_course_page_without_files(course: Course) -> None:
    publish(course.cms, [])

    assert "This course page has no files. Ask the student" in course.grades()


# A long page -----------------------------------------------------------------------


@pytest.mark.parametrize("separator", ["\n", " "])
def test_a_long_page_is_cut_around_its_percentages(separator: str) -> None:
    filler = separator.join(["Some words about the course"] * 200)
    page = f"{filler}\n{LINES}\n{filler}"

    shown, cut = excerpt(page)

    assert cut
    assert LINES in shown
    assert len(shown) <= PAGE_CHARS + 4
    first, *_, last = shown.splitlines()
    assert first == last == "\N{HORIZONTAL ELLIPSIS}"
    assert "Some" in shown.splitlines()[1]
    assert excerpt(LINES) == (LINES, False)


def test_a_cut_page_has_the_call_for_all_of_it(course: Course) -> None:
    course.add("intro.pdf", LINES + "\nMore words" * 400)

    assert (
        "_Part of a longer page: `read_file(course=2617, season=70, contentId=7001, "
        'pages="1")` gives all of it._'
    ) in course.grades()
