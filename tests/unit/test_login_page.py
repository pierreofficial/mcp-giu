"""The login and consent page (T053): served over HTTP, with the fake CMS."""

import asyncio
import dataclasses
import logging
import re
import threading
import time
from collections.abc import Awaitable, Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx2
import pytest
import requests
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from hosted_app import NoCredentials, serve
from mcp.server.auth.provider import AccessToken

from giu_cms_mcp.auth.oauth import (
    LOGIN_PATH,
    ConnectionGrant,
    PendingAuthorization,
)
from giu_cms_mcp.auth.telegram_link import LinkOffer, LinkRefusal
from giu_cms_mcp.cms.client import CmsAuthError
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import Secret
from giu_cms_mcp.store.notifications import NotifierCopy
from giu_cms_mcp.web import login
from giu_cms_mcp.web.app import (
    WebSettings,
    create_hosted_server,
    create_web_app,
)
from giu_cms_mcp.web.client_ip import ClientIp, parse_trusted_proxies
from giu_cms_mcp.web.login import (
    CmsCredentialCheck,
    CmsUnavailableError,
    LoginAttempt,
    LoginOutcome,
    LoginPage,
    SignedInStudent,
    add_login_page,
    load_strings,
)

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

SETTINGS = WebSettings()
TEXT = load_strings()
WEBSITE = "https://giu-mcp.example.com"
REQUEST_ID = "req-1"
CALLBACK = "https://client.example/callback"
FAKE_NT_HASH = nt_hash_from_password(Secret(FAKE_PASSWORD)).get_secret_value()


class FakeRequests:
    """The waiting `/authorize` requests, in memory, like `GiuOAuthProvider`."""

    def __init__(self) -> None:
        self.pending: dict[str, PendingAuthorization] = {}
        self.completed: list[tuple[str, ConnectionGrant]] = []
        self.denied: list[str] = []
        self.fail_completion: Exception | None = None

    def add(
        self,
        request_id: str = REQUEST_ID,
        *,
        client_name: str | None = "Claude",
        redirect_uri: str = CALLBACK,
        lifetime: float = 600,
    ) -> None:
        self.pending[request_id] = PendingAuthorization(
            request_id=request_id,
            client_id="client-1",
            client_name=client_name,
            scopes=["cms.read"],
            resource=SETTINGS.resource_url,
            code_challenge="challenge",
            redirect_uri=redirect_uri,
            redirect_uri_provided_explicitly=True,
            state="s",
            expires_at=time.time() + lifetime,
        )

    def pending_authorization(self, request_id: str) -> PendingAuthorization | None:
        pending = self.pending.get(request_id)
        if pending is None or pending.expires_at <= time.time():
            return None
        return pending

    async def complete_authorization(
        self, request_id: str, grant: ConnectionGrant
    ) -> str:
        if self.fail_completion is not None:
            raise self.fail_completion
        if self.pending.pop(request_id, None) is None:
            raise LookupError(request_id)
        self.completed.append((request_id, grant))
        return f"{CALLBACK}?code=the-code&state=s"

    def deny_authorization(self, request_id: str) -> str:
        if self.pending.pop(request_id, None) is None:
            raise LookupError(request_id)
        self.denied.append(request_id)
        return f"{CALLBACK}?error=access_denied&state=s"


class RecordingVault:
    """Records the students it was given; returns a known connection."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.students: list[SignedInStudent] = []
        self.discarded: list[ConnectionGrant] = []

    async def create_connection(
        self, student: SignedInStudent, connection_key: Secret[bytes]
    ) -> ConnectionGrant:
        self.students.append(student)
        if self.fail:
            raise RuntimeError("vault down")
        return ConnectionGrant(UUID(int=1), UUID(int=2), connection_key)

    async def discard_connection(self, grant: ConnectionGrant) -> None:
        self.discarded.append(grant)


class RecordingLimiter:
    def __init__(self, wait: float | None = None) -> None:
        self.wait = wait
        self.asked: list[LoginAttempt] = []
        self.recorded: list[tuple[str, str | None, LoginOutcome]] = []

    async def retry_after(self, attempt: LoginAttempt) -> float | None:
        self.asked.append(attempt)
        return self.wait

    async def record(self, attempt: LoginAttempt, outcome: LoginOutcome) -> None:
        self.recorded.append(
            (attempt.username.get_secret_value(), attempt.client_ip, outcome)
        )


class NoTokens:
    async def verify_token(self, token: str) -> AccessToken | None:
        return None


TELEGRAM_URL = "https://t.me/mcpuni_bot?start=the-secret-code"


class FakeLinks:
    """Records `start_link` calls; answers with `result` (or raises it).

    `rearm_copy` is what `rearm_offer` answers: a sign-in that would turn
    notifications back on (T123) when set."""

    def __init__(
        self,
        result: LinkOffer | LinkRefusal | Exception | None = None,
        rearm_copy: NotifierCopy | None = None,
    ):
        self.result = result or LinkOffer(
            TELEGRAM_URL, datetime(2026, 9, 1, 12, 30, tzinfo=UTC), relink=False
        )
        self.calls: list[tuple[UUID, CmsCredentials, bool]] = []
        self.rearm_copy = rearm_copy
        self.offers: list[tuple[UUID, CmsCredentials]] = []
        self.rearmed: list[tuple[UUID, NotifierCopy]] = []

    async def start_link(
        self,
        user_id: UUID,
        credentials: Callable[[], Awaitable[CmsCredentials]],
        *,
        fresh_sign_in: bool = False,
    ) -> LinkOffer | LinkRefusal:
        self.calls.append((user_id, await credentials(), fresh_sign_in))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def rearm_offer(
        self, user_id: UUID, credentials: Callable[[], Awaitable[CmsCredentials]]
    ) -> NotifierCopy | None:
        self.offers.append((user_id, await credentials()))
        return self.rearm_copy

    async def rearm(self, user_id: UUID, copy: NotifierCopy) -> bool:
        self.rearmed.append((user_id, copy))
        return True


COPY = NotifierCopy(
    UUID(int=9),
    b"sealed",
    b"n" * 12,
    b"wrapped",
    "v1",
    datetime(2026, 9, 1, tzinfo=UTC),
)


@dataclasses.dataclass
class Site:
    url: str
    requests: FakeRequests
    vault: RecordingVault
    limiter: RecordingLimiter
    page: LoginPage

    def browser(self) -> httpx2.Client:
        return httpx2.Client(base_url=self.url, follow_redirects=False)


@contextmanager
def site(
    fake_cms: FakeCms,
    *,
    vault: RecordingVault | None = None,
    limiter: RecordingLimiter | None = None,
    check: Any = None,
    client_ip: Any = None,
    on_signed_in: Any = None,
    site_url: str | None = WEBSITE,
    notifications: FakeLinks | None = None,
    **request: Any,
) -> Iterator[Site]:
    requests_ = FakeRequests()
    requests_.add(**request)
    vault = vault or RecordingVault()
    limiter = limiter or RecordingLimiter()
    page = LoginPage(
        requests_,
        public_url=SETTINGS.public_url,
        check=check or CmsCredentialCheck(transport=fake_cms),
        vault=vault,
        limiter=limiter,
        client_ip=client_ip,
        on_signed_in=on_signed_in,
        site_url=site_url,
        notifications=notifications,
    )
    server = create_hosted_server(
        SETTINGS, token_verifier=NoTokens(), source=NoCredentials()
    )
    add_login_page(server, page)
    with serve(create_web_app(SETTINGS, server)) as url:
        yield Site(url, requests_, vault, limiter, page)


def open_form(browser: httpx2.Client, request_id: str = REQUEST_ID) -> str:
    """Open the login page; returns the CSRF token from its form."""
    response = browser.get(LOGIN_PATH, params={"request": request_id})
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
    action: str = "connect",
    request_id: str = REQUEST_ID,
    grade_access: bool = False,
    telegram_notify: bool = False,
) -> httpx2.Response:
    data = {
        "request": request_id,
        "csrf": csrf,
        "username": username,
        "password": password,
        "action": action,
    }
    if grade_access:
        data["grade_access"] = "on"
    if telegram_notify:
        data["telegram_notify"] = "on"
    return browser.post(LOGIN_PATH, data=data)


def error_messages(html: str) -> list[str]:
    summary = re.search(r'<div class="error-summary".*?</div>', html)
    assert summary, html
    return [
        unescape(m) for m in re.findall(r'<a href="#\w+">([^<]+)</a>', summary.group(0))
    ]


def test_signs_in_with_one_cms_login_and_returns_to_the_ai_app(
    fake_cms: FakeCms,
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        csrf = open_form(browser)
        response = submit(browser, csrf)

    assert response.status_code == 303
    assert response.headers["location"] == f"{CALLBACK}?code=the-code&state=s"
    assert len(fake_cms.authenticate_messages()) == 1
    [student] = s.vault.students
    assert student.username.get_secret_value() == FAKE_USERNAME
    assert student.nt_hash.get_secret_value() == FAKE_NT_HASH
    assert student.client_id == "client-1"
    [(request_id, grant)] = s.requests.completed
    assert request_id == REQUEST_ID
    assert (grant.connection_id, grant.user_id) == (UUID(int=1), UUID(int=2))
    assert len(grant.connection_key.get_secret_value()) == 32
    assert [outcome for _, _, outcome in s.limiter.recorded] == [LoginOutcome.SUCCEEDED]
    # The binding ends with the sign-in: the cookie is deleted.
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("giu_login_") and "Max-Age=0" in cookie
    assert s.page._bindings == {}


def test_the_grades_box_is_ticked_on_a_new_form(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        page = browser.get(LOGIN_PATH, params={"request": REQUEST_ID}).text

    box = re.search(r'<input id="grade_access"[^>]*>', page)
    assert box and 'type="checkbox"' in box.group(0)
    assert "checked" in box.group(0)
    assert s.vault.students == []


def test_grade_access_is_off_when_the_student_unticks_the_box(
    fake_cms: FakeCms,
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        wrong = submit(browser, open_form(browser), password="Wrong-Passw0rd!")
        right = submit(browser, open_form(browser))

    # A refused attempt keeps the box unticked, as the student left it.
    box = re.search(r'<input id="grade_access"[^>]*>', wrong.text)
    assert box and "checked" not in box.group(0)
    assert right.status_code == 303
    [student] = s.vault.students
    assert student.grade_access is False


def test_ticking_the_grades_box_turns_grade_access_on(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        wrong = submit(
            browser, open_form(browser), password="Wrong-Passw0rd!", grade_access=True
        )
        right = submit(browser, open_form(browser), grade_access=True)

    # A refused attempt keeps the box ticked for the next try.
    box = re.search(r'<input id="grade_access"[^>]*>', wrong.text)
    assert box and "checked" in box.group(0)
    assert right.status_code == 303
    [student] = s.vault.students
    assert student.grade_access is True


def telegram_box(html: str) -> str | None:
    box = re.search(r'<input id="telegram_notify"[^>]*>', html)
    return box.group(0) if box else None


def test_the_telegram_box_is_only_shown_when_notifications_are_set_up(
    fake_cms: FakeCms,
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        without = browser.get(LOGIN_PATH, params={"request": REQUEST_ID}).text
    with site(fake_cms, notifications=FakeLinks()) as s, s.browser() as browser:
        with_ = browser.get(LOGIN_PATH, params={"request": REQUEST_ID}).text

    assert telegram_box(without) is None
    box = telegram_box(with_)
    assert box and 'type="checkbox"' in box and "checked" not in box
    assert escape(TEXT["telegram_notify_label"]) in with_
    assert escape(TEXT["telegram_notify_hint"]) in with_
    assert f'href="{WEBSITE}/notifications/"' in with_


def test_signing_in_with_the_telegram_box_shows_the_risk_and_the_link(
    fake_cms: FakeCms,
) -> None:
    links = FakeLinks()
    with site(fake_cms, notifications=links) as s, s.browser() as browser:
        response = submit(browser, open_form(browser), telegram_notify=True)

    assert response.status_code == 200
    page = response.text
    assert escape(TEXT["telegram_title"]) in page
    assert escape(TEXT["telegram_notify_hint"]) in page
    assert escape(TEXT["telegram_link_once"]) in page
    assert (
        f'<a class="primary" href="{escape(TELEGRAM_URL)}" target="_blank" '
        'rel="noopener noreferrer">'
    ) in page
    # Then on to the AI app, with the authorization code.
    callback = escape(f"{CALLBACK}?code=the-code&state=s")
    assert f'<a class="secondary" href="{callback}">Continue to Claude</a>' in page
    assert response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("giu_login_") and "Max-Age=0" in cookie
    assert s.page._bindings == {}
    [(user_id, credentials, fresh)] = links.calls
    assert user_id == UUID(int=2) and fresh is True
    assert credentials.username.get_secret_value() == FAKE_USERNAME
    assert credentials.nt_hash.get_secret_value() == FAKE_NT_HASH
    assert FAKE_NT_HASH not in page and FAKE_PASSWORD not in page
    [student] = s.vault.students
    assert student.telegram_notify is True


def test_an_unticked_telegram_box_goes_straight_back_to_the_ai_app(
    fake_cms: FakeCms,
) -> None:
    links = FakeLinks()
    with site(fake_cms, notifications=links) as s, s.browser() as browser:
        response = submit(browser, open_form(browser))

    assert response.status_code == 303
    assert links.calls == []


def test_the_telegram_box_is_ignored_when_notifications_are_not_set_up(
    fake_cms: FakeCms,
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = submit(browser, open_form(browser), telegram_notify=True)

    assert response.status_code == 303
    [student] = s.vault.students
    assert student.telegram_notify is False


def test_already_on_notifications_need_no_telegram_page(fake_cms: FakeCms) -> None:
    offer = LinkOffer(TELEGRAM_URL, datetime(2026, 9, 1, tzinfo=UTC), relink=True)
    with (
        site(fake_cms, notifications=FakeLinks(offer)) as s,
        s.browser() as browser,
    ):
        response = submit(browser, open_form(browser), telegram_notify=True)

    assert response.status_code == 303


@pytest.mark.parametrize(
    "result", [LinkRefusal.TRY_AGAIN, LinkRefusal.UNKNOWN_USER, RuntimeError("db")]
)
def test_a_telegram_link_that_fails_still_signs_in(
    fake_cms: FakeCms,
    caplog: pytest.LogCaptureFixture,
    result: LinkRefusal | Exception,
) -> None:
    caplog.set_level(logging.INFO)
    with (
        site(fake_cms, notifications=FakeLinks(result)) as s,
        s.browser() as browser,
    ):
        response = submit(browser, open_form(browser), telegram_notify=True)

    assert response.status_code == 200
    assert escape(TEXT["telegram_failed_title"]) in response.text
    assert escape(TEXT["telegram_failed"]) in response.text
    assert TELEGRAM_URL not in response.text
    callback = escape(f"{CALLBACK}?code=the-code&state=s")
    assert f'href="{callback}"' in response.text
    assert len(s.requests.completed) == 1
    events = [r.getMessage() for r in caplog.records if r.name == login.__name__]
    assert events[-1] in {"login_telegram_link_refused", "login_telegram_link_failed"}


def rearm_box(html: str) -> str | None:
    box = re.search(r'<input id="telegram_rearm"[^>]*>', html)
    return box.group(0) if box else None


def rearm_form(html: str) -> dict[str, str]:
    """The re-arm page's hidden fields."""
    return dict(re.findall(r'type="hidden" name="(\w+)" value="([^"]*)"', html))


def test_signing_in_after_a_401_asks_to_turn_notifications_back_on(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    links = FakeLinks(rearm_copy=COPY)
    with site(fake_cms, notifications=links) as s, s.browser() as browser:
        # The Telegram box is ticked too: turning back on needs no new link.
        page = submit(browser, open_form(browser), telegram_notify=True)
        box = rearm_box(page.text)
        assert page.status_code == 200
        assert box and "checked" in box
        assert escape(TEXT["telegram_rearm_title"]) in page.text
        assert links.rearmed == [] and links.calls == []
        assert FAKE_NT_HASH not in page.text and FAKE_PASSWORD not in page.text

        hidden = rearm_form(page.text)
        response = browser.post(
            LOGIN_PATH, data=hidden | {"action": "rearm", "telegram_rearm": "on"}
        )

    assert response.status_code == 303
    assert response.headers["location"] == f"{CALLBACK}?code=the-code&state=s"
    assert "Max-Age=0" in response.headers["set-cookie"]
    [(user_id, credentials)] = links.offers
    assert user_id == UUID(int=2)
    assert credentials.nt_hash.get_secret_value() == FAKE_NT_HASH
    assert links.rearmed == [(UUID(int=2), COPY)]
    assert s.page._rearms == {} and s.page._bindings == {}
    events = [r.getMessage() for r in caplog.records if r.name == login.__name__]
    assert events[-2:] == ["login_succeeded", "login_rearm_shown"]


def test_an_unticked_rearm_box_leaves_notifications_stopped(
    fake_cms: FakeCms,
) -> None:
    links = FakeLinks(rearm_copy=COPY)
    with site(fake_cms, notifications=links) as s, s.browser() as browser:
        page = submit(browser, open_form(browser))
        response = browser.post(
            LOGIN_PATH, data=rearm_form(page.text) | {"action": "rearm"}
        )

    assert response.status_code == 303
    assert response.headers["location"] == f"{CALLBACK}?code=the-code&state=s"
    assert links.rearmed == []
    assert s.page._rearms == {}


def test_no_rearm_page_unless_notifications_were_stopped(fake_cms: FakeCms) -> None:
    links = FakeLinks()
    with site(fake_cms, notifications=links) as s, s.browser() as browser:
        response = submit(browser, open_form(browser))

    assert response.status_code == 303
    assert len(links.offers) == 1
    assert links.rearmed == []


def test_only_the_signing_in_browser_can_turn_notifications_back_on(
    fake_cms: FakeCms,
) -> None:
    links = FakeLinks(rearm_copy=COPY)
    with site(fake_cms, notifications=links) as s:
        with s.browser() as browser:
            hidden = rearm_form(submit(browser, open_form(browser)).text)
        data = hidden | {"action": "rearm", "telegram_rearm": "on"}
        with s.browser() as other:
            refused = other.post(LOGIN_PATH, data=data)
        with s.browser() as other:
            unknown = other.post(LOGIN_PATH, data=data | {"request": "req-9"})

    assert refused.status_code == 403
    assert unknown.status_code == 400
    assert links.rearmed == []


def test_an_abandoned_rearm_page_lapses(
    fake_cms: FakeCms, monkeypatch: pytest.MonkeyPatch
) -> None:
    links = FakeLinks(rearm_copy=COPY)
    with site(fake_cms, notifications=links) as s, s.browser() as browser:
        hidden = rearm_form(submit(browser, open_form(browser)).text)
        later = time.time() + 3600
        monkeypatch.setattr(time, "time", lambda: later)
        response = browser.post(
            LOGIN_PATH, data=hidden | {"action": "rearm", "telegram_rearm": "on"}
        )

    assert response.status_code == 400
    assert links.rearmed == []
    assert s.page._rearms == {}


def test_a_refused_sign_in_keeps_the_telegram_box_ticked(fake_cms: FakeCms) -> None:
    links = FakeLinks()
    with site(fake_cms, notifications=links) as s, s.browser() as browser:
        wrong = submit(
            browser,
            open_form(browser),
            password="Wrong-Passw0rd!",
            telegram_notify=True,
        )

    box = telegram_box(wrong.text)
    assert box and "checked" in box
    assert links.calls == [] and s.vault.students == []


def test_a_wrong_password_is_one_cms_login_and_is_not_retried(
    fake_cms: FakeCms,
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        csrf = open_form(browser)
        response = submit(browser, csrf, password="Wrong-Passw0rd!")

    assert response.status_code == 200
    assert error_messages(response.text) == ["Wrong username or password."]
    # One NTLM authentication, and nothing was sent after its 401.
    [authenticate] = fake_cms.authenticate_messages()
    assert fake_cms.requests[-1] is authenticate
    assert s.vault.students == [] and s.requests.completed == []
    assert s.limiter.recorded == [
        (FAKE_USERNAME, "127.0.0.1", LoginOutcome.WRONG_CREDENTIALS)
    ]
    # The username is kept in the form; the password isn't.
    assert f'value="{FAKE_USERNAME}"' in response.text
    assert "Wrong-Passw0rd!" not in response.text


def test_the_password_is_never_logged_or_stored(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    secrets_ = [FAKE_PASSWORD, "Wrong-Passw0rd!", FAKE_NT_HASH, FAKE_USERNAME]
    with site(fake_cms) as s, s.browser() as browser:
        csrf = open_form(browser)
        wrong = submit(browser, csrf, password="Wrong-Passw0rd!")
        right = submit(browser, csrf)
        stored = repr(vars(s.page)) + repr(s.requests.completed)

    assert right.status_code == 303
    for record in caplog.records:
        logged = record.getMessage() + repr(record.__dict__)
        for secret in secrets_:
            assert secret.lower() not in logged.lower(), record.getMessage()
    for secret in [FAKE_PASSWORD, "Wrong-Passw0rd!", FAKE_NT_HASH]:
        assert secret not in wrong.text + right.text
        assert secret not in stored
    events = [r.getMessage() for r in caplog.records if r.name == login.__name__]
    assert events == [
        "login_page_shown",
        "login_wrong_credentials",
        "login_succeeded",
    ]
    # The vault gets the NT hash, never the password.
    assert {f.name for f in dataclasses.fields(SignedInStudent)} == {
        "username",
        "nt_hash",
        "client_id",
        "grade_access",
        "telegram_notify",
    }


def test_another_browser_cannot_use_or_cancel_the_sign_in(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as student, s.browser() as attacker:
        csrf = open_form(student)
        other = attacker.get(LOGIN_PATH, params={"request": REQUEST_ID})
        stolen = submit(attacker, csrf)
        cancelled = submit(attacker, csrf, action="cancel")
        wrong_csrf = submit(student, "not-the-token")
        still_open = student.get(LOGIN_PATH, params={"request": REQUEST_ID})

    assert other.status_code == 403
    assert TEXT["other_browser_title"] in other.text
    assert stolen.status_code == cancelled.status_code == wrong_csrf.status_code == 403
    assert still_open.status_code == 200
    assert fake_cms.requests == []
    assert s.requests.completed == [] and s.requests.denied == []


def test_cancel_sends_access_denied_to_the_ai_app(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        csrf = open_form(browser)
        response = submit(browser, csrf, username="", password="", action="cancel")

    assert response.status_code == 303
    assert response.headers["location"] == f"{CALLBACK}?error=access_denied&state=s"
    assert s.requests.denied == [REQUEST_ID]
    assert fake_cms.requests == []


@pytest.mark.parametrize("request_id", ["", "unknown", "x" * 200])
def test_an_unknown_request_shows_the_expired_page(
    fake_cms: FakeCms, request_id: str
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = browser.get(LOGIN_PATH, params={"request": request_id})

    assert response.status_code == 400
    assert TEXT["expired_title"] in response.text
    assert "set-cookie" not in response.headers


def test_a_request_that_expires_while_the_page_is_open(fake_cms: FakeCms) -> None:
    with site(fake_cms, lifetime=1.5) as s, s.browser() as browser:
        csrf = open_form(browser)
        time.sleep(1.6)
        response = submit(browser, csrf)

    assert response.status_code == 400
    assert TEXT["expired_title"] in response.text
    assert fake_cms.requests == []


def test_empty_fields_are_errors_without_a_cms_request(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        csrf = open_form(browser)
        response = submit(browser, csrf, username="  ", password="")

    assert response.status_code == 200
    assert error_messages(response.text) == [
        TEXT["enter_username"],
        TEXT["enter_password"],
    ]
    page = parse(response.text)
    assert page.inputs["username"]["aria-invalid"] == "true"
    assert page.inputs["username"]["aria-describedby"] == "username-error"
    assert "username-error" in page.ids and "password-error" in page.ids
    assert fake_cms.requests == [] and s.limiter.asked == []


def test_overlong_input_is_refused_without_a_cms_request(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        csrf = open_form(browser)
        response = submit(browser, csrf, password="x" * 257)

    assert error_messages(response.text) == [TEXT["wrong_credentials"]]
    assert fake_cms.requests == [] and s.limiter.asked == []


@pytest.mark.parametrize(
    "typed",
    [
        f"GIUAS\\{FAKE_USERNAME}",
        f"giuas\\{FAKE_USERNAME}",
        f" GiUaS\\ {FAKE_USERNAME}",
        f"{FAKE_USERNAME}@giu-uni.de",
        f" {FAKE_USERNAME}@GIU-Uni.DE ",
        f"GIUAS\\{FAKE_USERNAME}@giu-uni.de",
    ],
)
def test_the_domain_prefix_names_the_same_student(
    fake_cms: FakeCms, typed: str
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = submit(browser, open_form(browser), username=typed)

    assert response.status_code == 303
    # The limiter and the vault see one username, however it was typed (T066).
    [attempt] = s.limiter.asked
    assert attempt.username.get_secret_value() == FAKE_USERNAME
    [student] = s.vault.students
    assert student.username.get_secret_value() == FAKE_USERNAME


@pytest.mark.parametrize(
    "username",
    [
        "OTHER\\student",
        "GIUAS\\",
        "GIUAS\\a\\b",
        "a/b",
        "stu\x00dent",
        "\\student",
        "@giu-uni.de",
        "a@b@giu-uni.de",
    ],
)
def test_a_username_that_cant_be_a_giu_account_is_refused_without_a_cms_request(
    fake_cms: FakeCms, username: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    with site(fake_cms) as s, s.browser() as browser:
        response = submit(browser, open_form(browser), username=username)

    assert response.status_code == 200
    assert error_messages(response.text) == [TEXT["wrong_credentials"]]
    assert fake_cms.requests == [] and s.limiter.asked == []
    assert "login_username_rejected" in [r.getMessage() for r in caplog.records]


def test_another_upn_suffix_is_passed_as_typed(fake_cms: FakeCms) -> None:
    # Only giu-uni.de is mapped (T066 Q4); another suffix may name another account.
    typed = f"{FAKE_USERNAME}@student.giu-uni.de"
    with site(fake_cms) as s, s.browser() as browser:
        submit(browser, open_form(browser), username=typed)

    [attempt] = s.limiter.asked
    assert attempt.username.get_secret_value() == typed
    assert s.vault.students == []


def test_a_blocked_attempt_never_reaches_the_cms(fake_cms: FakeCms) -> None:
    with site(fake_cms, limiter=RecordingLimiter(wait=90)) as s, s.browser() as b:
        csrf = open_form(b)
        response = submit(b, csrf, username=f" {FAKE_USERNAME} ")

    assert response.status_code == 429
    assert response.headers["retry-after"] == "90"
    assert error_messages(response.text) == [
        "Too many attempts. Try again in 2 minutes."
    ]
    [attempt] = s.limiter.asked
    assert attempt.username.get_secret_value() == FAKE_USERNAME
    assert attempt.client_ip == "127.0.0.1"
    assert s.limiter.recorded == []
    assert fake_cms.requests == []


@pytest.mark.parametrize(
    ("wait", "message"),
    [
        (0.2, "Too many attempts. Try again in 1 second."),
        (7.5, "Too many attempts. Try again in 8 seconds."),
        (59, "Too many attempts. Try again in 59 seconds."),
        (60, "Too many attempts. Try again in 1 minute."),
        (61, "Too many attempts. Try again in 2 minutes."),
    ],
)
def test_a_short_wait_is_shown_in_seconds(
    fake_cms: FakeCms, wait: float, message: str
) -> None:
    with site(fake_cms, limiter=RecordingLimiter(wait=wait)) as s, s.browser() as b:
        response = submit(b, open_form(b))

    assert response.status_code == 429
    assert error_messages(response.text) == [message]
    assert fake_cms.requests == []


def test_a_failing_limiter_refuses_the_attempt(fake_cms: FakeCms) -> None:
    class BrokenLimiter(RecordingLimiter):
        async def retry_after(self, attempt: LoginAttempt) -> float | None:
            raise RuntimeError("database down")

    with site(fake_cms, limiter=BrokenLimiter()) as s, s.browser() as b:
        response = submit(b, open_form(b))

    assert response.status_code == 503
    assert error_messages(response.text) == [TEXT["cms_unavailable"]]
    assert fake_cms.requests == [] and s.vault.students == []


def test_the_client_ip_comes_from_a_trusted_proxy(fake_cms: FakeCms) -> None:
    recorded: list[str | None] = []
    for proxies in ("", "127.0.0.1"):
        with site(fake_cms, client_ip=ClientIp(parse_trusted_proxies(proxies))) as s:
            with s.browser() as b:
                b.headers["X-Forwarded-For"] = "6.6.6.6, 203.0.113.7"
                submit(b, open_form(b), password="wrong")
            recorded += [ip for _, ip, _ in s.limiter.recorded]

    assert recorded == ["127.0.0.1", "203.0.113.7"]


def test_an_unreachable_cms_says_so(fake_cms: FakeCms) -> None:
    class Unreachable(FakeCms):
        def send(self, *args: Any, **kwargs: Any) -> requests.Response:
            raise requests.ConnectionError("no route")

    cms = Unreachable(bytes.fromhex(FAKE_NT_HASH))
    with site(cms) as s, s.browser() as browser:
        csrf = open_form(browser)
        response = submit(browser, csrf)

    assert response.status_code == 503
    assert error_messages(response.text) == [TEXT["cms_unavailable"]]
    assert [outcome for _, _, outcome in s.limiter.recorded] == [
        LoginOutcome.CMS_UNAVAILABLE
    ]
    assert s.vault.students == []


def test_a_second_connect_while_checking_is_refused(fake_cms: FakeCms) -> None:
    started, release = threading.Event(), threading.Event()

    class SlowCheck:
        async def __call__(
            self, username: Secret[str], password: Secret[str]
        ) -> Secret[str]:
            started.set()
            await asyncio.to_thread(release.wait, 10)
            return Secret(FAKE_NT_HASH)

    with site(fake_cms, check=SlowCheck()) as s, s.browser() as browser:
        csrf = open_form(browser)
        with ThreadPoolExecutor(1) as pool:
            first = pool.submit(submit, browser, csrf)
            assert started.wait(10)
            second = submit(browser, csrf)
            release.set()
            first_response = first.result(10)

    assert second.status_code == 409
    assert error_messages(second.text) == [TEXT["already_checking"]]
    assert first_response.status_code == 303
    assert len(s.vault.students) == 1


def test_a_vault_failure_completes_nothing(fake_cms: FakeCms) -> None:
    with site(fake_cms, vault=RecordingVault(fail=True)) as s, s.browser() as b:
        response = submit(b, open_form(b))

    assert response.status_code == 500
    assert TEXT["failed_title"] in response.text
    assert s.requests.completed == []


@pytest.mark.parametrize(
    ("error", "status", "title"),
    [(LookupError("gone"), 400, "expired_title"), (OSError("db"), 500, "failed_title")],
)
def test_a_failed_completion_discards_the_connection(
    fake_cms: FakeCms, error: Exception, status: int, title: str
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        s.requests.fail_completion = error
        response = submit(browser, open_form(browser))

    assert response.status_code == status
    assert TEXT[title] in response.text
    [discarded] = s.vault.discarded
    assert discarded.connection_id == UUID(int=1)


def test_a_sign_in_resets_the_students_cms_session(fake_cms: FakeCms) -> None:
    # The web process passes `SessionPool.reset` here (T056).
    signed_in: list[UUID] = []

    async def on_signed_in(user_id: UUID) -> None:
        signed_in.append(user_id)

    with site(fake_cms, on_signed_in=on_signed_in) as s, s.browser() as browser:
        s.requests.fail_completion = LookupError("gone")
        failed = submit(browser, open_form(browser))
        s.requests.fail_completion = None
        s.requests.add()
        response = submit(browser, open_form(browser))

    assert failed.status_code == 400
    assert response.status_code == 303
    # Only the completed sign-in, with the student's user ID from the vault.
    assert signed_in == [UUID(int=2)]


def test_a_failing_sign_in_hook_still_signs_in(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    async def on_signed_in(user_id: UUID) -> None:
        raise RuntimeError(f"reset failed for {FAKE_USERNAME}")

    with site(fake_cms, on_signed_in=on_signed_in) as s, s.browser() as browser:
        response = submit(browser, open_form(browser))

    assert response.status_code == 303
    [record] = [
        r for r in caplog.records if r.getMessage() == "login_signed_in_hook_failed"
    ]
    assert record.__dict__["error"] == "RuntimeError"
    assert FAKE_USERNAME not in caplog.text


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        ("application/json", b'{"request": "req-1"}'),
        ("application/x-www-form-urlencoded", b"request=req-1&pad=" + b"x" * 9000),
        ("application/x-www-form-urlencoded", b"request=req-1&password=%ff"),
        ("application/x-www-form-urlencoded", b"&".join([b"a=1"] * 11)),
    ],
    ids=["json", "too-big", "not-utf8", "too-many-fields"],
)
def test_a_malformed_post_is_refused(
    fake_cms: FakeCms, content_type: str, body: bytes
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        open_form(browser)
        response = browser.post(
            LOGIN_PATH, content=body, headers={"content-type": content_type}
        )

    assert response.status_code == 400
    assert fake_cms.requests == []


def test_the_client_name_is_escaped_and_shortened(fake_cms: FakeCms) -> None:
    name = "<script>alert(1)</script>" + " Evil\n  App" * 20
    with site(fake_cms, client_name=name) as s, s.browser() as browser:
        response = browser.get(LOGIN_PATH, params={"request": REQUEST_ID})

    assert "<script>alert" not in response.text
    shown = re.search(r'<span class="client">([^<]*)</span>', response.text)
    assert shown
    assert shown.group(1).startswith("&lt;script&gt;alert(1)&lt;/script&gt; Evil App")
    assert shown.group(1).endswith("…")


def test_a_client_without_a_name_is_your_ai_app(fake_cms: FakeCms) -> None:
    with site(fake_cms, client_name=None) as s, s.browser() as browser:
        response = browser.get(LOGIN_PATH, params={"request": REQUEST_ID})

    assert "Connect your GIU CMS to" in response.text
    assert '<span class="client">your AI app</span>' in response.text


def test_the_client_is_shown_with_the_host_it_returns_to(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = browser.get(LOGIN_PATH, params={"request": REQUEST_ID})

    assert (
        '<h1>Connect your GIU CMS to <span class="client">Claude</span> '
        '(<bdi class="client-host" dir="ltr">client.example</bdi>)</h1>'
    ) in response.text
    assert "<title>Connect your GIU CMS to Claude (client.example) –" in response.text


def test_a_client_borrowing_a_name_shows_its_own_host(fake_cms: FakeCms) -> None:
    # A client can register any name; the host comes from this request's redirect URI.
    evil = 'https://claude.ai.ev"<b>il.example/callback'
    with site(fake_cms, redirect_uri=evil) as s, s.browser() as browser:
        response = browser.get(LOGIN_PATH, params={"request": REQUEST_ID})

    shown = re.search(
        r'<bdi class="client-host" dir="ltr">([^<]*)</bdi>', response.text
    )
    assert shown
    assert unescape(shown.group(1)) == 'claude.ai.ev"<b>il.example'
    assert "<b>il" not in response.text


@pytest.mark.parametrize(
    ("redirect_uri", "host"),
    [
        ("https://claude.ai/api/mcp/auth_callback", "claude.ai"),
        ("HTTPS://Claude.AI/cb", "claude.ai"),
        ("http://127.0.0.1:33418/callback", "127.0.0.1"),
        ("http://localhost:6274/oauth/callback", "localhost"),
        ("http://[::1]:8080/cb", "[::1]"),
        ("https://user@client.example/cb", "client.example"),
        ("https://bücher.example/cb", "xn--bcher-kva.example"),
        (
            "cursor://anysphere.cursor-retrieval/oauth/callback",
            "anysphere.cursor-retrieval",
        ),
        ("com.example.app:/oauth/callback", "com.example.app:"),
    ],
)
def test_the_redirect_host(redirect_uri: str, host: str) -> None:
    assert login.redirect_host(redirect_uri) == host


def test_the_page_sets_security_headers_and_a_strict_cookie(
    fake_cms: FakeCms,
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = browser.get(LOGIN_PATH, params={"request": REQUEST_ID})

    headers = response.headers
    assert headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert "script-src 'self'" in headers["content-security-policy"]
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"
    cookie = headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie


def test_over_https_the_cookie_is_secure_and_host_only() -> None:
    requests_ = FakeRequests()
    requests_.add()
    page = LoginPage(
        requests_, public_url="https://mcp.example.com", vault=RecordingVault()
    )
    server = create_hosted_server(
        SETTINGS, token_verifier=NoTokens(), source=NoCredentials()
    )
    add_login_page(server, page)
    with serve(create_web_app(SETTINGS, server)) as url:
        response = httpx2.get(f"{url}{LOGIN_PATH}", params={"request": REQUEST_ID})

    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-giu_login_")
    assert "secure" in cookie.lower()


def test_serves_its_stylesheet_and_script(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        css = browser.get("/assets/site.css")
        js = browser.get("/assets/login.js")
        missing = browser.get("/assets/secrets.env")
        traversal = browser.get("/assets/..%2Flogin.py")

    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert missing.status_code == traversal.status_code == 404


def test_the_page_links_the_brand_icons(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        page = browser.get(LOGIN_PATH, params={"request": REQUEST_ID}).text

    assert '<link rel="icon" href="/favicon.ico" sizes="32x32">' in page
    assert '<link rel="icon" href="/favicon.svg" type="image/svg+xml">' in page
    assert '<link rel="apple-touch-icon" href="/apple-touch-icon.png">' in page


class _Structure(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.html: dict[str, str | None] = {}
        self.metas: list[dict[str, str | None]] = []
        self.labels: dict[str, str] = {}
        self.inputs: dict[str, dict[str, str | None]] = {}
        self.ids: set[str] = set()
        self.buttons: list[dict[str, str | None]] = []
        self.headings: list[str] = []
        self._label_for: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if attributes.get("id"):
            self.ids.add(str(attributes["id"]))
        if tag == "html":
            self.html = attributes
        elif tag == "meta":
            self.metas.append(attributes)
        elif tag == "label":
            self._label_for = attributes.get("for")
        elif tag == "input" and attributes.get("type") != "hidden":
            self.inputs[str(attributes["id"])] = attributes
        elif tag == "button":
            self.buttons.append(attributes)
        elif tag in ("h1", "h2"):
            self.headings.append(tag)

    def handle_data(self, data: str) -> None:
        if self._label_for is not None:
            self.labels[self._label_for] = data

    def handle_endtag(self, tag: str) -> None:
        if tag == "label":
            self._label_for = None


def parse(html: str) -> _Structure:
    structure = _Structure()
    structure.feed(html)
    return structure


def test_the_page_is_accessible_by_construction(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = browser.get(LOGIN_PATH, params={"request": REQUEST_ID})

    page = parse(response.text)
    assert page.html == {"lang": "en", "dir": "ltr"}
    assert {
        "name": "viewport",
        "content": "width=device-width, initial-scale=1",
    } in page.metas
    assert page.headings[0] == "h1"
    # Every input has a visible label and the autocomplete password managers use.
    assert page.labels == {
        "username": "GIU username",
        "password": "Password",
        "grade_access": "Let my assistant read my grades",
    }
    assert page.inputs["username"]["autocomplete"] == "username"
    assert page.inputs["username"]["autocapitalize"] == "none"
    assert page.inputs["password"]["autocomplete"] == "current-password"
    assert page.inputs["password"]["type"] == "password"
    show = next(b for b in page.buttons if b.get("class") == "show-password")
    assert show["aria-controls"] == "password" and show["type"] == "button"
    assert [b["value"] for b in page.buttons if b.get("type") == "submit"] == [
        "connect",
        "cancel",
    ]
    assert escape(TEXT["disclosure"]) in response.text
    assert 'href="/disconnect"' in response.text


def website_links(html: str) -> dict[str, str]:
    """The links to the website (T107), by text: `{text: href}`."""
    return {
        unescape(text): unescape(href)
        for href, text in re.findall(
            rf'<a href="({re.escape(WEBSITE)}[^"]*)" hreflang="en">([^<]+)</a>', html
        )
    }


def test_the_page_links_to_the_website(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        english = browser.get(LOGIN_PATH, params={"request": REQUEST_ID})
        arabic = browser.get(LOGIN_PATH, params={"request": REQUEST_ID, "lang": "ar"})
        expired = browser.get(LOGIN_PATH, params={"request": "unknown", "lang": "en"})

    privacy = f"{WEBSITE}/privacy/"
    assert website_links(english.text) == {
        TEXT["how_this_works"]: f"{privacy}#password",
        TEXT["privacy_link"]: privacy,
        TEXT["privacy"]: privacy,
        TEXT["about_site"]: f"{WEBSITE}/",
    }
    # The website is English only, and the Arabic links say so.
    assert website_links(arabic.text) == {
        AR["how_this_works"]: f"{privacy}#password",
        AR["privacy_link"]: privacy,
        AR["privacy"]: privacy,
        AR["about_site"]: f"{WEBSITE}/",
    }
    assert all("(بالإنجليزية)" in text for text in website_links(arabic.text))
    # Messages keep the footer links.
    assert website_links(expired.text) == {
        TEXT["privacy"]: privacy,
        TEXT["about_site"]: f"{WEBSITE}/",
    }
    # No new CSP source is needed for plain links.
    assert english.headers["content-security-policy"] == (
        "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )


def test_without_a_site_url_the_page_has_no_website_links(fake_cms: FakeCms) -> None:
    with site(fake_cms, site_url=None) as s, s.browser() as browser:
        response = browser.get(LOGIN_PATH, params={"request": REQUEST_ID})

    assert response.status_code == 200
    assert "/privacy" not in response.text
    assert 'hreflang="en">' not in response.text
    assert 'href="/disconnect"' in response.text


def test_every_string_the_page_uses_exists() -> None:
    source = Path(login.__file__).read_text(encoding="utf-8")
    used = set(re.findall(r'(?:t|self\._text)\[["\'](\w+)["\']\]', source))
    for title, message in re.findall(r'_message\(\s*\d+, "(\w+)", "(\w+)"\)', source):
        used |= {title, message}
    assert used and used <= TEXT.keys()
    assert TEXT["lang"] == "en" and TEXT["dir"] == "ltr"


AR = load_strings("ar")


def language_links(html: str) -> dict[str, str]:
    """The language switch's links, by language: `{hreflang: href}`."""
    nav = re.search(r'<nav class="language".*?</nav>', html)
    assert nav, html
    return {
        lang: unescape(href)
        for href, lang in re.findall(
            r'<a href="([^"]+)" hreflang="(\w+)"', nav.group(0)
        )
    }


def test_an_arabic_browser_gets_the_arabic_page_right_to_left(
    fake_cms: FakeCms,
) -> None:
    with site(fake_cms, client_name="Claude") as s, s.browser() as browser:
        response = browser.get(
            LOGIN_PATH,
            params={"request": REQUEST_ID},
            headers={"accept-language": "ar-EG,ar;q=0.9,en;q=0.8"},
        )

    assert response.status_code == 200
    page = parse(response.text)
    assert page.html == {"lang": "ar", "dir": "rtl"}
    assert response.headers["content-language"] == "ar"
    assert page.labels == {
        "username": AR["username_label"],
        "password": AR["password_label"],
        "grade_access": AR["grade_access_label"],
    }
    # Usernames and passwords are Latin: they stay left to right.
    assert page.inputs["username"]["dir"] == page.inputs["password"]["dir"] == "ltr"
    assert escape(AR["disclosure"]) in response.text
    assert '<bdi class="client-host" dir="ltr">client.example</bdi>' in response.text
    # Only an explicit choice is saved.
    assert "giu_lang" not in response.headers.get("set-cookie", "")


def test_the_language_switch_keeps_the_sign_in_and_persists(
    fake_cms: FakeCms,
) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        english = browser.get(LOGIN_PATH, params={"request": REQUEST_ID})
        switch = language_links(english.text)
        arabic = browser.get(switch["ar"])
        csrf = re.search(r'name="csrf" value="([^"]+)"', arabic.text)
        assert csrf
        error = submit(browser, csrf.group(1), password="")
        back = browser.get(language_links(error.text)["en"])

    assert switch == {"ar": f"{LOGIN_PATH}?request={REQUEST_ID}&lang=ar"}
    assert '<span aria-current="true">EN</span>' in english.text
    assert 'hreflang="ar" lang="ar">عربي</a>' in english.text
    assert parse(arabic.text).html == {"lang": "ar", "dir": "rtl"}
    cookie = next(
        c for c in arabic.headers.get_list("set-cookie") if c.startswith("giu_lang=")
    ).lower()
    assert cookie.startswith("giu_lang=ar;")
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie
    assert "max-age=31536000" in cookie
    # The POST carries no `lang`: the cookie keeps the page in Arabic.
    assert parse(error.text).html == {"lang": "ar", "dir": "rtl"}
    assert error_messages(error.text) == [AR["enter_password"]]
    assert parse(back.text).html == {"lang": "en", "dir": "ltr"}


def test_an_unknown_language_is_ignored(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        browser.cookies.set("giu_lang", "xx")
        response = browser.get(
            LOGIN_PATH,
            params={"request": REQUEST_ID, "lang": "fr"},
            headers={"accept-language": "ar"},
        )

    assert parse(response.text).html == {"lang": "ar", "dir": "rtl"}
    assert all(
        not c.startswith("giu_lang=") for c in response.headers.get_list("set-cookie")
    )


def test_the_error_pages_are_translated(fake_cms: FakeCms) -> None:
    with site(fake_cms) as s, s.browser() as browser:
        response = browser.get(LOGIN_PATH, params={"request": "unknown", "lang": "ar"})

    assert response.status_code == 400
    assert parse(response.text).html == {"lang": "ar", "dir": "rtl"}
    assert escape(AR["expired_title"]) in response.text
    assert escape(AR["expired"]) in response.text
    # No sign-in to keep: the switch only changes the language.
    assert language_links(response.text) == {"en": f"{LOGIN_PATH}?lang=en"}


@pytest.mark.parametrize(
    ("wait", "message"),
    [
        (1, AR["too_many_attempts_seconds_one"]),
        (2, AR["too_many_attempts_seconds_two"]),
        (5, AR["too_many_attempts_seconds_few"].format(seconds=5)),
        (45, AR["too_many_attempts_seconds_many"].format(seconds=45)),
        (60, AR["too_many_attempts_one"]),
        (90, AR["too_many_attempts_two"]),
        (600, AR["too_many_attempts_few"].format(minutes=10)),
        (900, AR["too_many_attempts_many"].format(minutes=15)),
        (6000, AR["too_many_attempts_other"].format(minutes=100)),
    ],
)
def test_arabic_waits_use_arabic_plurals(
    fake_cms: FakeCms, wait: float, message: str
) -> None:
    with site(fake_cms, limiter=RecordingLimiter(wait=wait)) as s, s.browser() as b:
        b.cookies.set("giu_lang", "ar")
        response = submit(b, open_form(b))

    assert response.status_code == 429
    assert error_messages(response.text) == [message]


def test_over_https_the_language_cookie_is_secure_and_host_only() -> None:
    requests_ = FakeRequests()
    requests_.add()
    page = LoginPage(
        requests_, public_url="https://mcp.example.com", vault=RecordingVault()
    )
    server = create_hosted_server(
        SETTINGS, token_verifier=NoTokens(), source=NoCredentials()
    )
    add_login_page(server, page)
    with serve(create_web_app(SETTINGS, server)) as url:
        response = httpx2.get(
            f"{url}{LOGIN_PATH}", params={"request": REQUEST_ID, "lang": "ar"}
        )

    cookie = next(
        c
        for c in response.headers.get_list("set-cookie")
        if c.startswith("__Host-giu_lang=")
    )
    assert "secure" in cookie.lower() and "path=/" in cookie.lower()
    assert "domain" not in cookie.lower()


def test_the_cms_check_returns_the_nt_hash(fake_cms: FakeCms) -> None:
    check = CmsCredentialCheck(transport=fake_cms)

    nt_hash = asyncio.run(check(Secret(FAKE_USERNAME), Secret(FAKE_PASSWORD)))

    assert nt_hash.get_secret_value() == FAKE_NT_HASH
    assert len(fake_cms.authenticate_messages()) == 1


def test_the_cms_check_raises_on_a_wrong_password(fake_cms: FakeCms) -> None:
    check = CmsCredentialCheck(transport=fake_cms)

    with pytest.raises(CmsAuthError):
        asyncio.run(check(Secret(FAKE_USERNAME), Secret("Wrong-Passw0rd!")))

    assert len(fake_cms.authenticate_messages()) == 1
    assert fake_cms.requests[-1].ntlm_message_type == 3


def test_the_cms_check_treats_an_error_status_as_no_answer(fake_cms: FakeCms) -> None:
    fake_cms.pages["/apps/student/HomePageStn.aspx"] = Page(status=500, body="down")
    check = CmsCredentialCheck(transport=fake_cms)

    with pytest.raises(CmsUnavailableError):
        asyncio.run(check(Secret(FAKE_USERNAME), Secret(FAKE_PASSWORD)))
