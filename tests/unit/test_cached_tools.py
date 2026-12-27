"""The per-user cache (T041) as the tools use it, on an in-memory cache."""

import asyncio
import json
import logging
import re
from datetime import timedelta
from typing import Any

import pytest
from fake_cms import FakeCms, Page
from sqlalchemy.exc import OperationalError
from tool_harness import (
    CMS,
    FIXTURES,
    HTML,
    MemoryCache,
    call,
    dev_server,
    fake_user,
    fixture,
    page_requests,
    text,
)

from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.chat import (
    GET_ALL_POSTS_PATH,
    GET_OLDER_POSTS_PATH,
    chat_page_path,
)
from giu_cms_mcp.parsers.course_page import course_page_path
from giu_cms_mcp.parsers.notification import notification_path
from giu_cms_mcp.parsers.notifications import NOTIFICATIONS_PATH
from giu_cms_mcp.store.cache import (
    CHAT_TTL,
    COURSE_LIST_TTL,
    COURSE_PAGE_TTL,
    COURSES_ALL_KEY,
    NOTIFICATION_TTL,
    NOTIFICATIONS_TTL,
    PAST_COURSE_PAGE_TTL,
    CacheEntry,
    Json,
)
from giu_cms_mcp.tools.courses import read_current_courses
from giu_cms_mcp.tools.output import cached_line

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

JSON = {"Content-Type": "application/json; charset=utf-8"}
MINUTE = timedelta(minutes=1)


def course_page(course_id: int, season_id: int) -> str:
    """The normal course page fixture, moved to `course_id` in `season_id`."""
    body = fixture("normal", page="course_page")
    old = re.search(r'HiddenFieldcourseid" value="([0-9]+)"', body)
    assert old is not None
    body = body.replace(f"({old[1]})", f"({course_id})")
    for name, value in (("courseid", course_id), ("seasonid", season_id)):
        body = re.sub(rf'(HiddenField{name}" value=")[0-9]+"', rf'\g<1>{value}"', body)
    return body


def serve_everything(fake_cms: FakeCms) -> None:
    def html(path: str, body: str) -> None:
        fake_cms.pages[path] = Page(body=body, headers=HTML)

    def json_answer(path: str, name: str) -> None:
        body = (FIXTURES / "chat" / f"{name}.json").read_text(encoding="utf-8")
        fake_cms.pages[path] = Page(body=body, headers=JSON)

    html(ALL_COURSES_PATH, fixture("normal", page="all_courses"))
    html(course_page_path(2617, 70), course_page(2617, 70))
    html(course_page_path(2618, 70), course_page(2618, 70))
    html(course_page_path(2501, 65), course_page(2501, 65))
    html(NOTIFICATIONS_PATH, fixture("normal", page="notifications"))
    html(notification_path(50123), fixture("normal", page="notification"))
    html(chat_page_path(2617, 70), fixture("page", page="chat"))
    json_answer(GET_ALL_POSTS_PATH, "get_all_posts_normal")
    json_answer(GET_OLDER_POSTS_PATH, "get_older_posts_end")


# (tool, arguments, TTL, the request the cache saves)
CASES: list[tuple[str, dict[str, Any], timedelta, str]] = [
    ("list_courses", {}, COURSE_LIST_TTL, ALL_COURSES_PATH),
    ("list_courses", {"season": "all"}, COURSE_LIST_TTL, ALL_COURSES_PATH),
    ("list_courses", {"season": 65}, COURSE_LIST_TTL, ALL_COURSES_PATH),
    (
        "get_course",
        {"course": 2617, "season": 70},
        COURSE_PAGE_TTL,
        course_page_path(2617, 70),
    ),
    (
        "get_course",
        {"course": 2501, "season": 65},
        PAST_COURSE_PAGE_TTL,
        course_page_path(2501, 65),
    ),
    (
        "get_announcements",
        {"course": "CSEN 401"},
        COURSE_PAGE_TTL,
        course_page_path(2617, 70),
    ),
    ("get_announcements", {}, COURSE_PAGE_TTL, course_page_path(2617, 70)),
    ("get_notifications", {}, NOTIFICATIONS_TTL, NOTIFICATIONS_PATH),
    ("get_notification", {"id": 50123}, NOTIFICATION_TTL, notification_path(50123)),
    ("get_group_chat", {"course": 2617}, CHAT_TTL, GET_ALL_POSTS_PATH),
]


def requests_to(fake_cms: FakeCms, path: str) -> int:
    return page_requests(fake_cms).count(f"{CMS}{path}")


@pytest.mark.parametrize(("tool", "arguments", "ttl", "path"), CASES)
def test_each_tool_is_served_from_the_cache_until_its_ttl(
    fake_cms: FakeCms, tool: str, arguments: dict[str, Any], ttl: timedelta, path: str
) -> None:
    serve_everything(fake_cms)
    cache = MemoryCache()
    server = dev_server(fake_cms, cache=cache)

    fresh = call(server, tool, **arguments)
    assert not fresh.is_error, text(fresh)
    assert "_Cached" not in text(fresh)
    assert requests_to(fake_cms, path) == 1

    cache.advance(ttl - MINUTE)
    cached = call(server, tool, **arguments)
    line = cached_line(ttl - MINUTE)
    assert not cached.is_error
    assert line in text(cached)
    assert text(cached).replace(f"\n\n{line}", "") == text(fresh)
    assert requests_to(fake_cms, path) == 1

    cache.advance(MINUTE)
    expired = call(server, tool, **arguments)
    assert text(expired) == text(fresh)
    assert requests_to(fake_cms, path) == 2


def test_cached_line_comes_before_the_next_chunk_call(fake_cms: FakeCms) -> None:
    serve_everything(fake_cms)
    cache = MemoryCache()
    server = dev_server(fake_cms, cache=cache)
    call(server, "get_notifications", refresh=True)
    cache.advance(3 * MINUTE)

    blocks = text(call(server, "get_notifications", offset=20)).split("\n\n")

    assert blocks[-2] == "_Cached 3 min ago. Use refresh: true for a fresh copy._"
    assert blocks[-1].startswith("---\nShowing notifications 21")
    assert requests_to(fake_cms, NOTIFICATIONS_PATH) == 1


def test_refresh_reads_the_cms_again_and_restarts_the_ttl(fake_cms: FakeCms) -> None:
    serve_everything(fake_cms)
    cache = MemoryCache()
    server = dev_server(fake_cms, cache=cache)
    call(server, "get_course", course=2617, season=70)
    cache.advance(10 * MINUTE)

    refreshed = call(server, "get_course", course=2617, season=70, refresh=True)
    cache.advance(25 * MINUTE)
    cached = call(server, "get_course", course=2617, season=70)

    assert "_Cached" not in text(refreshed)
    assert text(cached).endswith(str(cached_line(25 * MINUTE)))
    assert requests_to(fake_cms, course_page_path(2617, 70)) == 2
    # The course list was read again too: refresh skips every cached read.
    assert requests_to(fake_cms, ALL_COURSES_PATH) == 2


def test_one_users_entry_is_never_returned_to_another(fake_cms: FakeCms) -> None:
    cache = MemoryCache()
    page = fixture("normal", page="all_courses")
    fake_cms.pages[ALL_COURSES_PATH] = Page(body=page, headers=HTML)
    a_first = asyncio.run(read_current_courses(fake_user(fake_cms, "a", cache=cache)))
    other = page.replace("2617", "3001")
    fake_cms.pages[ALL_COURSES_PATH] = Page(body=other, headers=HTML)

    b = asyncio.run(read_current_courses(fake_user(fake_cms, "b", cache=cache)))
    a_again = asyncio.run(read_current_courses(fake_user(fake_cms, "a", cache=cache)))

    assert b.age is None and b.value != a_first.value
    assert a_again.age is not None and a_again.value == a_first.value
    assert set(cache.entries) == {("a", COURSES_ALL_KEY), ("b", COURSES_ALL_KEY)}
    assert len(page_requests(fake_cms)) == 2


def test_a_course_missing_from_the_cached_list_is_looked_up_fresh(
    fake_cms: FakeCms,
) -> None:
    serve_everything(fake_cms)
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("empty", page="all_courses"), headers=HTML
    )
    cache = MemoryCache()
    server = dev_server(fake_cms, cache=cache)
    assert call(server, "get_course", course=2617).is_error
    serve_everything(fake_cms)

    result = call(server, "get_course", course=2617)

    assert not result.is_error, text(result)
    assert requests_to(fake_cms, ALL_COURSES_PATH) == 2


def test_errors_are_not_cached(fake_cms: FakeCms) -> None:
    cache = MemoryCache()
    server = dev_server(fake_cms, cache=cache)

    first = call(server, "get_notification", id=50123)
    second = call(server, "get_notification", id=50123)

    assert first.is_error and second.is_error
    assert requests_to(fake_cms, notification_path(50123)) == 2
    assert cache.entries == {}


class BrokenCache:
    def get(self, user_id: str, key: str) -> CacheEntry | None:
        raise OperationalError("SELECT", {}, Exception("fake outage"))

    def put(self, user_id: str, key: str, payload: Json, ttl: timedelta) -> None:
        raise OperationalError("INSERT", {}, Exception("fake outage"))


def test_an_unreachable_cache_falls_back_to_the_cms(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    serve_everything(fake_cms)
    caplog.set_level(logging.WARNING)

    result = call(dev_server(fake_cms, cache=BrokenCache()), "list_courses")

    assert not result.is_error
    assert "CSEN 401" in text(result)
    assert [r.getMessage() for r in caplog.records].count("cache_unavailable") == 2


def test_an_unreadable_entry_is_read_again(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    serve_everything(fake_cms)
    cache = MemoryCache()
    cache.put("dev", COURSES_ALL_KEY, [{"code": 401}], COURSE_LIST_TTL)
    caplog.set_level(logging.WARNING)

    result = call(dev_server(fake_cms, cache=cache), "list_courses")

    assert "CSEN 401" in text(result) and "_Cached" not in text(result)
    assert requests_to(fake_cms, ALL_COURSES_PATH) == 1
    assert "cache_entry_unreadable" in caplog.text
    stored = cache.entries["dev", COURSES_ALL_KEY][0]
    assert isinstance(stored, list) and json.dumps(stored).count("course_id") == 5
