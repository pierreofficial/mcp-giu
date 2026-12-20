import json
from datetime import datetime
from pathlib import Path

import pytest

from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.parsers.chat import (
    ChatPage,
    ChatPost,
    ChatPosts,
    chat_page_path,
    parse_chat_page,
    parse_posts,
)
from giu_cms_mcp.parsers.errors import LayoutChanged

FIXTURES = Path(__file__).parents[2] / "fixtures" / "cms"
GROUP = "00-11-22-33-44-55-66-77-88-99-aa-bb-cc-dd-ee-ff"
USER = "ff-ee-dd-cc-bb-aa-99-88-77-66-55-44-33-22-11-00"


def fixture(name: str, page: str = "chat", suffix: str = ".json") -> str:
    return (FIXTURES / page / f"{name}{suffix}").read_text(encoding="utf-8")


def posts_body(html: str) -> str:
    return json.dumps({"d": html})


def post_html(post_id: int, box: str, *, sender: str = "Student One") -> str:
    return (
        f"<div class='maincardchat' data-id='{post_id}' id='M{post_id}'><div>"
        f"<small class='opacity-6'>{sender}</small>"
        f"<div class='chat-box' id='C{post_id}'>{box}</div>"
        "<small class='opacity-6'><i class='fa fa-calendar-alt'></i>"
        "12/5/2026 3:04:05 PM</small></div></div>"
    )


def test_page_gives_the_page_method_values() -> None:
    page = parse_chat_page(fixture("page", suffix=".html"))

    assert page == ChatPage(
        course_id=2617,
        season_id=70,
        group=GROUP,
        user_encrypted=USER,
        user_id="1234",
    )
    assert page.posts_body() == {
        "courseid": "2617",
        "seasonid": "70",
        "group": GROUP,
        "userencrypted": USER,
        "userid": "1234",
    }
    assert page.older_posts_body(90101) == {"id": 90101, **page.posts_body()}


def test_page_repr_leaves_out_the_student_tokens() -> None:
    page = parse_chat_page(fixture("page", suffix=".html"))

    assert GROUP not in repr(page)
    assert USER not in repr(page)
    assert "1234" not in repr(page)


def test_page_path() -> None:
    assert chat_page_path(2617, 70) == (
        "/apps/student/Chat/StnGroupChat.aspx?id=2617&sid=70"
    )


def test_page_without_its_hidden_inputs_is_layout_changed() -> None:
    with pytest.raises(LayoutChanged):
        parse_chat_page(fixture("page_layout_changed", suffix=".html"))


def test_error_page_is_not_found() -> None:
    with pytest.raises(NotFound):
        parse_chat_page(fixture("does_not_exist", page="error_page", suffix=".html"))


def test_normal_posts_keep_the_cms_order_and_sender_text() -> None:
    result = parse_posts(fixture("get_all_posts_normal"))

    assert not result.end
    assert [(p.post_id, p.sender) for p in result.posts] == [
        (90101, "Student One"),
        (90102, "Student Two"),
        (90103, "Student Three"),
        (90104, "Student One"),
        (90105, "Student Four"),
    ]
    assert result.posts[0] == ChatPost(
        post_id=90101,
        sender="Student One",
        posted_at=datetime(2026, 12, 1, 9, 58, 12),
        text="Does the lab start at 10 or 10:15?",
    )
    assert result.posts[-1].posted_at == datetime(2026, 12, 2, 20, 30)


def test_older_posts() -> None:
    result = parse_posts(fixture("get_older_posts_normal"))

    assert [p.post_id for p in result.posts] == [90001, 90002, 90003]
    assert not result.end


def test_edge_posts() -> None:
    posts = parse_posts(fixture("get_all_posts_edge")).posts

    assert posts[0].sender == "طالب تجريبي"
    assert posts[0].text == "سؤال تجريبي عن المحاضرة؟"
    assert posts[0].posted_at == datetime(2026, 12, 3, 0, 0)
    assert posts[1].text.split("\n") == [
        "Fake summary of the example lecture, line one.",
        (
            "Line two repeats the fake summary so the message is long enough to wrap "
            "across several lines in the chat window and test long text handling."
        ),
        "Line three.",
    ]
    assert posts[2].text == (
        "Escaped by the page before sending: <b>not bold</b> & 5 > 3"
    )
    assert posts[3].text == "https://example.com/fake-link"
    assert posts[3].posted_at == datetime(2026, 12, 3, 23, 59, 59)


def test_empty_chat_has_no_posts() -> None:
    assert parse_posts(fixture("get_all_posts_empty")) == ChatPosts(posts=())
    assert parse_posts(posts_body("")) == ChatPosts(posts=())


def test_end_is_the_end_of_the_chat() -> None:
    assert parse_posts(fixture("get_older_posts_end")) == ChatPosts(posts=(), end=True)


def test_posts_in_another_markup_are_layout_changed() -> None:
    with pytest.raises(LayoutChanged):
        parse_posts(fixture("get_all_posts_layout_changed"))


@pytest.mark.parametrize(
    "html",
    [
        "<div class='chat-box-wrapper'>Fake text without a post</div>",
        "<div class='chat-box-wrapper'><div class='chat-box'></div></div>",
        "<p>Fake</p>",
    ],
)
def test_anything_but_posts_or_an_empty_chat_is_layout_changed(html: str) -> None:
    with pytest.raises(LayoutChanged):
        parse_posts(posts_body(html))


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        '{"e": "End"}',
        '{"d": 5}',
        '["End"]',
    ],
)
def test_a_response_that_is_not_the_page_method_answer_is_layout_changed(
    body: str,
) -> None:
    with pytest.raises(LayoutChanged):
        parse_posts(body)


@pytest.mark.parametrize(
    "html",
    [
        # No data-id.
        "<div class='maincardchat'><div class='chat-box' id='C1'>Fake</div></div>",
        # Not a number.
        "<div class='maincardchat' data-id='x1'></div>",
        # No #C{postId}.
        post_html(90401, "Fake").replace("id='C90401'", "id='C1'"),
        # No sender before the text.
        post_html(90401, "Fake").replace(
            "<small class='opacity-6'>Student One</small>", ""
        ),
        # An empty sender.
        post_html(90401, "Fake", sender=" "),
        # A time in another format.
        post_html(90401, "Fake").replace("12/5/2026 3:04:05 PM", "2026-12-05 15:04"),
    ],
)
def test_a_post_without_what_it_needs_is_layout_changed(html: str) -> None:
    with pytest.raises(LayoutChanged):
        parse_posts(posts_body(f"<div class='chat-box-wrapper'>{html}</div>"))


def test_deleted_post_has_no_text() -> None:
    html = post_html(90402, "<p>This message has been deleted</p>")

    (post,) = parse_posts(posts_body(html)).posts

    assert post.deleted
    assert post.text == ""
    assert post.posted_at == datetime(2026, 12, 5, 15, 4, 5)
