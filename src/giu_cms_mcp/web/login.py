"""The login and consent page (T053, P07, P08, D04).

`/authorize` (T052) sends the browser to `LOGIN_PATH?request=<id>`. This page:

1. Shows which AI app asks for access, with the host the browser goes back to
   afterwards (the host of the request's redirect URI, so an app that borrows a real
   app's name still shows its own host), what it can do, and what happens to the
   password (docs/engineering/design-system.md#login-and-consent-page).
2. Binds the sign-in request to the browser that opened it: the first visit sets a
   random token in a cookie and puts the same token in a hidden form field; only its
   hash is kept. A form post without both (another browser, or a form posted from
   another site) is refused, so nobody else can complete or cancel the sign-in.
3. On "Connect", asks the attempt limiter (`LoginLimiter`, T055), then checks the
   username and password with one CMS login: one NTLM authentication, never retried,
   because a retried 401 can lock the student's university account. The username is
   first put in one form (`canonical_username`: `GIUAS\\jane` is `jane`), so every
   way of typing it counts toward the same limit and the same student.
4. On success, hands the username and NT hash to the vault (`ConnectionVault`,
   `giu_cms_mcp.auth.vault.NtHashVault`, T054), which stores them encrypted with a
   new connection key and returns the connection, and completes the authorization:
   the browser goes back to the AI app with the code. On "Cancel", the AI app gets
   `access_denied`.
5. After a successful sign-in, calls `on_signed_in` with the student's user ID. The
   web process resets the student's CMS session there (T056), so a student who
   reconnects after a password change is let back in, with the new credentials.

The password is wrapped in `Secret` as soon as it is read, turned into the NT hash
for the CMS login, and then dropped: it is never logged, stored or sent back in the
page. Usernames aren't logged either (docs/engineering/security.md#logging-rules).

The page is server-rendered HTML with a small stylesheet and script (`assets/`),
works without JavaScript, and takes all its text from `strings/<lang>.json`, in
English or Arabic (`giu_cms_mcp.web.language`; Arabic pages are right to left).
"""

import hashlib
import hmac
import json
import logging
import math
import secrets
import time
from collections.abc import Awaitable, Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import StrEnum
from html import escape
from importlib import resources
from typing import Protocol
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import UUID

from requests.adapters import BaseAdapter
from starlette.requests import HTTPConnection, Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from giu_cms_mcp.auth.oauth import (
    AUTHORIZATION_CODE_LIFETIME,
    LOGIN_PATH,
    ConnectionGrant,
    PendingAuthorization,
    new_connection_key,
)
from giu_cms_mcp.auth.telegram_link import LinkOffer, LinkRefusal
from giu_cms_mcp.cms.client import (
    DEFAULT_TIMEOUT_SECONDS,
    CmsAuthError,
    CmsClient,
    canonical_username,
)
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import Secret
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.store.notifications import NotifierCopy
from giu_cms_mcp.web import language
from giu_cms_mcp.web.client_ip import ClientIp
from giu_cms_mcp.web.icons import HEAD_LINKS
from giu_cms_mcp.web.website import home_url, notifications_url, privacy_url

logger = logging.getLogger(__name__)

ASSETS_PATH = "/assets"
DISCONNECT_PATH = "/disconnect"
"""The disconnect page (T057)."""

MAX_FORM_BYTES = 8 * 1024
MAX_FIELD_LENGTH = 256
"""Longer usernames or passwords are refused without a CMS request."""
MAX_CLIENT_NAME_LENGTH = 80
MAX_HOST_LENGTH = 253
"""The longest DNS name."""
_MAX_REQUEST_ID_LENGTH = 128
_FORM_FIELDS = 10

# No `form-action`: browsers apply it to the redirect after the form post too, which
# would block the redirect back to the AI app's own URL.
_CONTENT_SECURITY_POLICY = (
    "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
    "base-uri 'none'; frame-ancestors 'none'"
)
PAGE_HEADERS = {
    "cache-control": "no-store",
    "content-security-policy": _CONTENT_SECURITY_POLICY,
    "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
}
_PACKAGE = "giu_cms_mcp.web"
_ASSETS = {"site.css": "text/css", "login.js": "text/javascript"}


class AuthorizationRequests(Protocol):
    """The waiting `/authorize` requests: `GiuOAuthProvider` (T052)."""

    def pending_authorization(self, request_id: str) -> PendingAuthorization | None: ...

    async def complete_authorization(
        self, request_id: str, grant: ConnectionGrant
    ) -> str: ...

    def deny_authorization(self, request_id: str) -> str: ...


class CmsUnavailableError(Exception):
    """The CMS login didn't give an answer about the credentials."""


class CredentialCheck(Protocol):
    async def __call__(
        self, username: Secret[str], password: Secret[str]
    ) -> Secret[str]:
        """Log in to the CMS once and return the NT hash of the password.

        Raises `CmsAuthError` when the CMS rejects the credentials (HTTP 401) and
        `CmsUnavailableError` when it gives no answer. Never retries.
        """
        ...


class CmsCredentialCheck:
    """Checks a username and password with one CMS login (`GET /` over NTLM).

    The NTLM handshake authenticates once; a 401 after it raises `CmsAuthError`
    and nothing more is sent. The CMS session is closed afterwards.
    """

    def __init__(
        self,
        *,
        transport: BaseAdapter | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._transport = transport
        self._timeout = timeout

    async def __call__(
        self, username: Secret[str], password: Secret[str]
    ) -> Secret[str]:
        nt_hash = nt_hash_from_password(password)
        client = CmsClient(
            username, nt_hash, transport=self._transport, timeout=self._timeout
        )
        try:
            response = await client.aget("/")
        except CmsAuthError:
            raise
        except Exception as exc:
            # Network errors, the CMS error page, a blocked redirect: no answer.
            raise CmsUnavailableError(type(exc).__name__) from exc
        finally:
            client.close()
        status = response.status_code
        response.close()
        if status >= 400:
            raise CmsUnavailableError(f"HTTP {status}")
        return nt_hash


@dataclass(frozen=True)
class SignedInStudent:
    """A student whose username and password the CMS has just accepted."""

    username: Secret[str]
    nt_hash: Secret[str]
    client_id: str
    """The AI app the connection is for."""
    grade_access: bool = False
    """Whether the "Let my assistant read my grades" box was ticked (T093)."""
    telegram_notify: bool = False
    """Whether the "Notify me on Telegram" box was ticked (T115)."""


class TelegramLinks(Protocol):
    """Turns Telegram notifications on after sign-in: `TelegramNotifications`."""

    async def start_link(
        self,
        user_id: UUID,
        credentials: Callable[[], Awaitable[CmsCredentials]],
        *,
        fresh_sign_in: bool = False,
    ) -> LinkOffer | LinkRefusal: ...

    async def rearm_offer(
        self, user_id: UUID, credentials: Callable[[], Awaitable[CmsCredentials]]
    ) -> NotifierCopy | None:
        """A new sealed copy if this sign-in would turn notifications back on
        (`auth_stopped`, Telegram linked; T123), else None. Writes nothing."""
        ...

    async def rearm(self, user_id: UUID, copy: NotifierCopy) -> bool:
        """The student kept the box ticked: store `copy` and turn them back on."""
        ...


class ConnectionVault(Protocol):
    """Where a signed-in student's connection is created: the NT-hash vault (T054)."""

    async def create_connection(
        self, student: SignedInStudent, connection_key: Secret[bytes]
    ) -> ConnectionGrant:
        """Store the student's NT hash, encrypted with `connection_key`, as a new
        connection; return it with the student's user ID and the same key.

        The key is not stored: it goes into the tokens (D04).
        """
        ...

    async def discard_connection(self, grant: ConnectionGrant) -> None:
        """Delete a connection the authorization couldn't be completed for."""
        ...


@dataclass(frozen=True)
class LoginAttempt:
    """A login attempt, for the attempt limiter."""

    username: Secret[str]
    """As typed, without surrounding spaces. Store only a keyed hash of it."""
    client_ip: str | None


class LoginOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    WRONG_CREDENTIALS = "wrong_credentials"
    CMS_UNAVAILABLE = "cms_unavailable"


class LoginLimiter(Protocol):
    """Limits login attempts per username and per IP (T055)."""

    async def retry_after(self, attempt: LoginAttempt) -> float | None:
        """Seconds until this attempt is allowed, or `None` to let it go ahead.

        Runs before any CMS request; a blocked attempt never reaches the CMS. The
        escalating delay after failures is returned as a wait, never slept, so no
        connection is held open. If it raises, the attempt is refused.
        """
        ...

    async def record(self, attempt: LoginAttempt, outcome: LoginOutcome) -> None:
        """Count an attempt that `retry_after` allowed and that reached the CMS."""
        ...


class NoLoginLimiter:
    """The `LoginLimiter` until T055: allows every attempt."""

    async def retry_after(self, attempt: LoginAttempt) -> float | None:
        return None

    async def record(self, attempt: LoginAttempt, outcome: LoginOutcome) -> None:
        return None


def load_strings(code: str = language.DEFAULT_LANGUAGE) -> dict[str, str]:
    """The page text in the language `code`, from `strings/<code>.json`."""
    path = resources.files(_PACKAGE).joinpath("strings", f"{code}.json")
    strings = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(strings, dict) or not all(
        isinstance(v, str) for v in strings.values()
    ):
        raise ValueError(f"strings/{code}.json must map names to text.")
    return strings


def _asset(name: str) -> bytes:
    return resources.files(_PACKAGE).joinpath("assets", name).read_bytes()


def _token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


@dataclass
class _Binding:
    """The browser a sign-in request belongs to: the hash of its cookie token."""

    token_hash: bytes
    checking: bool = False


@dataclass
class _Rearm:
    """A finished sign-in waiting for the student to confirm turning notifications
    back on (T123, F12): the browser's binding, the sealed copy and where to go
    next. In memory only, until `expires_at`; nothing is stored if it lapses."""

    token_hash: bytes
    user_id: UUID
    copy: NotifierCopy
    url: str
    expires_at: float

    def __repr__(self) -> str:
        return f"_Rearm(expires_at={self.expires_at!r})"


@dataclass(frozen=True)
class FormError:
    message: str
    target: str | None = None
    """The input the error belongs to, or `None` for the whole form."""


@dataclass
class FormState:
    username: str = ""
    errors: list[FormError] = field(default_factory=list)
    grade_access: bool = False
    """The grades box (T093): ticked on a new form (T109); after a submit, as sent."""
    telegram_notify: bool = False
    """The Telegram box (T115): unticked on a new form; after a submit, as sent."""


@dataclass(frozen=True)
class Refused:
    """A username and password check that gave no NT hash: what to tell the student."""

    status: int
    message: str
    retry_after: int | None = None


@dataclass(frozen=True)
class CheckEvents:
    """The log event names of one page's credential checks."""

    limiter_failed: str
    blocked: str
    wrong_credentials: str
    cms_unavailable: str


LOGIN_EVENTS = CheckEvents(
    limiter_failed="login_limiter_failed",
    blocked="login_blocked",
    wrong_credentials="login_wrong_credentials",
    cms_unavailable="login_cms_unavailable",
)


@dataclass
class _PageLanguage:
    """The language of the page being rendered for the current request."""

    code: str
    text: Mapping[str, str]
    link_query: dict[str, str] = field(default_factory=dict)
    """Query parameters the language switch keeps, like the sign-in request ID."""


_page_language: ContextVar[_PageLanguage | None] = ContextVar(
    "giu_page_language", default=None
)


class FormPage:
    """What the pages that take a username and password share (the login page and
    the disconnect page, T057): the layout, its messages, the language, and the
    limited check.

    `_checked` asks the attempt limiter, then checks the username and password with
    one CMS login and records the outcome, so both pages count toward the same
    limits (P07 R10, R15).

    Each request is answered in the language `giu_cms_mcp.web.language.choose`
    picks; `_text` is that language's strings while the request runs.
    """

    _events = LOGIN_EVENTS
    _logger = logger
    _path = LOGIN_PATH
    """Where the page is served; the language switch links back to it."""

    def __init__(
        self,
        *,
        public_url: str,
        check: CredentialCheck | None,
        limiter: LoginLimiter | None,
        client_ip: Callable[[HTTPConnection], str | None] | None,
        strings: Mapping[str, Mapping[str, str]] | None,
        site_url: str | None,
    ) -> None:
        self._check: CredentialCheck = check or CmsCredentialCheck()
        self._limiter: LoginLimiter = limiter or NoLoginLimiter()
        self._client_ip = client_ip or ClientIp()
        self._secure = public_url.startswith("https://")
        self._site_url = site_url
        texts = strings or {code: load_strings(code) for code in language.LANGUAGES}
        self._texts = {code: dict(texts[code]) for code in language.LANGUAGES}

    async def __call__(self, request: Request) -> Response:
        code, chosen = language.choose(
            request.query_params,
            request.cookies,
            self._language_cookie_name(),
            request.headers.get("accept-language"),
        )
        reset = _page_language.set(_PageLanguage(code, self._texts[code]))
        try:
            response = await self._respond(request)
        finally:
            _page_language.reset(reset)
        response.headers["content-language"] = code
        if chosen:
            response.set_cookie(
                self._language_cookie_name(),
                code,
                max_age=language.LANGUAGE_COOKIE_MAX_AGE,
                path="/",
                secure=self._secure,
                httponly=True,
                samesite="lax",
            )
        return response

    async def _respond(self, request: Request) -> Response:
        raise NotImplementedError

    @property
    def _text(self) -> Mapping[str, str]:
        """The strings of the current request's language (English outside one)."""
        page = _page_language.get()
        return page.text if page is not None else self._texts[language.DEFAULT_LANGUAGE]

    def _keep_in_language_links(self, name: str, value: str) -> None:
        """Keep `name=value` in the language switch's links of this response."""
        page = _page_language.get()
        if page is not None:
            page.link_query[name] = value

    def _language_cookie_name(self) -> str:
        prefix = "__Host-" if self._secure else ""
        return f"{prefix}{language.LANGUAGE_COOKIE}"

    async def _checked(
        self, attempt: LoginAttempt, password: Secret[str], extra: dict[str, str]
    ) -> Secret[str] | Refused:
        """The NT hash of the password if the CMS accepts it, or why not."""
        events = self._events
        try:
            wait = await self._limiter.retry_after(attempt)
        except Exception as exc:  # noqa: BLE001 - no limiter answer, no CMS login
            self._logger.error(
                events.limiter_failed, extra=extra | {"error": type(exc).__name__}
            )
            return Refused(503, self._text["cms_unavailable"])
        if wait is not None:
            seconds = max(1, math.ceil(wait))
            self._logger.info(
                events.blocked, extra=extra | {"retry_after_seconds": seconds}
            )
            return Refused(429, self._too_many_attempts(seconds), seconds)
        try:
            nt_hash = await self._check(attempt.username, password)
        except CmsAuthError:
            await self._limiter.record(attempt, LoginOutcome.WRONG_CREDENTIALS)
            self._logger.info(events.wrong_credentials, extra=extra)
            return Refused(200, self._text["wrong_credentials"])
        except Exception as exc:  # noqa: BLE001 - any failure means no answer
            await self._limiter.record(attempt, LoginOutcome.CMS_UNAVAILABLE)
            self._logger.warning(
                events.cms_unavailable, extra=extra | {"error": type(exc).__name__}
            )
            return Refused(503, self._text["cms_unavailable"])
        await self._limiter.record(attempt, LoginOutcome.SUCCEEDED)
        return nt_hash

    # Rendering

    def _too_many_attempts(self, seconds: int) -> str:
        if seconds < 60:
            return self._plural("too_many_attempts_seconds", seconds, "seconds")
        minutes = math.ceil(seconds / 60)
        return self._plural("too_many_attempts", minutes, "minutes")

    def _plural(self, key: str, n: int, name: str) -> str:
        """The `key_<category>` string for `n` in the page's language, else
        `key_other`."""
        t = self._text
        category = language.plural_category(self._language, n)
        text = t.get(f"{key}_{category}", t[f"{key}_other"])
        return text.format(**{name: n})

    @property
    def _language(self) -> str:
        page = _page_language.get()
        return page.code if page is not None else language.DEFAULT_LANGUAGE

    def _language_switch(self) -> str:
        """Links to this page in the other languages (EN / عربي)."""
        page = _page_language.get()
        kept = page.link_query if page is not None else {}
        items = []
        for code in language.LANGUAGES:
            name = escape(self._texts[code]["language_name"])
            if code == self._language:
                items.append(f'<li><span aria-current="true">{name}</span></li>')
                continue
            query = urlencode({**kept, language.LANGUAGE_PARAMETER: code})
            href = escape(f"{self._path}?{query}")
            items.append(
                f'<li><a href="{href}" hreflang="{code}" lang="{code}">{name}</a></li>'
            )
        return (
            f'<nav class="language" aria-label="{escape(self._text["language_label"])}">'
            f"<ul>{''.join(items)}</ul></nav>"
        )

    def _error_summary(self, errors: list[FormError]) -> str:
        items = "".join(
            f'<li><a href="#{e.target or "username"}">{escape(e.message)}</a></li>'
            for e in errors
        )
        return (
            '<div class="error-summary" role="alert" tabindex="-1" '
            'aria-labelledby="error-summary-title">'
            f'<h2 id="error-summary-title">{escape(self._text["error_summary_title"])}</h2>'
            f"<ul>{items}</ul></div>"
        )

    def _message(self, status: int, title: str, message: str) -> Response:
        t = self._text
        body = f"<h1>{escape(t[title])}</h1><p>{escape(t[message])}</p>"
        return self._page(t[title], body, status, script=False)

    def _website_link(self, url: str, key: str) -> str:
        # The website is English only (T107); the Arabic link texts say so.
        return f'<a href="{escape(url)}" hreflang="en">{escape(self._text[key])}</a>'

    def _privacy_link(self, key: str, fragment: str = "", *, before: str = "") -> str:
        """`before` and a link to the website's privacy page, or nothing without
        `SITE_URL`."""
        if self._site_url is None:
            return ""
        url = f"{privacy_url(self._site_url)}{fragment}"
        return f"{before}{self._website_link(url, key)}"

    def _page(self, title: str, main: str, status: int, *, script: bool) -> Response:
        t = self._text
        script_tag = (
            f'<script src="{ASSETS_PATH}/login.js" defer></script>' if script else ""
        )
        footer = [f'<li><a href="{DISCONNECT_PATH}">{escape(t["disconnect"])}</a></li>']
        footer.append(f"<li>{escape(t['not_affiliated'])}</li>")
        if self._site_url is not None:
            footer.insert(0, f"<li>{self._privacy_link('privacy')}</li>")
            footer.append(
                f"<li>{self._website_link(home_url(self._site_url), 'about_site')}</li>"
            )
        html = (
            "<!doctype html>"
            f'<html lang="{escape(t["lang"])}" dir="{escape(t["dir"])}">'
            "<head>"
            '<meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="referrer" content="no-referrer">'
            f"<title>{escape(title)} – {escape(t['site_name'])}</title>"
            f"{HEAD_LINKS}"
            f'<link rel="stylesheet" href="{ASSETS_PATH}/site.css">'
            f"{script_tag}"
            "</head>"
            f'<body><header class="top">{self._language_switch()}</header>'
            f'<main class="page">{main}</main>'
            f'<footer class="footer" aria-label="{escape(t["footer_label"])}"><ul>'
            f"{''.join(footer)}"
            "</ul></footer></body></html>"
        )
        return HTMLResponse(html, status_code=status, headers=PAGE_HEADERS)


class LoginPage(FormPage):
    """The login and consent page at `LOGIN_PATH` (GET shows it, POST submits it).

    `on_signed_in(user_id)` runs after each successful sign-in; if it fails, the
    failure is logged and the sign-in still succeeds. With `site_url` (`SITE_URL`),
    the page links to the website's privacy and home pages (T107).

    With `notifications` (T115), the page has a "Notify me on Telegram" box,
    unticked. When it is ticked, a successful sign-in shows a page with the risk
    text and the Telegram link before going back to the AI app.

    A sign-in that would turn notifications stopped by a 401 back on (T123, F12)
    first shows "Telegram notifications will turn back on" with a ticked box; they
    turn back on only if the student submits it still ticked.
    """

    def __init__(
        self,
        requests: AuthorizationRequests,
        *,
        public_url: str,
        vault: ConnectionVault,
        check: CredentialCheck | None = None,
        limiter: LoginLimiter | None = None,
        client_ip: Callable[[HTTPConnection], str | None] | None = None,
        strings: Mapping[str, Mapping[str, str]] | None = None,
        on_signed_in: Callable[[UUID], Awaitable[None]] | None = None,
        site_url: str | None = None,
        notifications: TelegramLinks | None = None,
    ) -> None:
        super().__init__(
            public_url=public_url,
            check=check,
            limiter=limiter,
            client_ip=client_ip,
            strings=strings,
            site_url=site_url,
        )
        self._requests = requests
        self._on_signed_in = on_signed_in
        self._vault = vault
        self._notifications = notifications
        self._bindings: dict[str, _Binding] = {}
        self._rearms: dict[str, _Rearm] = {}

    async def _respond(self, request: Request) -> Response:
        if request.method == "POST":
            return await self._submit(request)
        return self._show(request)

    # GET

    def _show(self, request: Request) -> Response:
        request_id = request.query_params.get("request", "")
        pending = self._pending(request_id)
        if pending is None:
            logger.info("login_request_unknown")
            return self._message(400, "expired_title", "expired")
        self._keep_in_language_links("request", request_id)
        binding = self._bindings.get(request_id)
        cookie = request.cookies.get(self._cookie_name(request_id))
        if binding is None:
            self._prune()
            token = secrets.token_urlsafe(32)
            self._bindings[request_id] = _Binding(_token_hash(token))
            response = self._form(pending, token, FormState(grade_access=True))
            self._set_cookie(response, request_id, token, pending.expires_at)
        elif cookie is not None and hmac.compare_digest(
            _token_hash(cookie), binding.token_hash
        ):
            response = self._form(pending, cookie, FormState(grade_access=True))
        else:
            logger.warning(
                "login_other_browser", extra={"client_id": pending.client_id}
            )
            return self._message(403, "other_browser_title", "other_browser")
        logger.info("login_page_shown", extra={"client_id": pending.client_id})
        return response

    # POST

    async def _submit(self, request: Request) -> Response:
        form = await read_form(request)
        if form is None:
            logger.warning("login_bad_form")
            return self._message(400, "failed_title", "failed")
        request_id = form.get("request", "")
        if form.get("action") == "rearm":
            return await self._confirm_rearm(request, form, request_id)
        pending = self._pending(request_id)
        if pending is None:
            self._bindings.pop(request_id, None)
            logger.info("login_request_unknown")
            return self._message(400, "expired_title", "expired")
        self._keep_in_language_links("request", request_id)
        binding = self._bindings.get(request_id)
        cookie = request.cookies.get(self._cookie_name(request_id), "")
        csrf = form.get("csrf", "")
        if (
            binding is None
            or not cookie
            or not hmac.compare_digest(_token_hash(cookie), binding.token_hash)
            or not hmac.compare_digest(csrf.encode(), cookie.encode())
        ):
            logger.warning("login_csrf_failed", extra={"client_id": pending.client_id})
            return self._message(403, "other_browser_title", "other_browser")

        if form.get("action") == "cancel":
            return self._cancel(request_id, pending)
        if binding.checking:
            state = FormState(
                form.get("username", "").strip(),
                grade_access=form.get("grade_access") == "on",
                telegram_notify=self._telegram_ticked(form),
            )
            state.errors.append(FormError(self._text["already_checking"]))
            return self._form(pending, cookie, state, status=409)

        username = form.get("username", "").strip()
        password = Secret(form.get("password", ""))
        grade_access = form.get("grade_access") == "on"
        state = FormState(
            username,
            grade_access=grade_access,
            telegram_notify=self._telegram_ticked(form),
        )
        if not username:
            state.errors.append(FormError(self._text["enter_username"], "username"))
        if not password.get_secret_value():
            state.errors.append(FormError(self._text["enter_password"], "password"))
        if state.errors:
            return self._form(pending, cookie, state)
        if (
            len(username) > MAX_FIELD_LENGTH
            or len(password.get_secret_value()) > MAX_FIELD_LENGTH
        ):
            logger.info("login_input_too_long", extra={"client_id": pending.client_id})
            state.errors.append(FormError(self._text["wrong_credentials"]))
            return self._form(pending, cookie, state)
        account = canonical_username(username)
        if account is None:
            logger.info(
                "login_username_rejected", extra={"client_id": pending.client_id}
            )
            state.errors.append(FormError(self._text["wrong_credentials"]))
            return self._form(pending, cookie, state)

        attempt = LoginAttempt(Secret(account), self._client_ip(request))
        binding.checking = True
        try:
            return await self._sign_in(
                request_id, pending, cookie, attempt, password, state
            )
        finally:
            binding.checking = False

    def _telegram_ticked(self, form: Mapping[str, str]) -> bool:
        return self._notifications is not None and form.get("telegram_notify") == "on"

    async def _sign_in(
        self,
        request_id: str,
        pending: PendingAuthorization,
        cookie: str,
        attempt: LoginAttempt,
        password: Secret[str],
        state: FormState,
    ) -> Response:
        extra = {"client_id": pending.client_id}
        result = await self._checked(attempt, password, extra)
        if isinstance(result, Refused):
            state.username = attempt.username.get_secret_value()
            state.errors.append(FormError(result.message))
            response = self._form(pending, cookie, state, status=result.status)
            if result.retry_after is not None:
                response.headers["Retry-After"] = str(result.retry_after)
            return response
        student = SignedInStudent(
            attempt.username,
            result,
            pending.client_id,
            grade_access=state.grade_access,
            telegram_notify=state.telegram_notify,
        )
        return await self._connect(
            request_id, student, self._client_name(pending), cookie
        )

    async def _connect(
        self, request_id: str, student: SignedInStudent, client: str, cookie: str
    ) -> Response:
        extra = {"client_id": student.client_id}
        try:
            grant = await self._vault.create_connection(student, new_connection_key())
        except Exception as exc:  # noqa: BLE001 - the student sees a page, not a 500
            logger.error(
                "login_vault_failed", extra=extra | {"error": type(exc).__name__}
            )
            return self._message(500, "failed_title", "failed")
        try:
            url = await self._requests.complete_authorization(request_id, grant)
        except Exception as exc:  # noqa: BLE001 - discard the connection first
            self._bindings.pop(request_id, None)
            await self._discard(grant, extra)
            if isinstance(exc, LookupError):
                logger.info("login_request_expired", extra=extra)
                return self._message(400, "expired_title", "expired")
            logger.error(
                "login_completion_failed", extra=extra | {"error": type(exc).__name__}
            )
            return self._message(500, "failed_title", "failed")
        logger.info("login_succeeded", extra=extra)
        await self._signed_in(grant, extra)
        if self._notifications is not None:
            copy = await self._rearm_offer(self._notifications, grant, student, extra)
            if copy is not None:
                # Turning back on comes first: it needs no new link (T123).
                return self._rearm_page(
                    request_id, cookie, client, url, grant.user_id, copy
                )
        if student.telegram_notify and self._notifications is not None:
            offer = await self._start_link(self._notifications, grant, student, extra)
            if not (isinstance(offer, LinkOffer) and offer.relink):
                return self._telegram_page(url, request_id, client, offer)
        return self._redirect(url, request_id)

    async def _rearm_offer(
        self,
        notifications: TelegramLinks,
        grant: ConnectionGrant,
        student: SignedInStudent,
        extra: dict[str, str],
    ) -> NotifierCopy | None:
        """The copy to store if the student keeps notifications on, or `None` when
        this sign-in wouldn't turn them back on or the check failed (logged)."""

        async def credentials() -> CmsCredentials:
            return CmsCredentials(student.username, student.nt_hash)

        try:
            return await notifications.rearm_offer(grant.user_id, credentials)
        except Exception as exc:  # noqa: BLE001 - logged; the connection still works
            logger.error(
                "login_rearm_check_failed", extra=extra | {"error": type(exc).__name__}
            )
            return None

    async def _confirm_rearm(
        self, request: Request, form: Mapping[str, str], request_id: str
    ) -> Response:
        """The re-arm page was submitted: turn notifications back on if the box is
        still ticked, then go on to the AI app either way."""
        self._prune_rearms()
        waiting = self._rearms.get(request_id)
        if waiting is None or self._notifications is None:
            logger.info("login_rearm_unknown")
            return self._message(400, "expired_title", "expired")
        cookie = request.cookies.get(self._cookie_name(request_id), "")
        csrf = form.get("csrf", "")
        if (
            not cookie
            or not hmac.compare_digest(_token_hash(cookie), waiting.token_hash)
            or not hmac.compare_digest(csrf.encode(), cookie.encode())
        ):
            logger.warning("login_rearm_csrf_failed")
            return self._message(403, "other_browser_title", "other_browser")
        del self._rearms[request_id]
        keep = form.get("telegram_rearm") == "on"
        if keep:
            try:
                await self._notifications.rearm(waiting.user_id, waiting.copy)
            except Exception as exc:  # noqa: BLE001 - logged; the sign-in still works
                logger.error("login_rearm_failed", extra={"error": type(exc).__name__})
        else:
            logger.info("login_rearm_declined")
        return self._redirect(waiting.url, request_id)

    async def _start_link(
        self,
        notifications: TelegramLinks,
        grant: ConnectionGrant,
        student: SignedInStudent,
        extra: dict[str, str],
    ) -> LinkOffer | None:
        """The Telegram link, or `None` if it couldn't be made (logged)."""

        async def credentials() -> CmsCredentials:
            return CmsCredentials(student.username, student.nt_hash)

        try:
            result = await notifications.start_link(
                grant.user_id, credentials, fresh_sign_in=True
            )
        except Exception as exc:  # noqa: BLE001 - logged; the connection still works
            logger.error(
                "login_telegram_link_failed",
                extra=extra | {"error": type(exc).__name__},
            )
            return None
        if isinstance(result, LinkRefusal):
            logger.warning(
                "login_telegram_link_refused", extra=extra | {"reason": str(result)}
            )
            return None
        return result

    async def _signed_in(self, grant: ConnectionGrant, extra: dict[str, str]) -> None:
        if self._on_signed_in is None:
            return
        try:
            await self._on_signed_in(grant.user_id)
        except Exception as exc:  # noqa: BLE001 - logged; the connection still works
            logger.error(
                "login_signed_in_hook_failed",
                extra=extra | {"error": type(exc).__name__},
            )

    async def _discard(self, grant: ConnectionGrant, extra: dict[str, str]) -> None:
        try:
            await self._vault.discard_connection(grant)
        except Exception as exc:  # noqa: BLE001 - logged; the page still answers
            logger.error(
                "login_discard_failed", extra=extra | {"error": type(exc).__name__}
            )

    def _cancel(self, request_id: str, pending: PendingAuthorization) -> Response:
        try:
            url = self._requests.deny_authorization(request_id)
        except LookupError:
            self._bindings.pop(request_id, None)
            logger.info("login_request_unknown")
            return self._message(400, "expired_title", "expired")
        logger.info("login_cancelled", extra={"client_id": pending.client_id})
        return self._redirect(url, request_id)

    # Requests and bindings

    def _pending(self, request_id: str) -> PendingAuthorization | None:
        if not request_id or len(request_id) > _MAX_REQUEST_ID_LENGTH:
            return None
        return self._requests.pending_authorization(request_id)

    def _prune(self) -> None:
        """Forget the bindings of requests that have ended or expired."""
        for request_id in [
            r for r in self._bindings if self._requests.pending_authorization(r) is None
        ]:
            del self._bindings[request_id]
        self._prune_rearms()

    def _prune_rearms(self) -> None:
        """Forget re-arm pages left unanswered: notifications stay stopped."""
        now = time.time()
        for request_id in [r for r, w in self._rearms.items() if w.expires_at <= now]:
            del self._rearms[request_id]

    def _cookie_name(self, request_id: str) -> str:
        # One cookie per request, so two sign-ins in one browser don't collide.
        suffix = hashlib.sha256(request_id.encode()).hexdigest()[:16]
        prefix = "__Host-" if self._secure else ""
        return f"{prefix}giu_login_{suffix}"

    def _set_cookie(
        self, response: Response, request_id: str, token: str, expires_at: float
    ) -> None:
        response.set_cookie(
            self._cookie_name(request_id),
            token,
            max_age=max(1, math.ceil(expires_at - time.time())),
            path="/",
            secure=self._secure,
            httponly=True,
            samesite="lax",
        )

    def _redirect(self, url: str, request_id: str) -> Response:
        self._bindings.pop(request_id, None)
        response = RedirectResponse(url, status_code=303, headers=PAGE_HEADERS)
        response.delete_cookie(
            self._cookie_name(request_id),
            path="/",
            secure=self._secure,
            httponly=True,
            samesite="lax",
        )
        return response

    # Rendering

    def _rearm_page(
        self,
        request_id: str,
        cookie: str,
        client: str,
        url: str,
        user_id: UUID,
        copy: NotifierCopy,
    ) -> Response:
        """The page after a sign-in that would turn notifications back on (T123,
        F12): says so, with a ticked box the student can untick. The browser's
        binding moves to the waiting re-arm, so only this browser can answer."""
        binding = self._bindings.pop(request_id)
        self._prune_rearms()
        self._rearms[request_id] = _Rearm(
            binding.token_hash,
            user_id,
            copy,
            url,
            time.time() + AUTHORIZATION_CODE_LIFETIME,
        )
        t = self._text
        title = t["telegram_rearm_title"]
        main = (
            f"<h1>{escape(title)}</h1>"
            f'<form class="login" method="post" action="{LOGIN_PATH}">'
            f'<input type="hidden" name="request" value="{escape(request_id)}">'
            f'<input type="hidden" name="csrf" value="{escape(cookie)}">'
            '<div class="field checkbox-field">'
            '<input id="telegram_rearm" name="telegram_rearm" type="checkbox" '
            'value="on" aria-describedby="telegram_rearm-hint" checked>'
            f'<label for="telegram_rearm">{escape(t["telegram_rearm_label"])}</label>'
            f'<p class="field-hint" id="telegram_rearm-hint">'
            f"{escape(t['telegram_rearm_hint'])}{self._telegram_website_link(' ')}</p>"
            "</div>"
            '<div class="actions">'
            '<button type="submit" name="action" value="rearm" class="primary">'
            f"{escape(t['telegram_continue'].format(client=client))}</button>"
            "</div></form>"
            f"<p>{escape(t['telegram_continue_hint'].format(client=client))}</p>"
        )
        logger.info("login_rearm_shown")
        return self._page(title, main, 200, script=False)

    def _telegram_page(
        self, url: str, request_id: str, client: str, offer: LinkOffer | None
    ) -> Response:
        """The page after a sign-in with the Telegram box ticked: the risk and the
        link, then on to the AI app. Ends the binding, like `_redirect`."""
        t = self._text
        continue_link = (
            f'<a class="secondary" href="{escape(url)}">'
            f"{escape(t['telegram_continue'].format(client=client))}</a>"
        )
        hint = escape(t["telegram_continue_hint"].format(client=client))
        if offer is None:
            title = t["telegram_failed_title"]
            main = (
                f"<h1>{escape(title)}</h1><p>{escape(t['telegram_failed'])}</p>"
                f'<div class="actions">{continue_link}</div><p>{hint}</p>'
            )
        else:
            title = t["telegram_title"]
            main = (
                f"<h1>{escape(title)}</h1><p>{escape(t['telegram_intro'])}</p>"
                f'<div class="notice" role="note" '
                f'aria-label="{escape(t["notice_label"])}">'
                '<span class="notice-icon" aria-hidden="true">i</span>'
                f"<p>{escape(t['telegram_notify_hint'])}"
                f"{self._telegram_website_link(' ')}</p></div>"
                f"<p>{escape(t['telegram_link_once'])}</p>"
                '<div class="actions">'
                f'<a class="primary" href="{escape(offer.url)}" target="_blank" '
                f'rel="noopener noreferrer">{escape(t["telegram_open"])}</a>'
                f"{continue_link}</div><p>{hint}</p>"
            )
        self._bindings.pop(request_id, None)
        response = self._page(title, main, 200, script=False)
        response.delete_cookie(
            self._cookie_name(request_id),
            path="/",
            secure=self._secure,
            httponly=True,
            samesite="lax",
        )
        return response

    def _telegram_website_link(self, before: str = "") -> str:
        """`before` and a link to the website's notifications page, or nothing
        without `SITE_URL`."""
        if self._site_url is None:
            return ""
        url = notifications_url(self._site_url)
        return f"{before}{self._website_link(url, 'telegram_notify_link')}"

    def _telegram_box(self, state: FormState) -> str:
        """The "Notify me on Telegram" box (T115, P13 R1), only when notifications
        are set up on this server."""
        if self._notifications is None:
            return ""
        t = self._text
        return (
            '<div class="field checkbox-field">'
            '<input id="telegram_notify" name="telegram_notify" type="checkbox" '
            'value="on" aria-describedby="telegram_notify-hint"'
            f"{' checked' if state.telegram_notify else ''}>"
            f'<label for="telegram_notify">{escape(t["telegram_notify_label"])}</label>'
            f'<p class="field-hint" id="telegram_notify-hint">'
            f"{escape(t['telegram_notify_hint'])}{self._telegram_website_link(' ')}</p>"
            "</div>"
        )

    def _client_name(self, pending: PendingAuthorization) -> str:
        name = " ".join((pending.client_name or "").split())
        if not name:
            return self._text["default_client"]
        if len(name) > MAX_CLIENT_NAME_LENGTH:
            name = name[: MAX_CLIENT_NAME_LENGTH - 1].rstrip() + "…"
        return name

    def _form(
        self,
        pending: PendingAuthorization,
        token: str,
        state: FormState,
        *,
        status: int = 200,
    ) -> Response:
        t = self._text
        client = self._client_name(pending)
        host = redirect_host(pending.redirect_uri)
        title_text = t["connect_title"].format(
            client=t["client_with_host"].format(client=client, host=host)
        )
        client_html = escape(t["client_with_host"]).format(
            client=f'<span class="client">{escape(client)}</span>',
            host=f'<bdi class="client-host" dir="ltr">{escape(host)}</bdi>',
        )
        title_html = escape(t["connect_title"]).format(client=client_html)
        errors = {e.target: e for e in state.errors if e.target is not None}
        parts = [f"<h1>{title_html}</h1>"]
        if state.errors:
            parts.append(self._error_summary(state.errors))
        parts.append(f"<p>{escape(t['can_do'])}</p>")
        parts.append(
            f'<div class="notice" role="note" aria-label="{escape(t["notice_label"])}">'
            '<span class="notice-icon" aria-hidden="true">i</span>'
            f"<p>{escape(t['disclosure'])}"
            f"{self._privacy_link('how_this_works', '#password', before=' ')}</p>"
            "</div>"
        )
        parts.append(
            f'<form class="login" method="post" action="{LOGIN_PATH}" novalidate>'
            f'<input type="hidden" name="request" value="{escape(pending.request_id)}">'
            f'<input type="hidden" name="csrf" value="{escape(token)}">'
            + form_field(
                "username",
                t["username_label"],
                f'<input id="username" name="username" type="text" dir="ltr" '
                f'value="{escape(state.username)}" autocomplete="username" '
                f'autocapitalize="none" spellcheck="false" required'
                f"{invalid_attributes('username', errors)}>",
                errors,
            )
            + form_field(
                "password",
                t["password_label"],
                '<div class="password-row">'
                '<input id="password" name="password" type="password" dir="ltr" '
                f'autocomplete="current-password" required{invalid_attributes("password", errors)}>'
                '<button type="button" class="show-password" aria-controls="password" '
                f'aria-pressed="false" data-show="{escape(t["show_password"])}" '
                f'data-hide="{escape(t["hide_password"])}" hidden>'
                f"{escape(t['show_password'])}</button>"
                "</div>",
                errors,
            )
            + '<div class="field checkbox-field">'
            '<input id="grade_access" name="grade_access" type="checkbox" value="on" '
            f'aria-describedby="grade_access-hint"{" checked" if state.grade_access else ""}>'
            f'<label for="grade_access">{escape(t["grade_access_label"])}</label>'
            f'<p class="field-hint" id="grade_access-hint">{escape(t["grade_access_hint"])}</p>'
            "</div>" + self._telegram_box(state) + '<div class="actions">'
            '<button type="submit" name="action" value="connect" class="primary" '
            f'data-label="{escape(t["connect"])}" '
            f'data-checking="{escape(t["checking"])}">{escape(t["connect"])}</button>'
            '<button type="submit" name="action" value="cancel" class="secondary" '
            f"formnovalidate>{escape(t['cancel'])}</button>"
            "</div>"
            "</form>"
        )
        parts.append(
            f'<p class="privacy-line">{escape(t["privacy_line"])}'
            f"{self._privacy_link('privacy_link', before=' ')}</p>"
        )
        return self._page(title_text, "".join(parts), status, script=True)


def redirect_host(redirect_uri: str) -> str:
    """The host the browser goes back to after this sign-in, as shown to the student.

    The host of the redirect URI this authorization request uses, so a fake app that
    borrows a real app's name still shows its own host (anti-phishing). An
    internationalized host is shown in its ASCII (`xn--`) form, so it can't pass for
    a look-alike. A URI without a host (an app's own scheme, like `cursor:/cb`)
    shows its scheme.
    """
    try:
        url = urlsplit(redirect_uri)
        host = url.hostname
    except ValueError:
        return redirect_uri[:MAX_HOST_LENGTH]
    if not host:
        return f"{url.scheme}:" if url.scheme else redirect_uri[:MAX_HOST_LENGTH]
    if ":" in host:
        return f"[{host}]"
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            pass
    return host[:MAX_HOST_LENGTH]


def invalid_attributes(name: str, errors: Mapping[str, FormError]) -> str:
    if name not in errors:
        return ""
    return f' aria-invalid="true" aria-describedby="{name}-error"'


def form_field(
    name: str, label: str, control: str, errors: Mapping[str, FormError]
) -> str:
    error = errors.get(name)
    error_html = (
        f'<p class="field-error" id="{name}-error">{escape(error.message)}</p>'
        if error
        else ""
    )
    return (
        f'<div class="field"><label for="{name}">{escape(label)}</label>'
        f"{control}{error_html}</div>"
    )


async def read_form(request: Request) -> dict[str, str] | None:
    """The posted form fields, or `None` if the body isn't a small urlencoded form."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip()
    if content_type.lower() != "application/x-www-form-urlencoded":
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_FORM_BYTES:
            return None
    try:
        fields = parse_qs(
            body.decode("ascii"),
            keep_blank_values=True,
            encoding="utf-8",
            errors="strict",
            max_num_fields=_FORM_FIELDS,
        )
    except (UnicodeDecodeError, ValueError):
        return None
    return {name: values[0] for name, values in fields.items()}


def add_login_page(server: GiuServer, page: LoginPage) -> None:
    """Serve `page` at `LOGIN_PATH`, and its stylesheet and script under `ASSETS_PATH`."""
    assets = {name: (_asset(name), media) for name, media in _ASSETS.items()}

    # The SDK's `custom_route` has no return annotation.
    @server.custom_route(  # type: ignore[untyped-decorator]
        LOGIN_PATH, methods=["GET", "POST"], include_in_schema=False
    )
    async def login(request: Request) -> Response:
        return await page(request)

    @server.custom_route(  # type: ignore[untyped-decorator]
        f"{ASSETS_PATH}/{{name}}", methods=["GET"], include_in_schema=False
    )
    async def asset(request: Request) -> Response:
        found = assets.get(request.path_params["name"])
        if found is None:
            return Response(status_code=404)
        body, media_type = found
        return Response(
            body,
            media_type=media_type,
            headers={
                "cache-control": "public, max-age=3600",
                "x-content-type-options": "nosniff",
            },
        )
