"""Hosted mode: the MCP server over Streamable HTTP, behind the bearer gate (T051).

The app is served by uvicorn on a free loopback port, as in production, and the
SDK's HTTP client talks to it.
"""

import asyncio
import base64
import ipaddress
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, cast

import httpx2
import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_PATH, FakeCms, Page
from hosted_app import NoCredentials, fake_pool_factory, serve
from mcp.client import Client
from mcp.client.oauth import BearerAuth
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver import Context

from giu_cms_mcp.auth.oauth import SCOPE
from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.rate_limiter import RateLimiter
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import ConfigError, Secret
from giu_cms_mcp.server import (
    SERVER_NAME,
    GiuServer,
    ServerState,
    server_icons,
    server_version,
    user_context,
)
from giu_cms_mcp.web.app import (
    DEFAULT_PUBLIC_URL,
    WebSettings,
    create_hosted_server,
    create_web_app,
    load_web_settings,
    main,
    token_user_id,
)
from giu_cms_mcp.web.icons import ICONS, add_icons
from giu_cms_mcp.web.website import add_website_redirects

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

SETTINGS = WebSettings()
TOKENS = {"alice-token": "alice", "bob-token": "bob"}
MCP_HEADERS = {"accept": "application/json, text/event-stream"}
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
OLD_SESSION = {"mcp-session-id": "0123456789abcdef0123456789abcdef"}
"""A session ID this server never issued, as after a restart."""


class StaticTokens:
    """Accepts the tokens in `TOKENS`, issued for this server unless `resource` says otherwise."""

    def __init__(self, resource: str = SETTINGS.resource_url) -> None:
        self.resource = resource

    async def verify_token(self, token: str) -> AccessToken | None:
        if token not in TOKENS:
            return None
        return AccessToken(
            token=token,
            client_id="test-client",
            scopes=[SCOPE],
            resource=self.resource,
            subject=TOKENS[token],
        )


class RecordingSource:
    """Every user gets the fake CMS account; records whose credentials were asked for."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def credentials(self, user_id: str) -> CmsCredentials:
        self.asked.append(user_id)
        return CmsCredentials(
            Secret(FAKE_USERNAME), nt_hash_from_password(Secret(FAKE_PASSWORD))
        )

    async def mark_invalid(self, user_id: str) -> None:
        return None


def hosted_server(fake_cms: FakeCms, source: Any = None) -> GiuServer:
    return create_hosted_server(
        SETTINGS,
        token_verifier=StaticTokens(),
        source=source or NoCredentials(),
        pool_factory=fake_pool_factory(fake_cms),
    )


def test_lists_the_tools_over_http_with_a_valid_token(fake_cms: FakeCms) -> None:
    app = create_web_app(SETTINGS, hosted_server(fake_cms))

    async def run(url: str) -> tuple[str | None, list[str]]:
        async with Client(f"{url}/mcp", auth=BearerAuth("alice-token")) as client:
            info = client.server_info
            tools = await client.list_tools()
        return info.name if info else None, [tool.name for tool in tools.tools]

    with serve(app) as url:
        name, tools = asyncio.run(run(url))

    assert name == SERVER_NAME
    assert tools == [
        "list_courses",
        "get_course",
        "get_announcements",
        "get_notifications",
        "get_notification",
        "overview",
        "get_group_chat",
        "read_file",
        "view_page",
        "outline",
        "search",
        "sync",
        "search_archive",
        "get_exam_seats",
        "get_attendance_warnings",
        "get_portal_service_status",
        "get_my_schedule",
        "get_midterm_results",
        "get_pending_evaluations",
        "get_course_grades",
        "get_transcript",
        "get_attendance_detail",
        "get_previous_semester_grades",
        "telegram_link",
        "get_notification_settings",
        "set_notification_settings",
    ]
    assert fake_cms.requests == []


@pytest.mark.parametrize(
    "authorization",
    [None, "Bearer wrong-token", "Basic YWxpY2U6eA==", "alice-token"],
    ids=["no-header", "unknown-token", "basic", "no-scheme"],
)
@pytest.mark.parametrize("session", [{}, OLD_SESSION], ids=["", "old-session"])
def test_rejects_requests_without_a_valid_token(
    fake_cms: FakeCms, authorization: str | None, session: dict[str, str]
) -> None:
    app = create_web_app(SETTINGS, hosted_server(fake_cms))
    headers = {**MCP_HEADERS, **session}
    if authorization is not None:
        headers["authorization"] = authorization

    with serve(app) as url:
        response = httpx2.post(f"{url}/mcp", json=PING, headers=headers)
        metadata = httpx2.get(f"{url}/.well-known/oauth-protected-resource/mcp")

    assert response.status_code == 401
    challenge = response.headers["www-authenticate"]
    assert challenge.startswith("Bearer ")
    assert (
        f'resource_metadata="{DEFAULT_PUBLIC_URL}'
        '/.well-known/oauth-protected-resource/mcp"' in challenge
    )
    assert metadata.status_code == 200
    assert metadata.json()["resource"] == SETTINGS.resource_url
    assert fake_cms.requests == []


def test_rejects_a_token_issued_for_another_server(fake_cms: FakeCms) -> None:
    server = create_hosted_server(
        SETTINGS,
        token_verifier=StaticTokens(resource="https://other.example.com/mcp"),
        source=NoCredentials(),
        pool_factory=fake_pool_factory(fake_cms),
    )

    with serve(create_web_app(SETTINGS, server)) as url:
        response = httpx2.post(
            f"{url}/mcp",
            json=PING,
            headers={**MCP_HEADERS, "authorization": "Bearer alice-token"},
        )

    assert response.status_code == 401


def test_rejects_a_host_other_than_the_public_one(fake_cms: FakeCms) -> None:
    app = create_web_app(SETTINGS, hosted_server(fake_cms))

    with serve(app) as url:
        response = httpx2.post(
            f"{url}/mcp",
            json=PING,
            headers={
                **MCP_HEADERS,
                "authorization": "Bearer alice-token",
                "host": "attacker.example.com",
            },
        )

    assert response.status_code == 421


def test_over_https_every_response_has_hsts(fake_cms: FakeCms) -> None:
    https = WebSettings(public_url="https://mcp.example.com")
    server = create_hosted_server(
        https,
        token_verifier=StaticTokens(resource=https.resource_url),
        source=NoCredentials(),
        pool_factory=fake_pool_factory(fake_cms),
    )

    with serve(create_web_app(https, server)) as url:
        responses = [
            httpx2.get(f"{url}/.well-known/oauth-protected-resource/mcp"),
            httpx2.post(f"{url}/mcp", json=PING, headers=MCP_HEADERS),
            httpx2.get(f"{url}/no-such-page"),
        ]
    with serve(create_web_app(SETTINGS, hosted_server(fake_cms))) as url:
        plain = httpx2.get(f"{url}/.well-known/oauth-protected-resource/mcp")

    assert [r.status_code for r in responses] == [200, 401, 404]
    for response in responses:
        assert response.headers.get_list("strict-transport-security") == [
            "max-age=31536000"
        ]
    assert "strict-transport-security" not in plain.headers


def test_tool_calls_run_as_the_token_subject(fake_cms: FakeCms) -> None:
    source = RecordingSource()
    server = hosted_server(fake_cms, source)

    # A test-only tool that returns the caller's user ID after one CMS request.
    @server.tool()
    async def whoami(ctx: Context[ServerState, Any]) -> str:
        user = user_context(ctx)
        await user.cms_get("/")
        return user.user_id

    async def call(url: str, token: str) -> str:
        async with Client(f"{url}/mcp", auth=BearerAuth(token)) as client:
            result = await client.call_tool("whoami", {})
        assert not result.is_error, result
        return str(result.structured_content)

    with serve(create_web_app(SETTINGS, server)) as url:
        users = [
            asyncio.run(call(url, token)) for token in ("alice-token", "bob-token")
        ]

    assert "alice" in users[0] and "bob" not in users[0]
    assert "bob" in users[1] and "alice" not in users[1]
    assert source.asked == ["alice", "bob"]


def post_tool_call(
    url: str, token: str, tool: str, *, session: dict[str, str] = OLD_SESSION
) -> httpx2.Response:
    """A `tools/call` POST on its own: no `initialize` before it.

    Sent by hand, because the SDK's client may use the newer protocol, which has no
    sessions in either mode.
    """
    return httpx2.post(
        f"{url}/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": {}},
        },
        headers={
            **MCP_HEADERS,
            **session,
            "authorization": f"Bearer {token}",
            "mcp-protocol-version": "2025-06-18",
        },
    )


@pytest.mark.parametrize("session", [{}, OLD_SESSION], ids=["none", "unknown"])
def test_a_tool_call_needs_no_session(
    fake_cms: FakeCms, session: dict[str, str]
) -> None:
    server = hosted_server(fake_cms)

    @server.tool()
    async def whoami(ctx: Context[ServerState, Any]) -> str:
        return token_user_id(ctx)

    with serve(create_web_app(SETTINGS, server)) as url:
        response = post_tool_call(url, "alice-token", "whoami", session=session)

    assert response.status_code == 200, response.text
    assert "alice" in response.text
    assert "mcp-session-id" not in response.headers


@pytest.mark.parametrize("method", ["GET", "DELETE"])
def test_only_post_is_served(fake_cms: FakeCms, method: str) -> None:
    headers = {**MCP_HEADERS, **OLD_SESSION}

    with serve(create_web_app(SETTINGS, hosted_server(fake_cms))) as url:
        refused = httpx2.request(method, f"{url}/mcp", headers=headers)
        response = httpx2.request(
            method,
            f"{url}/mcp",
            headers={**headers, "authorization": "Bearer alice-token"},
        )

    assert refused.status_code == 401
    assert response.status_code == 405
    assert response.headers["allow"] == "POST"


def test_concurrent_students_with_one_session_id_stay_apart_and_log_in_once(
    fake_cms: FakeCms,
) -> None:
    bob_cms = FakeCms(fake_cms._nt_hash, username="bob", response_delay=0.05)
    fake_cms.response_delay = 0.05
    fake_cms.pages[HOME_PATH] = Page(body="Courses of alice")
    bob_cms.pages[HOME_PATH] = Page(body="Courses of bob")

    class TwoStudents(RecordingSource):
        async def credentials(self, user_id: str) -> CmsCredentials:
            username = {"alice": FAKE_USERNAME, "bob": "bob"}[user_id]
            return CmsCredentials(
                Secret(username), nt_hash_from_password(Secret(FAKE_PASSWORD))
            )

    def pool_factory(source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            is_bob = credentials.username.get_secret_value() == "bob"
            return CmsClient(
                credentials.username,
                credentials.nt_hash,
                transport=bob_cms if is_bob else fake_cms,
            )

        return SessionPool(source, client_factory=client)

    server = create_hosted_server(
        SETTINGS,
        token_verifier=StaticTokens(),
        source=TwoStudents(),
        pool_factory=pool_factory,
    )

    @server.tool()
    async def home(ctx: Context[ServerState, Any]) -> str:
        return (await user_context(ctx).cms_get(HOME_PATH)).text

    students = ["alice", "bob"] * 4
    with (
        serve(create_web_app(SETTINGS, server)) as url,
        ThreadPoolExecutor(len(students)) as threads,
    ):
        replies = list(
            threads.map(
                lambda name: post_tool_call(url, f"{name}-token", "home").text, students
            )
        )
        # Later requests still use the pool of the first ones.
        replies += [post_tool_call(url, f"{n}-token", "home").text for n in students]

    for name, reply in zip(students * 2, replies, strict=True):
        other = "bob" if name == "alice" else "alice"
        assert f"Courses of {name}" in reply
        assert f"Courses of {other}" not in reply
    assert (fake_cms.logins, bob_cms.logins) == (1, 1)


def test_a_password_refused_after_the_client_left_is_never_sent_again(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="giu_cms_mcp")
    sent, answer = threading.Event(), threading.Event()

    class SlowRefusal(FakeCms):
        """Refuses the login, but only once `answer` is set."""

        def send(self, *args: Any, **kwargs: Any) -> Any:
            response = super().send(*args, **kwargs)
            if self.requests[-1].ntlm_message_type == 3:
                sent.set()
                assert answer.wait(10)
            return response

    class Invalidated(RecordingSource):
        def __init__(self) -> None:
            super().__init__()
            self.invalid: list[str] = []

        async def mark_invalid(self, user_id: str) -> None:
            self.invalid.append(user_id)

    cms = SlowRefusal(bytes(16))
    source = Invalidated()

    async def leave_during_the_login(url: str) -> None:
        call = asyncio.create_task(leaving_client(url))
        assert await asyncio.to_thread(sent.wait, 10)
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)

    async def leaving_client(url: str) -> None:
        async with httpx2.AsyncClient() as client:
            await client.post(
                f"{url}/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "list_courses", "arguments": {}},
                },
                headers={**MCP_HEADERS, "authorization": "Bearer alice-token"},
            )

    def outcomes() -> list[str]:
        return [
            cast(Any, record).outcome
            for record in caplog.records
            if record.getMessage() == "tool_call"
        ]

    with (
        serve(create_web_app(SETTINGS, hosted_server(cms, source))) as url,
        ThreadPoolExecutor(1) as threads,
    ):
        asyncio.run(leave_during_the_login(url))
        deadline = time.monotonic() + 10
        while not outcomes() and time.monotonic() < deadline:
            time.sleep(0.01)
        # The app asks again while the CMS still hasn't answered.
        again = threads.submit(post_tool_call, url, "alice-token", "list_courses")
        time.sleep(0.2)
        answer.set()
        replies = [again.result().text]
        replies.append(post_tool_call(url, "alice-token", "list_courses").text)

    assert outcomes() == ["cancelled", "auth_invalid", "auth_invalid"]
    assert all("auth_invalid" in reply for reply in replies)
    assert len(cms.authenticate_messages()) == 1
    assert source.invalid


def test_a_client_that_leaves_while_its_call_waits_ends_it_as_cancelled(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="giu_cms_mcp")
    waiting = threading.Event()

    async def sleep(seconds: float) -> None:
        waiting.set()
        await asyncio.sleep(0.01)

    # The clock stands still, so the wait can only end because the client left.
    limiter = RateLimiter(clock=lambda: 1000.0, async_sleep=sleep)
    while limiter.available("alice"):
        limiter.acquire("alice")

    def pool_factory(source: CredentialSource) -> SessionPool:
        return SessionPool(
            source,
            client_factory=lambda c: CmsClient(
                c.username, c.nt_hash, transport=fake_cms
            ),
            rate_limiter=limiter,
        )

    server = create_hosted_server(
        SETTINGS,
        token_verifier=StaticTokens(),
        source=RecordingSource(),
        pool_factory=pool_factory,
    )

    async def leaving_client(url: str) -> None:
        async with httpx2.AsyncClient() as client:
            await client.post(
                f"{url}/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "list_courses", "arguments": {}},
                },
                headers={**MCP_HEADERS, "authorization": "Bearer alice-token"},
            )

    async def leave_while_waiting(url: str) -> None:
        call = asyncio.create_task(leaving_client(url))
        assert await asyncio.to_thread(waiting.wait, 10)
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)

    def outcomes() -> list[str]:
        return [
            cast(Any, record).outcome
            for record in caplog.records
            if record.getMessage() == "tool_call"
        ]

    with serve(create_web_app(SETTINGS, server)) as url:
        asyncio.run(leave_while_waiting(url))
        deadline = time.monotonic() + 10
        while not outcomes() and time.monotonic() < deadline:
            time.sleep(0.01)

    assert outcomes() == ["cancelled"]
    assert fake_cms.requests == []


def test_a_hosted_server_needs_exactly_one_way_to_check_tokens() -> None:
    with pytest.raises(ValueError):
        create_hosted_server(SETTINGS, source=NoCredentials())
    with pytest.raises(ValueError):
        create_hosted_server(
            SETTINGS,
            source=NoCredentials(),
            token_verifier=StaticTokens(),
            auth_server_provider=cast(Any, object()),
        )


def test_a_call_without_an_authenticated_user_is_refused(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Outside a request that passed the bearer gate there is no access token.
    with pytest.raises(RuntimeError, match="no authenticated user"):
        token_user_id(cast(Context[Any, Any], None))
    assert [r.getMessage() for r in caplog.records] == ["token_without_subject"]


def test_web_settings_defaults() -> None:
    assert load_web_settings({}) == WebSettings(
        host="127.0.0.1", port=8000, public_url="http://localhost:8000"
    )


@pytest.mark.parametrize(
    ("public_url", "expected"),
    [
        ("https://mcp.example.com", "https://mcp.example.com"),
        ("https://MCP.Example.com/", "https://mcp.example.com"),
        ("https://mcp.example.com:443", "https://mcp.example.com"),
        ("http://localhost:8080", "http://localhost:8080"),
        ("http://[::1]:8000", "http://[::1]:8000"),
    ],
)
def test_web_settings_read_the_environment(public_url: str, expected: str) -> None:
    settings = load_web_settings(
        {"WEB_HOST": "0.0.0.0", "WEB_PORT": "8080", "PUBLIC_URL": public_url}
    )

    assert settings == WebSettings(host="0.0.0.0", port=8080, public_url=expected)
    assert settings.resource_url == f"{expected}/mcp"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("WEB_PORT", "http"),
        ("WEB_PORT", "0"),
        ("WEB_PORT", "70000"),
        ("PUBLIC_URL", "mcp.example.com"),
        ("PUBLIC_URL", "ftp://mcp.example.com"),
        ("PUBLIC_URL", "https://mcp.example.com/mcp"),
        ("PUBLIC_URL", "https://mcp.example.com?x=1"),
        ("PUBLIC_URL", "https://user:secret@mcp.example.com"),
        ("PUBLIC_URL", "https://mcp.example.com:port"),
        ("GIU_TRUSTED_PROXIES", "10.0.0.0/8,proxy.example.com"),
        ("GIU_TRUSTED_PROXIES", "10.0.0.0/33"),
        ("GIU_CMS_GLOBAL_RPS", "0"),
        ("GIU_CMS_GLOBAL_RPS", "-5"),
        ("GIU_CMS_GLOBAL_RPS", "fast"),
        ("GIU_CMS_GLOBAL_RPS", "nan"),
        ("GIU_CMS_GLOBAL_RPS", "inf"),
        ("GIU_PORTAL_GLOBAL_RPS", "0"),
        ("GIU_PORTAL_GLOBAL_RPS", "five"),
        ("SITE_URL", "giu-mcp.example.com"),
        ("SITE_URL", "ftp://giu-mcp.example.com"),
        ("SITE_URL", "https://giu-mcp.example.com/privacy/"),
        ("SITE_URL", "https://giu-mcp.example.com#top"),
        ("SITE_URL", "https://user:secret@giu-mcp.example.com"),
        ("TELEGRAM_BOT_USERNAME", "mcpuni-bot"),
    ],
)
def test_web_settings_reject_invalid_values(name: str, value: str) -> None:
    with pytest.raises(ConfigError, match=name) as exc:
        load_web_settings({name: value})
    assert "secret" not in str(exc.value)


@pytest.mark.parametrize(
    ("site_url", "expected"),
    [
        (None, None),
        ("", None),
        ("https://giu-mcp.example.com", "https://giu-mcp.example.com"),
        ("https://GIU-MCP.Example.com/", "https://giu-mcp.example.com"),
        ("http://localhost:4321", "http://localhost:4321"),
    ],
)
def test_web_settings_read_the_site_url(
    site_url: str | None, expected: str | None
) -> None:
    env = {} if site_url is None else {"SITE_URL": site_url}

    assert load_web_settings(env).site_url == expected


def test_privacy_and_home_redirect_to_the_website(fake_cms: FakeCms) -> None:
    server = hosted_server(fake_cms)
    add_website_redirects(server, "https://giu-mcp.example.com")

    with serve(create_web_app(SETTINGS, server)) as url:
        privacy = httpx2.get(f"{url}/privacy")
        home = httpx2.get(f"{url}/")
        mcp = httpx2.post(f"{url}/mcp", json=PING, headers=MCP_HEADERS)

    assert privacy.status_code == 302
    assert privacy.headers["location"] == "https://giu-mcp.example.com/privacy/"
    assert home.status_code == 302
    assert home.headers["location"] == "https://giu-mcp.example.com/"
    assert mcp.status_code == 401
    assert fake_cms.requests == []


def test_without_a_site_url_nothing_redirects(fake_cms: FakeCms) -> None:
    with serve(create_web_app(SETTINGS, hosted_server(fake_cms))) as url:
        responses = [httpx2.get(f"{url}/privacy"), httpx2.get(f"{url}/")]

    assert [r.status_code for r in responses] == [404, 404]


def test_initialize_names_the_server_with_its_website_and_icons(
    fake_cms: FakeCms,
) -> None:
    settings = WebSettings(site_url="https://giu-mcp.example.com")
    server = create_hosted_server(
        settings,
        token_verifier=StaticTokens(),
        source=NoCredentials(),
        pool_factory=fake_pool_factory(fake_cms),
    )

    async def run(url: str) -> Any:
        async with Client(f"{url}/mcp", auth=BearerAuth("alice-token")) as client:
            return client.server_info

    with serve(create_web_app(settings, server)) as url:
        info = asyncio.run(run(url))

    assert info is not None
    assert (info.name, info.title) == (SERVER_NAME, "GIU MCP")
    assert info.version == server_version() != ""
    assert info.website_url == "https://giu-mcp.example.com/"
    icons = info.icons or []
    inline = icons[0]
    assert (inline.mime_type, inline.sizes) == ("image/png", ["128x128"])
    assert inline.src.startswith("data:image/png;base64,")
    png = base64.b64decode(inline.src.removeprefix("data:image/png;base64,"))
    assert png.startswith(b"\x89PNG") and len(png) < 10_000
    assert [(i.src, i.mime_type, i.sizes) for i in icons[1:]] == [
        (f"{DEFAULT_PUBLIC_URL}/icon-192.png", "image/png", ["192x192"]),
        (f"{DEFAULT_PUBLIC_URL}/icon-512.png", "image/png", ["512x512"]),
        (f"{DEFAULT_PUBLIC_URL}/favicon.svg", "image/svg+xml", ["any"]),
    ]


def test_without_a_public_url_the_server_still_has_the_inline_icon() -> None:
    assert [i.src[:22] for i in server_icons(None)] == ["data:image/png;base64,"]


def test_serves_the_brand_icons_without_a_token(fake_cms: FakeCms) -> None:
    server = hosted_server(fake_cms)
    add_icons(server)

    with serve(create_web_app(SETTINGS, server)) as url:
        icons = {name: httpx2.get(f"{url}/{name}") for name in ICONS}
        missing = httpx2.get(f"{url}/icon-1024.png")

    for name, response in icons.items():
        assert response.status_code == 200, name
        assert response.headers["content-type"] == ICONS[name]
        assert response.headers["cache-control"] == "public, max-age=86400"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-security-policy"] == "default-src 'none'"
    assert icons["icon-512.png"].content.startswith(b"\x89PNG")
    assert icons["favicon.svg"].content.startswith(b"<svg")
    manifest = icons["site.webmanifest"].json()
    assert manifest["name"] == "GIU MCP"
    assert {i["src"] for i in manifest["icons"]} <= {f"/{name}" for name in ICONS}
    assert missing.status_code == 404
    assert fake_cms.requests == []


def test_web_settings_read_the_global_request_caps() -> None:
    assert load_web_settings({}).cms_global_rps == 5
    assert load_web_settings({}).portal_global_rps == 5

    settings = load_web_settings(
        {"GIU_CMS_GLOBAL_RPS": " 2.5 ", "GIU_PORTAL_GLOBAL_RPS": "3"}
    )

    assert (settings.cms_global_rps, settings.portal_global_rps) == (2.5, 3)
    assert load_web_settings({"GIU_CMS_GLOBAL_RPS": ""}).cms_global_rps == 5


def test_web_settings_read_the_bot_username() -> None:
    assert load_web_settings({}).telegram_bot_username is None

    settings = load_web_settings({"TELEGRAM_BOT_USERNAME": "@mcpuni_bot"})

    assert settings.telegram_bot_username == "mcpuni_bot"


def test_web_settings_read_the_trusted_proxies() -> None:
    settings = load_web_settings({"GIU_TRUSTED_PROXIES": " 10.0.0.0/16 , 192.0.2.1,"})

    assert settings.trusted_proxies == (
        ipaddress.ip_network("10.0.0.0/16"),
        ipaddress.ip_network("192.0.2.1/32"),
    )
    assert load_web_settings({"GIU_TRUSTED_PROXIES": ""}).trusted_proxies == ()


def test_web_process_needs_the_hmac_key(capsys: pytest.CaptureFixture[str]) -> None:
    status = main({"DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu"})

    assert status == 1
    err = capsys.readouterr().err
    assert err.startswith("mcp-giu web:")
    assert "GIU_HMAC_KEY" in err


def test_web_process_sets_up_logging_and_the_kill_switch_before_serving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []
    monkeypatch.setattr(
        "giu_cms_mcp.web.app.configure_logging",
        lambda process: calls.append(("logging", process)),
    )
    monkeypatch.setattr(
        "giu_cms_mcp.web.app.configure_kill_switch",
        lambda switch: calls.append(("kill_switch", switch)),
    )
    monkeypatch.setattr(
        "giu_cms_mcp.web.app.uvicorn.run",
        lambda app, **options: calls.append(("serve", options)),
    )

    status = main(
        {
            "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
            "GIU_HMAC_KEY": "fake-hmac-key-" * 3,
            "CMS_PAUSED": "true",
        }
    )

    assert status == 0
    assert [name for name, _ in calls] == ["logging", "kill_switch", "serve"]
    assert calls[0][1] == "web"
    switch = calls[1][1]
    assert isinstance(switch, KillSwitch)
    assert switch.forced
    # uvicorn logs through the JSON handler, not its own.
    assert cast(dict[str, object], calls[2][1])["log_config"] is None
    # No `server: uvicorn` banner.
    assert cast(dict[str, object], calls[2][1])["server_header"] is False


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def test_web_process_serves_mcp_and_the_authorization_server(tmp_path: Path) -> None:
    port = free_port()
    # Nothing listens there: the database is down.
    database_port = free_port()
    env = {
        **os.environ,
        "DATABASE_URL": f"postgresql+psycopg://giu:giu@127.0.0.1:{database_port}/giu",
        "WEB_HOST": "127.0.0.1",
        "WEB_PORT": str(port),
        "PUBLIC_URL": f"http://localhost:{port}",
        "SITE_URL": "https://giu-mcp.example.com",
        "GIU_HMAC_KEY": "fake-hmac-key-" * 3,
    }
    stderr_path = tmp_path / "stderr.txt"
    with stderr_path.open("w", encoding="utf-8") as stderr:
        process = subprocess.Popen(
            [sys.executable, "-m", "giu_cms_mcp", "web"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=stderr,
        )
        try:
            response = None
            deadline = time.monotonic() + 30
            while response is None:
                assert process.poll() is None, stderr_path.read_text("utf-8")
                assert time.monotonic() < deadline, "the web process didn't start"
                try:
                    response = httpx2.post(
                        f"http://127.0.0.1:{port}/mcp",
                        json=PING,
                        headers={**MCP_HEADERS, "authorization": "Bearer alice-token"},
                    )
                except httpx2.TransportError:
                    time.sleep(0.1)
            # Neither needs the database, which isn't running here.
            metadata = httpx2.get(
                f"http://127.0.0.1:{port}/.well-known/oauth-authorization-server"
            )
            login = httpx2.get(f"http://127.0.0.1:{port}/login?request=x")
            health = httpx2.get(f"http://127.0.0.1:{port}/healthz", timeout=10)
            privacy = httpx2.get(f"http://127.0.0.1:{port}/privacy")
        finally:
            process.terminate()
            process.wait(timeout=30)

    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer ")
    assert metadata.status_code == 200
    assert metadata.json()["token_endpoint"] == f"http://localhost:{port}/token"
    # The login page is served; the request ID is unknown, so it has expired.
    assert login.status_code == 400
    assert "expired" in login.text
    # SITE_URL reaches the pages and the redirects (T107).
    assert 'href="https://giu-mcp.example.com/privacy/"' in login.text
    assert privacy.status_code == 302
    assert privacy.headers["location"] == "https://giu-mcp.example.com/privacy/"
    # The health check is wired in, and reports the database down.
    assert health.status_code == 503
    assert health.json() == {"status": "unavailable"}
    assert "hosted mode" in stderr_path.read_text("utf-8")
