"""Who sees what in the student archive (T081 Q1): a student finds the archive
files of the courses on their own CMS course list, in any season, and the thesis
and internship material every connected student sees; nothing else. Kept apart
from the shared isolation suite (T050)."""

from collections.abc import Iterator

import pytest
from archive_rows import add_archive_file
from fake_cms import FakeCms, Page
from sqlalchemy import Engine, text
from tool_harness import HTML, call, dev_server, fixture
from tool_harness import text as result_text

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.store.archive_search import ArchiveSearch

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

WORD = "isolationword"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
        connection.execute(
            text(
                "TRUNCATE archive_entries, jobs, file_pages, files, file_access "
                "RESTART IDENTITY"
            )
        )
    yield migrated_engine


@pytest.fixture
def archive(engine: Engine) -> Engine:
    """One file per course code, as the mapping may write it, plus courseless
    thesis and internship material."""
    for name, code in [
        ("csen401.pdf", "CSEN 401"),
        ("csen301.pdf", "csen301"),  # same course, written another way
        ("csen101.pdf", "CSEN 101"),
        ("math000.pdf", "MATH 000"),
        ("phys000.pdf", "PHYS 000"),  # dropped on the normal course list
        ("elct999.pdf", "ELCT 999"),  # nobody's course
        ("dmet000.pdf", "DMET 000"),
        ("arab000.pdf", "ARAB 000"),
    ]:
        add_archive_file(engine, f"x/{name}", [WORD], course_code=code)
    add_archive_file(engine, "x/thesis.pdf", [WORD], course_code=None, kind="thesis")
    add_archive_file(
        engine, "x/internship.pdf", [WORD], course_code=None, kind="internship"
    )
    return engine


def found(
    fake_cms: FakeCms, engine: Engine, page: str, **arguments: object
) -> set[str]:
    """The file names `search_archive` finds for a student whose all-courses page
    is fixture `page`."""
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture(page, page="all_courses"), headers=HTML
    )
    server = dev_server(fake_cms, archive_search=ArchiveSearch(engine))
    result = call(server, "search_archive", query=WORD, **arguments)
    assert not result.is_error, result_text(result)
    return {
        line.split("**")[1]
        for line in result_text(result).splitlines()
        if line.startswith("- ")
    }


def test_a_student_sees_their_courses_in_any_season_and_thesis_and_internship(
    fake_cms: FakeCms, archive: Engine
) -> None:
    assert found(fake_cms, archive, "normal") == {
        "csen401.pdf",
        "csen301.pdf",
        "csen101.pdf",
        "math000.pdf",
        "thesis.pdf",
        "internship.pdf",
    }


def test_another_student_sees_only_their_own_courses(
    fake_cms: FakeCms, archive: Engine
) -> None:
    assert found(fake_cms, archive, "edge") == {
        "dmet000.pdf",
        "arab000.pdf",
        "thesis.pdf",
        "internship.pdf",
    }


def test_a_student_with_no_courses_sees_only_thesis_and_internship(
    fake_cms: FakeCms, archive: Engine
) -> None:
    assert found(fake_cms, archive, "empty") == {"thesis.pdf", "internship.pdf"}


def test_kind_and_paging_never_widen_what_a_student_sees(
    fake_cms: FakeCms, archive: Engine
) -> None:
    assert found(fake_cms, archive, "edge", kind="exam") == {
        "dmet000.pdf",
        "arab000.pdf",
    }
    server = dev_server(fake_cms, archive_search=ArchiveSearch(archive))
    past_end = call(server, "search_archive", query=WORD, offset=4)

    assert past_end.is_error
    assert "offset 4 is past the end: 4 hits match" in result_text(past_end)


def test_a_course_not_on_the_students_list_is_not_searched(
    fake_cms: FakeCms, archive: Engine
) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("edge", page="all_courses"), headers=HTML
    )
    server = dev_server(fake_cms, archive_search=ArchiveSearch(archive))

    by_code = call(server, "search_archive", query=WORD, course="CSEN 401")
    by_id = call(server, "search_archive", query=WORD, course=2617)

    for result in (by_code, by_id):
        assert result.is_error
        assert "csen401.pdf" not in result_text(result)


def test_a_course_filter_keeps_only_that_course(
    fake_cms: FakeCms, archive: Engine
) -> None:
    assert found(fake_cms, archive, "normal", course="CSEN 301") == {"csen301.pdf"}
