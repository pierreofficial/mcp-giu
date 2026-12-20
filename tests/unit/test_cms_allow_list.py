import io
import re

import pytest

from giu_cms_mcp.cms import allow_list
from giu_cms_mcp.cms.allow_list import BlockedRequestError, check_request

CMS = "https://cms.giu-uni.de"


@pytest.mark.parametrize(
    "url",
    [
        f"{CMS}/",
        CMS,
        f"{CMS}:443/",
        f"{CMS}/apps/student/HomePageStn.aspx",
        f"{CMS}/apps/student/ViewAllCourseStn.aspx",
        f"{CMS}/apps/student/CourseViewStn.aspx?id=2617&sid=70",
        f"{CMS}/apps/student/AllNotification.aspx",
        f"{CMS}/apps/student/NotificationStn.aspx?id=123",
        f"{CMS}/Uploads/70/2617/1/GIU_2617_70_1_20261219.pdf",
        f"{CMS}/Uploads/70/2617/1/Week%201%20slides.pptx",
        f"{CMS}/Uploads/70/2617/1/Lecture5_SignalReconstruction%20(1).pdf",
        f"{CMS}/Uploads/70/2617/1/%D9%85%D8%AD%D8%A7%D8%B6%D8%B1%D8%A9.pdf",
        f"{CMS}/apps/student/Chat/StnGroupChat.aspx?id=2617&sid=70",
        f"{CMS}/apps/student/chat/stngroupchat.aspx?id=2617&sid=70",
    ],
)
def test_allowed_gets_pass(url: str) -> None:
    check_request("GET", url)


CHAT_JSON_HEADERS = {"Content-Type": "application/json; charset=utf-8"}
CHAT_BODY = (
    '{"courseid":"2617","seasonid":"70","group":"fake-group",'
    '"userencrypted":"fake-user","userid":"fake-id"}'
)


@pytest.mark.parametrize(
    ("url", "body"),
    [
        (f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts", CHAT_BODY),
        (
            f"{CMS}/apps/student/Chat/StnGroupChat.aspx/getolderposts",
            '{"id":0,' + CHAT_BODY[1:],
        ),
        (f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts", CHAT_BODY.encode()),
        (f"{CMS}/apps/student/chat/stngroupchat.aspx/GETALLPOSTS", CHAT_BODY),
    ],
)
def test_chat_read_posts_pass(url: str, body: str | bytes) -> None:
    check_request("POST", url, body=body, headers=CHAT_JSON_HEADERS)


def test_allowed_get_with_ordinary_headers_and_empty_body_passes() -> None:
    check_request(
        "get",
        f"{CMS}/apps/student/HomePageStn.aspx",
        body=b"",
        headers={
            "User-Agent": "mcp-giu",
            "Accept": "text/html",
            "Connection": "keep-alive",
        },
    )


def test_bytes_header_values_are_read_as_text() -> None:
    url = f"{CMS}/apps/student/HomePageStn.aspx"
    check_request("GET", url, headers={"Connection": b"keep-alive"})
    _blocked("GET", url, headers={"Connection": b"Upgrade"})


def _blocked(method: str, url: str, **kwargs: object) -> BlockedRequestError:
    with pytest.raises(BlockedRequestError) as exc:
        check_request(method, url, **kwargs)  # type: ignore[arg-type]
    return exc.value


EXPLICITLY_BLOCKED = [
    # Goajax2 rates content.
    ("POST", f"{CMS}/apps/student/CourseViewStn.aspx/Goajax2", {"body": '{"x":1}'}),
    ("GET", f"{CMS}/apps/student/CourseViewStn.aspx/GOAJAX2", {}),
    ("POST", f"{CMS}/apps/student/CourseViewStn.aspx/%47oajax2", {}),
    # senddata1 marks content seen.
    ("POST", f"{CMS}/apps/student/CourseViewStn.aspx/senddata1", {"body": '{"x":1}'}),
    ("GET", f"{CMS}/apps/student/CourseViewStn.aspx?op=senddata1", {}),
    # Reading the unseen content on the home page must never mark it seen.
    ("POST", f"{CMS}/apps/student/HomePageStn.aspx/senddata1", {"body": '{"x":1}'}),
    ("GET", f"{CMS}/apps/student/HomePageStn.aspx?op=senddata1", {}),
    # DeleteaPost deletes a chat post.
    ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/DeleteaPost", {"body": "{}"}),
    ("POST", f"{CMS}/apps/student/StnGroupChat.aspx/deleteapost", {}),
    ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts?DeleteaPost", {}),
    ("GET", f"{CMS}/apps/student/Chat/StnGroupChat.aspx?op=DeleteaPost", {}),
    # SignalR: any /signalr path, any WebSocket upgrade.
    ("GET", f"{CMS}/signalr/negotiate", {}),
    ("GET", f"{CMS}/signalr/hubs", {}),
    ("GET", f"{CMS}/signalr/connect?transport=webSockets", {}),
    ("POST", f"{CMS}/SignalR/send", {"body": "data=x"}),
    ("POST", f"{CMS}/apps/student/Chat/signalr/send", {"body": "data=x"}),
    ("GET", "wss://cms.giu-uni.de/signalr/connect", {}),
    ("GET", f"{CMS}/Uploads/SignalR/hubs.pdf", {}),
    ("GET", f"{CMS}/Uploads/%73ignalr/x.pdf", {}),
    (
        "GET",
        f"{CMS}/apps/student/HomePageStn.aspx",
        {"headers": {"Upgrade": "websocket"}},
    ),
    (
        "GET",
        f"{CMS}/apps/student/HomePageStn.aspx",
        {"headers": {"Connection": "Upgrade"}},
    ),
    (
        "POST",
        f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts",
        {"body": "{}", "headers": {"Upgrade": "websocket"}},
    ),
    # Postbacks: ASP.NET hidden fields in the body or the query string.
    (
        "POST",
        f"{CMS}/apps/student/CourseViewStn.aspx?id=2617&sid=70",
        {"body": "__EVENTTARGET=btn&__EVENTARGUMENT=&__VIEWSTATE=fake"},
    ),
    (
        "POST",
        f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts",
        {"body": "__EVENTTARGET=Buttonaddpost&__VIEWSTATE=fake"},
    ),
    (
        "POST",
        f"{CMS}/apps/student/Chat/StnGroupChat.aspx/getolderposts",
        {"body": b'{"__VIEWSTATE":"fake"}'},
    ),
    ("POST", f"{CMS}/apps/student/AllNotification.aspx", {"body": b"__VIEWSTATE=fake"}),
    (
        "POST",
        f"{CMS}/apps/student/AllNotification.aspx",
        {"body": "%5F%5FEVENTTARGET=x"},
    ),
    ("GET", f"{CMS}/apps/student/AllNotification.aspx?__EVENTTARGET=btn", {}),
    ("GET", f"{CMS}/apps/student/AllNotification.aspx?%5F%5FVIEWSTATE=fake", {}),
    ("GET", f"{CMS}/apps/student/AllNotification.aspx?__CALLBACKID=x", {}),
    ("GET", f"{CMS}/apps/student/AllNotification.aspx?__VIEWSTATEFIELDCOUNT=1", {}),
    ("GET", f"{CMS}/apps/student/AllNotification.aspx?__VIEWSTATEX", {}),
    ("GET", f"{CMS}/apps/student/AllNotification.aspx?id=1&__anything=", {}),
    # Method overrides turn an allowed GET into another method.
    (
        "GET",
        f"{CMS}/apps/student/HomePageStn.aspx",
        {"headers": {"X-HTTP-Method-Override": "DELETE"}},
    ),
]


@pytest.mark.parametrize(("method", "url", "kwargs"), EXPLICITLY_BLOCKED)
def test_explicitly_blocked_requests_raise(
    method: str, url: str, kwargs: dict[str, object]
) -> None:
    _blocked(method, url, **kwargs)


@pytest.mark.parametrize(("method", "url", "kwargs"), EXPLICITLY_BLOCKED)
def test_explicit_blocks_win_over_any_allow_rule(
    monkeypatch: pytest.MonkeyPatch, method: str, url: str, kwargs: dict[str, object]
) -> None:
    allow_everything = tuple(
        allow_list.AllowRule(m, re.compile(r".*"), query_allowed=True)
        for m in ("GET", "POST")
    )
    monkeypatch.setattr(allow_list, "ALLOWED", allow_everything)
    check_request(
        "POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts", body="{}"
    )

    _blocked(method, url, **kwargs)


@pytest.mark.parametrize(
    ("method", "url", "body"),
    [
        # The chat allows only its two read PageMethods (exact paths, no query)
        # and a GET of its page.
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetaPost", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/AddaPost", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx?id=2617&sid=70", None),
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts?x=1", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts/", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts/x", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPostsX", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/getolderposts2", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChat.aspx%2FGetallPosts", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/StnGroupChatlist.aspx/GetallPosts", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/Other.aspx/GetallPosts", "{}"),
        ("POST", f"{CMS}/apps/student/StnGroupChat.aspx/GetallPosts", "{}"),
        ("POST", f"{CMS}/apps/student/CourseViewStn.aspx/GetallPosts", "{}"),
        ("POST", f"{CMS}/apps/student/Chat/x/../StnGroupChat.aspx/GetallPosts", "{}"),
        ("GET", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts", None),
        ("GET", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/getolderposts", None),
        ("PUT", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts", "{}"),
        ("DELETE", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/GetallPosts", None),
        ("GET", f"{CMS}/apps/student/Chat/StnGroupChatlist.aspx", None),
        ("GET", f"{CMS}/apps/student/Chat/StnGroupChat.aspx/extra", None),
        ("GET", f"{CMS}/apps/student/Chat/StnGroupChat.aspx", "a=1"),
        ("GET", f"{CMS}/apps/student/Chat/Other.aspx", None),
        # Any other POST.
        ("POST", f"{CMS}/apps/student/HomePageStn.aspx", "a=1"),
        ("POST", f"{CMS}/apps/student/HomePageStn.aspx", None),
        ("POST", f"{CMS}/", None),
        ("POST", f"{CMS}/Uploads/70/2617/1/file.pdf", None),
        # Any other method.
        ("PUT", f"{CMS}/apps/student/HomePageStn.aspx", None),
        ("PATCH", f"{CMS}/apps/student/HomePageStn.aspx", None),
        ("DELETE", f"{CMS}/Uploads/70/2617/1/file.pdf", None),
        ("HEAD", f"{CMS}/apps/student/HomePageStn.aspx", None),
        ("OPTIONS", f"{CMS}/", None),
        ("TRACE", f"{CMS}/", None),
        ("CONNECT", f"{CMS}/", None),
        ("", f"{CMS}/", None),
        ("GET /", f"{CMS}/", None),
        # A GET with a body.
        ("GET", f"{CMS}/apps/student/HomePageStn.aspx", "a=1"),
    ],
)
def test_other_posts_and_methods_raise(method: str, url: str, body: str | None) -> None:
    _blocked(method, url, body=body)


@pytest.mark.parametrize(
    "body",
    [
        (chunk for chunk in [b"__VIEWSTATE=fake"]),
        io.BytesIO(b"__VIEWSTATE=fake"),
        bytearray(b"__VIEWSTATE=fake"),
        {"__VIEWSTATE": "fake"},
    ],
)
def test_bodies_that_cannot_be_inspected_raise(body: object) -> None:
    _blocked("GET", f"{CMS}/apps/student/HomePageStn.aspx", body=body)


@pytest.mark.parametrize(
    "url",
    [
        "http://cms.giu-uni.de/",
        "https://example.com/apps/student/HomePageStn.aspx",
        "https://giu-uni.de/apps/student/HomePageStn.aspx",
        "https://evil.cms.giu-uni.de/",
        "https://cms.giu-uni.de.example.com/",
        "https://cms.giu-uni.de./",
        "https://cms.giu-uni.de@example.com/",
        "https://cms.giu-uni.de:8443/",
        "https://fake-user:fake-password@cms.giu-uni.de/",
        "//example.com/",
        "/apps/student/HomePageStn.aspx",
        "https://[::1/",
        "https://cms.giu-uni.de:notaport/",
    ],
)
def test_other_hosts_and_malformed_urls_raise(url: str) -> None:
    _blocked("GET", url)


@pytest.mark.parametrize(
    "path",
    [
        "/apps/student/",
        "/apps/student/.aspx",
        "/apps/student/HomePageStn.aspx/",
        "/apps/student/HomePageStn.aspx/extra",
        "/apps/student/HomePageStn.aspx;x",
        "/apps/student/Handler.ashx",
        "/apps/admin/Page.aspx",
        "/apps/student/../admin/Page.aspx",
        "/apps/student/%2e%2e/admin/Page.aspx",
        "/apps/student/Home%2FPage.aspx",
        "/Uploads",
        "/Uploads/",
        "/Uploads/70/",
        "/Uploads//70/file.pdf",
        "/Uploads/../apps/student/HomePageStn.aspx",
        "/Uploads/%2E%2E/web.config",
        "/Uploads/70/.",
        "/Uploads/a%2Fb.pdf",
        "/Uploads/a%5Cb.pdf",
        "/Uploads/a\\b.pdf",
        "/Uploads/a%00b.pdf",
        "/web.config",
        "/?x=1",
        "/Uploads/70/2617/1/file.pdf?x=1",
    ],
)
def test_paths_outside_the_patterns_raise(path: str) -> None:
    _blocked("GET", f"{CMS}{path}")


def test_error_names_method_and_path_only() -> None:
    error = _blocked(
        "post",
        f"{CMS}/apps/student/CourseViewStn.aspx?id=2617&sid=70&token=fake-token#frag",
        body="__VIEWSTATE=fake-viewstate&password=fake-password",
    )
    assert str(error) == "Blocked CMS request: POST /apps/student/CourseViewStn.aspx"
    assert (error.method, error.path) == ("POST", "/apps/student/CourseViewStn.aspx")


def test_error_leaves_out_user_info_and_other_hosts() -> None:
    error = _blocked(
        "GET", "https://fake-user:fake-password@example.com/x?q=fake-query"
    )
    assert str(error) == "Blocked CMS request: GET /x"
    assert "fake" not in str(error)


def test_error_escapes_unprintable_characters_and_truncates() -> None:
    error = _blocked("GET\n", f"{CMS}/apps/\u00e9{'a' * 300}")
    message = str(error)
    assert message.isprintable() and message.isascii()
    assert message.startswith("Blocked CMS request: ? /apps/?a")
    assert message.endswith("...")
