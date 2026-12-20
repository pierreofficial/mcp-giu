import json
import logging
import re
from collections.abc import Sequence

import pytest
import requests
from fake_cms import FakeCms, Page
from tool_harness import CMS, FIXTURES, HTML, call, dev_server, fixture, text

from giu_cms_mcp.cms.allow_list import check_request
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.chat import (
    GET_ALL_POSTS_PATH,
    GET_OLDER_POSTS_PATH,
    chat_page_path,
)

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

JSON = {"Content-Type": "application/json; charset=utf-8"}
CHAT_PAGE = chat_page_path(2617, 70)
TITLE = (
    "## Group chat: CSEN 401 – Example Programming Lab (`courseId: 2617`) in "
    "Winter 2026 (`seasonId: 70`, current)"
)
PAGE_SIZE = 40
GROUP = "00-11-22-33-44-55-66-77-88-99-aa-bb-cc-dd-ee-ff"


def _read_json(name: str) -> str:
    return (FIXTURES / "chat" / f"{name}.json").read_text(encoding="utf-8")


def post_html(post_id: int, text: str = "", sender: str = "") -> str:
    return (
        f"<div class='maincardchat' data-id='{post_id}' id='M{post_id}'>"
        "<div class='chat-box-wrapper'><div>"
        f"<small class='opacity-6'>{sender or f'Student {post_id % 7}'}</small>"
        f"<div class='chat-box' id='C{post_id}'>{text or f'Fake message {post_id}'}</div>"
        "<small class='opacity-6'><i class='fa fa-calendar-alt mr-1'></i>"
        f"12/{1 + post_id % 28}/2026 {1 + post_id % 12}:{post_id % 60:02}:00 PM</small>"
        "</div></div></div>"
    )


def answer(d: str) -> Page:
    return Page(body=json.dumps({"d": d}), headers=JSON)


class FakeChat:
    """A chat of posts 1..`count`, paged like the CMS: 40 per call, oldest first."""

    def __init__(self, fake_cms: FakeCms, count: int) -> None:
        self.ids = list(range(1, count + 1))
        self.bodies: list[dict[str, object]] = []
        fake_cms.handlers[GET_ALL_POSTS_PATH] = self.all_posts
        fake_cms.handlers[GET_OLDER_POSTS_PATH] = self.older_posts

    def _posts(self, ids: Sequence[int]) -> Page:
        cards = "".join(post_html(i) for i in ids)
        return answer(f"<div class='chat-box-wrapper'>{cards}</div>")

    def _body(self, request: requests.PreparedRequest) -> dict[str, object]:
        assert request.body is not None
        body = json.loads(request.body)
        assert isinstance(body, dict)
        self.bodies.append(body)
        return body

    def all_posts(self, request: requests.PreparedRequest) -> Page:
        self._body(request)
        return self._posts(self.ids[-PAGE_SIZE:])

    def older_posts(self, request: requests.PreparedRequest) -> Page:
        before = self._body(request)["id"]
        assert isinstance(before, int)
        older = [i for i in self.ids if i < before][-PAGE_SIZE:]
        return self._posts(older) if older else answer("End")


def serve(fake_cms: FakeCms, page: str = "page") -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=fixture("normal", page="all_courses"), headers=HTML
    )
    fake_cms.pages[CHAT_PAGE] = Page(body=fixture(page, page="chat"), headers=HTML)


def serve_json(fake_cms: FakeCms, path: str, name: str) -> None:
    fake_cms.pages[path] = Page(body=_read_json(name), headers=JSON)


def post_ids(body: str) -> list[int]:
    return [int(i) for i in re.findall(r"^- .* · `postId: (\d+)`$", body, re.MULTILINE)]


def requests_sent(fake_cms: FakeCms) -> list[tuple[str, str]]:
    return [
        (r.method, r.url.removeprefix(CMS))
        for r in fake_cms.requests
        if r.ntlm_message_type is None
    ]


def test_newest_50_messages_by_default_newest_first(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    chat = FakeChat(fake_cms, count=130)

    result = call(dev_server(fake_cms), "get_group_chat", course="CSEN 401")

    assert not result.is_error
    body = text(result)
    assert body.startswith(TITLE + "\n\n- **Student 4** · ")
    assert post_ids(body) == list(range(130, 80, -1))
    assert body.endswith(
        "\n\n---\nShowing messages 1–50. Next: "
        "`get_group_chat(course=2617, season=70, before=81)`"
    )
    assert requests_sent(fake_cms) == [
        ("GET", ALL_COURSES_PATH),
        ("GET", CHAT_PAGE),
        ("POST", GET_ALL_POSTS_PATH),
        ("POST", GET_OLDER_POSTS_PATH),
    ]
    assert chat.bodies == [
        {
            "courseid": "2617",
            "seasonid": "70",
            "group": GROUP,
            "userencrypted": "ff-ee-dd-cc-bb-aa-99-88-77-66-55-44-33-22-11-00",
            "userid": "1234",
        },
        {"id": 91, **chat.bodies[0]},
    ]


def test_every_request_of_a_call_is_allowed(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    FakeChat(fake_cms, count=300)

    result = call(
        dev_server(fake_cms), "get_group_chat", course=2617, season=70, limit=200
    )

    assert not result.is_error
    assert len(post_ids(text(result))) == 200
    sent = [r for r in fake_cms.requests if r.ntlm_message_type is None]
    assert {(r.method, r.url.removeprefix(CMS)) for r in sent} == {
        ("GET", ALL_COURSES_PATH),
        ("GET", CHAT_PAGE),
        ("POST", GET_ALL_POSTS_PATH),
        ("POST", GET_OLDER_POSTS_PATH),
    }
    for request in fake_cms.requests:
        check_request(
            request.method, request.url, body=request.body, headers=request.headers
        )


def test_the_next_call_reads_older_messages_to_the_end(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    chat = FakeChat(fake_cms, count=130)

    result = call(
        dev_server(fake_cms), "get_group_chat", course=2617, season=70, before=81
    )

    body = text(result)
    assert body.startswith(
        TITLE + "\n\n_Messages older than `postId: 81`, newest first._\n\n- "
    )
    assert post_ids(body) == list(range(80, 30, -1))
    assert body.endswith("Next: `get_group_chat(course=2617, season=70, before=31)`")
    # No GetallPosts: older messages start from the cursor.
    assert [b["id"] for b in chat.bodies] == [81, 41]

    last = text(
        call(dev_server(fake_cms), "get_group_chat", course=2617, season=70, before=31)
    )
    assert post_ids(last) == list(range(30, 0, -1))
    assert last.endswith("---\nShowing messages 1–30. End of chat.")


def test_limit_and_a_whole_short_chat(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    FakeChat(fake_cms, count=12)

    few = text(call(dev_server(fake_cms), "get_group_chat", course=2617, limit=5))
    every = text(call(dev_server(fake_cms), "get_group_chat", course=2617))

    assert post_ids(few) == [12, 11, 10, 9, 8]
    assert few.endswith(
        "Next: `get_group_chat(course=2617, season=70, limit=5, before=8)`"
    )
    assert post_ids(every) == list(range(12, 0, -1))
    assert every.endswith("---\nShowing messages 1–12. End of chat.")


def test_a_full_chunk_points_on_until_the_cms_says_end(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    FakeChat(fake_cms, count=3)

    body = text(
        call(dev_server(fake_cms), "get_group_chat", course=2617, before=2, limit=1)
    )
    after = text(
        call(dev_server(fake_cms), "get_group_chat", course=2617, before=1, limit=1)
    )

    # The chunk is full, so whether older messages exist is not known yet.
    assert post_ids(body) == [1]
    assert body.endswith(
        "---\nShowing message 1. "
        "Next: `get_group_chat(course=2617, season=70, limit=1, before=1)`"
    )
    assert after == f"{TITLE}\n\nNo messages older than `postId: 1`."


def test_sender_time_and_text_are_shown_as_in_the_cms(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    serve_json(fake_cms, GET_ALL_POSTS_PATH, "get_all_posts_edge")
    serve_json(fake_cms, GET_OLDER_POSTS_PATH, "get_older_posts_end")

    body = text(call(dev_server(fake_cms), "get_group_chat", course="CSEN 401"))

    blocks = body.split("\n\n")
    assert blocks[0] == TITLE
    assert blocks[1].endswith(
        "\n- **طالب تجريبي** · 2026-12-03 00:00 · `postId: 90201`\n"
        "  سؤال تجريبي عن المحاضرة؟"
    )
    assert blocks[1].startswith(
        "- **Student One** · 2026-12-03 23:59 · `postId: 90204`\n"
    )
    assert "  Escaped by the page before sending: \\<b>not bold\\</b> & 5 > 3" in body
    assert "  Fake summary of the example lecture, line one.\n  Line two" in body
    assert blocks[2] == "---\nShowing messages 1–4. End of chat."


def test_normal_fixture_senders(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    serve_json(fake_cms, GET_ALL_POSTS_PATH, "get_all_posts_normal")
    serve_json(fake_cms, GET_OLDER_POSTS_PATH, "get_older_posts_normal")

    body = text(call(dev_server(fake_cms), "get_group_chat", course=2617, limit=6))

    assert re.findall(r"^- \*\*(.+?)\*\*", body, re.MULTILINE) == [
        "Student Four",
        "Student One",
        "Student Three",
        "Student Two",
        "Student One",
        "Student One",
    ]
    assert post_ids(body) == [90105, 90104, 90103, 90102, 90101, 90003]


def test_markdown_in_a_message_stays_text(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    lines = ["# not a heading", "> not a quote", "1. not a list", "- nor this", "*b*"]
    fake_cms.handlers[GET_ALL_POSTS_PATH] = lambda _: answer(
        "<div class='chat-box-wrapper'>"
        + post_html(7, "<br>".join(lines))
        + post_html(8, "<p>This message has been deleted</p>")
        + "</div>"
    )
    serve_json(fake_cms, GET_OLDER_POSTS_PATH, "get_older_posts_end")

    body = text(call(dev_server(fake_cms), "get_group_chat", course=2617))

    assert "`postId: 8`\n  _This message was deleted._\n- **" in body
    assert (
        "`postId: 7`\n"
        "  \\# not a heading\n"
        "  \\> not a quote\n"
        "  1\\. not a list\n"
        "  \\- nor this\n"
        "  \\*b\\*\n"
    ) in body


def test_an_empty_chat(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    serve_json(fake_cms, GET_ALL_POSTS_PATH, "get_all_posts_empty")

    body = text(call(dev_server(fake_cms), "get_group_chat", course=2617))

    assert body == f"{TITLE}\n\nNo messages in this group chat."
    assert [m for m, _ in requests_sent(fake_cms)].count("POST") == 1


def test_nothing_older_than_the_cursor(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    serve_json(fake_cms, GET_OLDER_POSTS_PATH, "get_older_posts_end")

    body = text(call(dev_server(fake_cms), "get_group_chat", course=2617, before=5))

    assert body == f"{TITLE}\n\nNo messages older than `postId: 5`."


def test_an_older_season_carries_the_season_note(fake_cms: FakeCms) -> None:
    serve(fake_cms)
    page = fixture("page", page="chat").replace('value="2617"', 'value="2501"')
    page = page.replace('value="70"', 'value="65"')
    fake_cms.pages[chat_page_path(2501, 65)] = Page(body=page, headers=HTML)
    serve_json(fake_cms, GET_ALL_POSTS_PATH, "get_all_posts_empty")

    blocks = text(call(dev_server(fake_cms), "get_group_chat", course=2501)).split(
        "\n\n"
    )

    assert blocks[0] == (
        "## Group chat: CSEN 301 – Example Data Structures (`courseId: 2501`) "
        "in Spring 2026 (`seasonId: 65`)"
    )
    assert "seasonId: 65" in blocks[1]
    assert blocks[2] == "No messages in this group chat."


def test_posts_in_an_unknown_markup_are_layout_changed_and_alert(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    serve(fake_cms)
    serve_json(fake_cms, GET_ALL_POSTS_PATH, "get_all_posts_layout_changed")

    with caplog.at_level(logging.ERROR):
        result = call(dev_server(fake_cms), "get_group_chat", course=2617)

    assert result.is_error
    assert "**Error `layout_changed`:** The CMS page changed" in text(result)
    assert [
        (r.getMessage(), getattr(r, "page", None))
        for r in caplog.records
        if r.getMessage() == "cms_layout_changed"
    ] == [("cms_layout_changed", "group_chat")]
    assert "Fake message" not in caplog.text


@pytest.mark.parametrize(
    ("serve_chat", "expected"),
    [
        (
            lambda cms: serve(cms, "page_layout_changed"),
            "**Error `layout_changed`:**",
        ),
        (
            # The CMS answers with another course's chat.
            lambda cms: cms.pages.__setitem__(
                CHAT_PAGE,
                Page(
                    body=fixture("page", page="chat").replace(
                        'value="2617"', 'value="2618"'
                    ),
                    headers=HTML,
                ),
            ),
            "**Error `layout_changed`:**",
        ),
        (
            lambda cms: cms.pages.__setitem__(
                CHAT_PAGE,
                Page(body=fixture("does_not_exist", page="error_page"), headers=HTML),
            ),
            (
                "**Error `not_found`:** The CMS group chat of CSEN 401 – Example "
                "Programming Lab in Winter 2026 (`seasonId: 70`, current) was not found."
            ),
        ),
        (
            lambda cms: cms.handlers.__setitem__(
                GET_ALL_POSTS_PATH, lambda _: Page(status=500, body="Fake error")
            ),
            "**Error `cms_unavailable`:**",
        ),
        (
            # getolderposts must answer older posts, or paging would never end.
            lambda cms: (
                cms.handlers.__setitem__(
                    GET_ALL_POSTS_PATH,
                    lambda _: answer(f"<div>{post_html(10)}</div>"),
                ),
                cms.handlers.__setitem__(
                    GET_OLDER_POSTS_PATH,
                    lambda _: answer(f"<div>{post_html(10)}</div>"),
                ),
            ),
            "**Error `layout_changed`:**",
        ),
    ],
    ids=["page-layout", "other-course", "not_found", "cms_unavailable", "not-older"],
)
def test_cms_failures(fake_cms: FakeCms, serve_chat: object, expected: str) -> None:
    serve(fake_cms)
    assert callable(serve_chat)
    serve_chat(fake_cms)

    result = call(dev_server(fake_cms), "get_group_chat", course=2617)

    assert result.is_error
    assert expected in text(result)


@pytest.mark.parametrize(
    "arguments",
    [
        {"limit": 0},
        {"limit": 201},
        {"before": 0},
        {"before": -4},
        {"before": False},
    ],
)
def test_bad_limit_or_before_sends_no_request(
    fake_cms: FakeCms, arguments: dict[str, object]
) -> None:
    result = call(dev_server(fake_cms), "get_group_chat", course=2617, **arguments)

    assert result.is_error
    assert "**Error `not_found`:**" in text(result)
    assert fake_cms.requests == []


def test_an_unknown_course_reads_no_chat(fake_cms: FakeCms) -> None:
    serve(fake_cms)

    result = call(dev_server(fake_cms), "get_group_chat", course="NOPE 999")

    assert result.is_error
    assert "**Error `not_found`:** No course matches" in text(result)
    assert requests_sent(fake_cms) == [("GET", ALL_COURSES_PATH)]
