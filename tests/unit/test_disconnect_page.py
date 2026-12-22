"""The "disconnect all devices" page (T057): served over HTTP, with the fake CMS."""

import asyncio
import dataclasses
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from html import escape, unescape
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx2
import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms
from hosted_app import NoCredentials, serve
from mcp.server.auth.provider import AccessToken

from giu_cms_mcp.auth.disconnect import Disconnector
from giu_cms_mcp.config import Secret
from giu_cms_mcp.web import disconnect
from giu_cms_mcp.web.app import WebSettings, create_hosted_server, create_web_app
from giu_cms_mcp.web.disconnect import DisconnectPage, add_disconnect_page
from giu_cms_mcp.web.login import (
    DISCONNECT_PATH,
    CmsCredentialCheck,
    LoginAttempt,
    LoginOutcome,
    load_strings,
)

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

SETTINGS = WebSettings()
TEXT = load_strings()
WEBSITE = "https://giu-mcp.example.com"
USER_ID = UUID(int=7)


class RecordingLimiter:
    def __init__(self, wait: float | None = None, *, fail: bool = False) -> None:
        self.wait = wait
        self.fail = fail
        self.asked: list[LoginAttempt] = []
        self.recorded: list[tuple[str, str | None, LoginOutcome]] = []

    async def retry_after(self, attempt: LoginAttempt) -> float | None:
        self.asked.append(attempt)
        if self.fail:
            raise RuntimeError("database down")
        return self.wait

    async def record(self, attempt: LoginAttempt, outcome: LoginOutcome) -> None:
        self.recorded.append(
            (attempt.username.get_secret_value(), attempt.client_ip, outcome)
        )


class Users:
    def __init__(self, *, known: bool = True) -> None:
        self.known = known
        self.asked: list[str] = []

    async def user_id_for(self, username: Secret[str]) -> UUID | None:
        self.asked.append(username.get_secret_value())
        return USER_ID if self.known else None


class RecordingDisconnector:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.disconnected: list[UUID] = []

    async def disconnect_all(self, user_id: UUID) -> None:
        if self.fail:
            raise RuntimeError("database down")
        self.disconnected.append(user_id)


class NoTokens:
    async def verify_token(self, token: str) -> AccessToken | None:
        return None


@dataclasses.dataclass
class Site:
    url: str
    users: Users
    disconnector: RecordingDisconnector
    limiter: RecordingLimiter
    page: DisconnectPage

    def browser(self) -> httpx2.Client:
        return httpx2.Client(base_url=self.url, follow_redirects=False)


@contextmanager
def site(
    fake_cms: FakeCms,
    *,
    users: Users | None = None,
    disconnector: RecordingDisconnector | None = None,
    limiter: RecordingLimiter | None = None,
    public_url: str = SETTINGS.public_url,
    site_url: str | None = WEBSITE,
) -> Iterator[Site]:
    users = users or Users()
    disconnector = disconnector or RecordingDisconnector()
    limiter = limiter or RecordingLimiter()
    page = DisconnectPage(
        public_url=public_url,
        users=users,
        disconnector=disconnector,
        check=CmsCredentialCheck(transport=fake_cms),
        limiter=limiter,
        site_url=site_url,
    )
    server = create_hosted_server(
        SETTINGS, token_verifier=NoTokens(), source=NoCredentials()
    )
    add_disconnect_page(server, page)
    with serve(create_web_app(SETTINGS, server)) as url:
        yield Site(url, users, disconnector, limiter, page)


def open_form(browser: httpx2.Client) -> str:
    """Open the page; returns the CSRF token from its form."""
    response = browser.get(DISCONNECT_PATH)
    assert response.status_code == 200, response.text
    match = re.search(r'name="csrf" value="([^"]+)"', response.text)
    assert match
    return match.group(1)


def submit(
    browser: httpx2.Client,
    csrf: str,
    *,
    username: str = FAKE_USERNAME,
    password: str = FAKE_PASSWORD,
) -> httpx2.Response:
    return browser.post(
        DISCONNECT_PATH,
        data={
            "csrf": csrf,
            "username": username,
            "password": password,
            "action": "disconnect",
        },
    )


def error_messages(html: str) -> list[str]:
    summary = re.search(r'<div class="error-summary".*?</div>', html)
    assert summary, html
    return [
        unescape(m) for m in re.findall(r'<a href="#\w+">([^<]+)</a>', summary.group(0))
    ]


def test_the_right_password_disconnects_every_device(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = submit(browser, open_form(browser), username=f" {FAKE_USERNAME} ")

    assert response.status_code == 200
    assert escape(TEXT["disconnected_all"]) in response.text
    assert len(fake_cms.authenticate_messages()) == 1
    assert s.users.asked == [FAKE_USERNAME]
    assert s.disconnector.disconnected == [USER_ID]
    assert s.limiter.recorded == [(FAKE_USERNAME, "127.0.0.1", LoginOutcome.SUCCEEDED)]
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("giu_disconnect=") and "Max-Age=0" in cookie


def test_a_wrong_password_disconnects_nothing_and_counts(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = submit(browser, open_form(browser), password="Wrong-Passw0rd!")

    assert response.status_code == 200
    assert error_messages(response.text) == [TEXT["wrong_credentials"]]
    # One NTLM authentication, and nothing was sent after its 401.
    [authenticate] = fake_cms.authenticate_messages()
    assert fake_cms.requests[-1] is authenticate
    assert s.users.asked == [] and s.disconnector.disconnected == []
    assert s.limiter.recorded == [
        (FAKE_USERNAME, "127.0.0.1", LoginOutcome.WRONG_CREDENTIALS)
    ]
    assert f'value="{FAKE_USERNAME}"' in response.text
    assert "Wrong-Passw0rd!" not in response.text


def test_a_blocked_attempt_never_reaches_the_cms(fake_cms: FakeCms) -> None:
    with site(fake_cms, limiter=RecordingLimiter(wait=90)) as s, s.browser() as b:
        response = submit(b, open_form(b))

    assert response.status_code == 429
    assert response.headers["retry-after"] == "90"
    assert error_messages(response.text) == [
        "Too many attempts. Try again in 2 minutes."
    ]
    [attempt] = s.limiter.asked
    assert attempt.username.get_secret_value() == FAKE_USERNAME
    assert s.limiter.recorded == [] and fake_cms.requests == []
    assert s.disconnector.disconnected == []


def test_a_failing_limiter_refuses_the_attempt(fake_cms: FakeCms) -> None:
    with site(fake_cms, limiter=RecordingLimiter(fail=True)) as s, s.browser() as b:
        response = submit(b, open_form(b))

    assert response.status_code == 503
    assert error_messages(response.text) == [TEXT["cms_unavailable"]]
    assert fake_cms.requests == [] and s.disconnector.disconnected == []


@pytest.mark.parametrize("csrf", ["", "forged"])
def test_a_post_from_another_site_is_refused(fake_cms: FakeCms, csrf: str) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        open_form(browser)
        response = submit(browser, csrf)
    with site(fake_cms) as s2, s2.browser() as browser:
        no_cookie = submit(browser, "token-without-cookie")

    for refused, limiter in ((response, s.limiter), (no_cookie, s2.limiter)):
        assert refused.status_code == 403
        assert error_messages(refused.text) == [TEXT["disconnect_form_expired"]]
        assert limiter.asked == []
    assert fake_cms.requests == []
    assert s.disconnector.disconnected == s2.disconnector.disconnected == []


def test_empty_fields_are_errors_without_a_cms_request(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = submit(browser, open_form(browser), username=" ", password="")

    assert response.status_code == 200
    assert error_messages(response.text) == [
        TEXT["enter_username"],
        TEXT["enter_password"],
    ]
    assert fake_cms.requests == [] and s.limiter.asked == []


def test_overlong_input_is_refused_without_a_cms_request(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = submit(browser, open_form(browser), password="x" * 1000)

    assert error_messages(response.text) == [TEXT["wrong_credentials"]]
    assert fake_cms.requests == [] and s.limiter.asked == []


@pytest.mark.parametrize(
    "typed", [f"GIUAS\\{FAKE_USERNAME}", f"{FAKE_USERNAME}@giu-uni.de"]
)
def test_the_domain_prefix_disconnects_the_same_student(
    fake_cms: FakeCms, typed: str
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = submit(browser, open_form(browser), username=typed)

    assert response.status_code == 200
    assert escape(TEXT["disconnected_all"]) in response.text
    # The same username the login page stored, so "disconnect all" finds it (T066).
    assert s.users.asked == [FAKE_USERNAME]
    assert s.disconnector.disconnected == [USER_ID]
    assert s.limiter.recorded == [(FAKE_USERNAME, "127.0.0.1", LoginOutcome.SUCCEEDED)]


@pytest.mark.parametrize(
    "username", ["OTHER\\student", "GIUAS\\", "a/b", "@giu-uni.de"]
)
def test_a_username_that_cant_be_a_giu_account_is_refused_without_a_cms_request(
    fake_cms: FakeCms, username: str
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = submit(browser, open_form(browser), username=username)

    assert response.status_code == 200
    assert error_messages(response.text) == [TEXT["wrong_credentials"]]
    assert fake_cms.requests == [] and s.limiter.asked == []
    assert s.disconnector.disconnected == []


def test_a_student_without_connections_sees_the_same_confirmation(
    fake_cms: FakeCms,
) -> None:
    with site(fake_cms, users=Users(known=False)) as s, s.browser() as browser:
        response = submit(browser, open_form(browser))

    assert response.status_code == 200
    assert escape(TEXT["disconnected_all"]) in response.text
    assert s.disconnector.disconnected == []


def test_a_failed_disconnect_says_nothing_changed(fake_cms: FakeCms) -> None:
    failing = RecordingDisconnector(fail=True)
    with site(fake_cms, disconnector=failing) as s, s.browser() as browser:
        response = submit(browser, open_form(browser))

    assert response.status_code == 500
    assert escape(TEXT["disconnect_failed"]) in response.text
    assert s.limiter.recorded[-1][2] == LoginOutcome.SUCCEEDED


def test_the_password_is_never_logged(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    with site(fake_cms) as s, s.browser() as browser:
        csrf = open_form(browser)
        submit(browser, csrf, password="Wrong-Passw0rd!")
        submit(browser, csrf)
        kept = repr(vars(s.page))

    for record in caplog.records:
        logged = (record.getMessage() + repr(record.__dict__)).lower()
        for secret in [FAKE_PASSWORD, "Wrong-Passw0rd!", FAKE_USERNAME]:
            assert secret.lower() not in logged, record.getMessage()
    assert FAKE_PASSWORD not in kept and "Wrong-Passw0rd!" not in kept
    events = [r.msg for r in caplog.records if r.name == disconnect.__name__]
    assert events == [
        "disconnect_page_shown",
        "disconnect_wrong_credentials",
        "disconnect_all_succeeded",
    ]


def test_the_page_is_accessible_and_strict(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = browser.get(DISCONNECT_PATH)

    html = response.text
    assert '<html lang="en" dir="ltr">' in html
    assert '<label for="username">GIU username</label>' in html
    assert '<label for="password">Password</label>' in html
    assert 'autocomplete="current-password"' in html
    assert '<form class="login" method="post" action="/disconnect"' in html
    assert escape(TEXT["disconnect_one"]) in html
    privacy = f'<a href="{WEBSITE}/privacy/" hreflang="en">'
    assert f"{privacy}{TEXT['privacy_link']}</a>" in html
    assert f"{privacy}{TEXT['privacy']}</a>" in html
    assert f'<a href="{WEBSITE}/" hreflang="en">About GIU MCP</a>' in html
    headers = response.headers
    assert headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    cookie = headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie


def test_over_https_the_cookie_is_secure_and_host_only(fake_cms: FakeCms) -> None:
    with site(fake_cms, public_url="https://mcp.example.com") as s:
        response = httpx2.get(f"{s.url}{DISCONNECT_PATH}")

    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-giu_disconnect=")
    assert "secure" in cookie.lower()


def test_every_string_the_page_uses_exists() -> None:
    source = Path(disconnect.__file__).read_text(encoding="utf-8")
    used = set(re.findall(r'(?:t|self\._text)\[["\'](\w+)["\']\]', source))
    for title, message in re.findall(r'_message\(\s*\d+, "(\w+)", "(\w+)"\)', source):
        used |= {title, message}
    assert len(used) > 10 and used <= TEXT.keys()


AR = load_strings("ar")


def test_the_page_and_its_messages_are_in_arabic(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        browser.headers["accept-language"] = "ar"
        page = browser.get(DISCONNECT_PATH)
        csrf = re.search(r'name="csrf" value="([^"]+)"', page.text)
        assert csrf
        wrong = submit(browser, csrf.group(1), password="Wrong-Passw0rd!")
        done = submit(browser, csrf.group(1))

    assert '<html lang="ar" dir="rtl">' in page.text
    assert page.headers["content-language"] == "ar"
    assert (
        f'<a href="{WEBSITE}/privacy/" hreflang="en">{AR["privacy_link"]}</a>'
        in page.text
    )
    assert f'<a href="{WEBSITE}/" hreflang="en">{AR["about_site"]}</a>' in page.text
    assert f'<label for="username">{AR["username_label"]}</label>' in page.text
    assert escape(AR["disconnect_intro"]) in page.text
    assert 'href="/disconnect?lang=en" hreflang="en" lang="en">EN</a>' in page.text
    assert error_messages(wrong.text) == [AR["wrong_credentials"]]
    assert '<html lang="ar" dir="rtl">' in done.text
    assert escape(AR["disconnected_all"]) in done.text
    assert s.disconnector.disconnected == [USER_ID]


def test_the_language_switch_is_saved_for_the_disconnect_page(
    fake_cms: FakeCms,
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        chosen = browser.get(DISCONNECT_PATH, params={"lang": "ar"})
        again = browser.get(DISCONNECT_PATH)

    cookies = chosen.headers.get_list("set-cookie")
    assert any(c.startswith("giu_lang=ar;") for c in cookies)
    assert any(c.startswith("giu_disconnect=") for c in cookies)
    assert '<html lang="ar" dir="rtl">' in again.text


class FakeVault:
    def __init__(self) -> None:
        self.users: dict[UUID, set[UUID]] = {USER_ID: {UUID(int=1), UUID(int=2)}}

    async def delete_connection(self, connection_id: UUID) -> UUID | None:
        for user_id, connection_ids in list(self.users.items()):
            if connection_id in connection_ids:
                connection_ids.discard(connection_id)
                if not connection_ids:
                    del self.users[user_id]
                return user_id
        return None

    async def delete_user(self, user_id: UUID) -> bool:
        return self.users.pop(user_id, None) is not None


def test_every_disconnect_resets_the_students_cms_session() -> None:
    vault = FakeVault()
    reset: list[UUID] = []

    async def on_disconnected(user_id: UUID) -> None:
        reset.append(user_id)

    disconnector = Disconnector(vault, on_disconnected=on_disconnected)
    asyncio.run(disconnector.connection_revoked(UUID(int=1)))
    asyncio.run(disconnector.connection_revoked(UUID(int=99)))  # already gone
    assert vault.users == {USER_ID: {UUID(int=2)}}
    asyncio.run(disconnector.disconnect_all(USER_ID))
    assert vault.users == {}
    assert reset == [USER_ID, USER_ID]


def test_a_failing_reset_does_not_undo_the_disconnect(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def on_disconnected(user_id: UUID) -> Any:
        raise RuntimeError("pool down")

    vault = FakeVault()
    disconnector = Disconnector(vault, on_disconnected=on_disconnected)
    asyncio.run(disconnector.disconnect_all(USER_ID))

    assert vault.users == {}
    assert "disconnected_hook_failed" in [r.msg for r in caplog.records]
