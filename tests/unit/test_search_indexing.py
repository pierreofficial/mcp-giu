"""What the tools add to the caller's full-text index (T043): course pages and
notifications read from the CMS, never group chat."""

import json
import logging
from collections.abc import Sequence

import pytest
from fake_cms import FakeCms, Page
from file_reading import COURSE, serve
from sqlalchemy.exc import OperationalError
from tool_harness import (
    HTML,
    MemoryCache,
    MemorySearch,
    call,
    dev_server,
    fixture,
    text,
)

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.chat import (
    GET_ALL_POSTS_PATH,
    GET_OLDER_POSTS_PATH,
    chat_page_path,
)
from giu_cms_mcp.parsers.course_page import COURSE_PAGE_PATH, parse_course_page
from giu_cms_mcp.parsers.notification import notification_path
from giu_cms_mcp.parsers.notifications import NOTIFICATIONS_PATH
from giu_cms_mcp.store.search import SearchDoc, SearchResults, course_page_docs

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

SCOPE = "course:2617:70:"
CHAT_POST = (
    "<div class='maincardchat' data-id='7' id='M7'><div class='chat-box-wrapper'><div>"
    "<small class='opacity-6'>Student 7</small>"
    "<div class='chat-box' id='C7'>Fake private question</div>"
    "<small class='opacity-6'><i class='fa fa-calendar-alt mr-1'></i>"
    "12/8/2026 1:07:00 PM</small></div></div></div>"
)


def serve_feed(fake_cms: FakeCms) -> None:
    fake_cms.pages[NOTIFICATIONS_PATH] = Page(
        body=fixture("normal", page="notifications"), headers=HTML
    )


def serve_notification(fake_cms: FakeCms, notification_id: int) -> None:
    fake_cms.pages[notification_path(notification_id)] = Page(
        body=fixture("normal", page="notification"), headers=HTML
    )


def serve_chat(fake_cms: FakeCms) -> None:
    """A group chat of one message."""
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )
    fake_cms.pages[chat_page_path(2617, 70)] = Page(
        body=fixture("page", page="chat"), headers=HTML
    )
    json_headers = {"Content-Type": "application/json; charset=utf-8"}
    posts = json.dumps({"d": f"<div class='chat-box-wrapper'>{CHAT_POST}</div>"})
    fake_cms.pages[GET_ALL_POSTS_PATH] = Page(body=posts, headers=json_headers)
    end = json.dumps({"d": "End"})
    fake_cms.pages[GET_OLDER_POSTS_PATH] = Page(body=end, headers=json_headers)


def test_a_course_page_gives_its_announcements_and_items() -> None:
    page = parse_course_page(fixture("normal", page="course_page"))

    docs = {doc.key: doc for doc in course_page_docs(page)}

    assert [(key.removeprefix(SCOPE), doc.kind) for key, doc in docs.items()] == [
        ("announcements", "announcement"),
        ("week:2026-11-30:announcement", "announcement"),
        ("item:5001", "item"),
        ("item:5002", "item"),
        ("item:5003", "item"),
        ("item:5004", "item"),
        ("item:4990", "item"),
    ]
    assert docs[f"{SCOPE}announcements"].body.startswith("**Welcome** to the example")
    assert docs[f"{SCOPE}item:5002"] == SearchDoc(
        key=f"{SCOPE}item:5002",
        kind="item",
        title="Project spec",
        body="Project\nFake description of the project milestone.",
        ref={
            "courseId": 2617,
            "seasonId": 70,
            "courseCode": "CSEN 401",
            "courseName": "Example Programming Lab",
            "week": "2026-11-30",
            "contentId": 5002,
            "fileUrl": "/Uploads/70/2617/9001/GIU_2617_70_9001_20261130123000.zip",
        },
    )


def test_an_empty_course_page_gives_nothing() -> None:
    assert (
        course_page_docs(parse_course_page(fixture("empty", page="course_page"))) == []
    )


def test_get_course_indexes_on_a_cms_read_but_not_on_a_cache_hit(
    fake_cms: FakeCms,
) -> None:
    serve(fake_cms, {})
    search = MemorySearch()
    server = dev_server(fake_cms, cache=MemoryCache(), search_index=search)

    call(server, "get_course", **COURSE)
    call(server, "get_course", **COURSE)

    assert search.writes == 1
    assert len(search.docs["dev"]) == 7


def test_a_course_page_read_again_replaces_its_documents(fake_cms: FakeCms) -> None:
    serve(fake_cms, {})
    search = MemorySearch()
    server = dev_server(fake_cms, search_index=search)
    call(server, "get_course", **COURSE)
    body = fixture("normal", page="course_page").replace("Project spec", "Spec v2")
    fake_cms.pages[COURSE_PAGE_PATH] = Page(body=body, headers=HTML)

    call(server, "get_course", **COURSE)

    titles = [doc.title for doc in search.docs["dev"].values()]
    assert "Spec v2" in titles
    assert "Project spec" not in titles
    assert len(titles) == 7


def test_notifications_are_indexed_without_the_poster(fake_cms: FakeCms) -> None:
    serve_feed(fake_cms)
    search = MemorySearch()

    call(dev_server(fake_cms, search_index=search), "get_notifications")

    docs = search.docs["dev"]
    assert len(docs) == 25
    newest = docs["notification:50125"]
    assert (newest.kind, newest.title) == ("notification", "Lab 25 manual")
    assert newest.ref["courseId"] == 2617
    assert all(
        "dr.example" not in doc.title + doc.body + str(doc.ref) for doc in docs.values()
    )


def test_the_feed_does_not_overwrite_a_notifications_detail(
    fake_cms: FakeCms,
) -> None:
    serve_feed(fake_cms)
    serve_notification(fake_cms, 50123)
    search = MemorySearch()
    server = dev_server(fake_cms, search_index=search)

    call(server, "get_notifications")
    call(server, "get_notification", id=50123)
    detail = search.docs["dev"]["notification:50123"]
    call(server, "get_notifications")

    assert search.docs["dev"]["notification:50123"] == detail
    assert detail.title == "Update: Announcement"
    assert "Example Writing" in detail.body


def test_group_chat_is_never_indexed(fake_cms: FakeCms) -> None:
    serve_chat(fake_cms)
    search = MemorySearch()

    result = call(
        dev_server(fake_cms, search_index=search), "get_group_chat", course="CSEN 401"
    )

    assert not result.is_error, text(result)
    assert "Fake private question" in text(result)
    assert (search.writes, search.docs) == (0, {})


class BrokenSearch:
    def replace(self, user_id: str, scope: str, docs: Sequence[SearchDoc]) -> None:
        raise OperationalError("DELETE", {}, Exception("fake outage"))

    def add(
        self, user_id: str, docs: Sequence[SearchDoc], *, overwrite: bool = True
    ) -> None:
        raise OperationalError("INSERT", {}, Exception("fake outage"))

    def search(
        self,
        user_id: str,
        query: str,
        *,
        course_id: int | None = None,
        offset: int = 0,
        limit: int = 10,
    ) -> SearchResults:
        raise OperationalError("SELECT", {}, Exception("fake outage"))


def test_tools_answer_when_the_index_cannot_be_written(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    serve(fake_cms, {})
    serve_feed(fake_cms)
    caplog.set_level(logging.WARNING)
    server = dev_server(fake_cms, search_index=BrokenSearch())

    course = call(server, "get_course", **COURSE)
    feed = call(server, "get_notifications")

    assert not course.is_error, text(course)
    assert "Lecture 9 slides" in text(course)
    assert not feed.is_error, text(feed)
    messages = [r.getMessage() for r in caplog.records]
    assert messages.count("search_index_unavailable") == 2
