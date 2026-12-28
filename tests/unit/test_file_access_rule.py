"""Recording the file access rule (T042): which links a course page grants, and
when `get_course` records them."""

import logging
from collections.abc import Sequence

import pytest
from fake_cms import FakeCms
from file_reading import COURSE, PDF_URL, PPTX_URL, ZIP_URL, serve
from sqlalchemy import ColumnElement, false
from sqlalchemy.exc import OperationalError
from tool_harness import MemoryAccess, MemoryCache, call, dev_server, fixture, text

from giu_cms_mcp.parsers.course_page import parse_course_page
from giu_cms_mcp.store.access import FileLink, file_links

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)


def test_a_course_page_grants_each_file_link_once_and_no_video() -> None:
    html = fixture("normal", page="course_page")
    # The PDF shown a second time, in the earlier week.
    page = parse_course_page(html.replace(PPTX_URL, PDF_URL))

    assert file_links(page) == [
        FileLink(PDF_URL, 5001, 2617, 70, "2026-11-30"),
        FileLink(ZIP_URL, 5002, 2617, 70, "2026-11-30"),
    ]


def test_get_course_records_on_a_cms_read_but_not_on_a_cache_hit(
    fake_cms: FakeCms,
) -> None:
    serve(fake_cms, {})
    access = Counting()
    server = dev_server(fake_cms, cache=MemoryCache(), file_access=access)

    call(server, "get_course", **COURSE)
    call(server, "get_course", **COURSE)
    call(server, "get_course", refresh=True, **COURSE)

    assert access.calls == 2
    assert set(access.links["dev"]) == {PDF_URL, ZIP_URL, PPTX_URL}


class Counting(MemoryAccess):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def record(self, user_id: str, links: Sequence[FileLink]) -> None:
        self.calls += 1
        super().record(user_id, links)


class BrokenAccess:
    def record(self, user_id: str, links: Sequence[FileLink]) -> None:
        raise OperationalError("INSERT", {}, Exception("fake outage"))

    def has_access(self, user_id: str, url: str) -> bool:
        raise OperationalError("SELECT", {}, Exception("fake outage"))

    def readable_by(self, user_id: str) -> ColumnElement[bool]:
        return false()

    def last_link(
        self,
        user_id: str,
        course_id: int,
        season_id: int,
        *,
        content_id: int | None = None,
        url: str | None = None,
    ) -> str | None:
        raise OperationalError("SELECT", {}, Exception("fake outage"))


def test_get_course_answers_when_access_cannot_be_recorded(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    serve(fake_cms, {})
    caplog.set_level(logging.WARNING)

    result = call(
        dev_server(fake_cms, file_access=BrokenAccess()), "get_course", **COURSE
    )

    assert not result.is_error, text(result)
    assert "Lecture 9 slides" in text(result)
    messages = [r.getMessage() for r in caplog.records]
    assert messages.count("file_access_unavailable") == 1
