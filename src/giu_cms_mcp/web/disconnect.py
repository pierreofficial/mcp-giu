"""The "disconnect all devices" page at `/disconnect` (T057, P07 R11, R15, R16).

For a student who can't use their AI app any more (for example a lost phone), so
can't disconnect it there. The page:

1. Says how to disconnect one AI app (in that app: removing the connector or logging
   out revokes its token at `/revoke`, which ends that connection only) and offers
   to disconnect every device.
2. Binds the form to the browser that opened it: a random token in a `SameSite=Strict`
   cookie and the same token in a hidden field. A form posted from another site has
   no cookie and is refused.
3. On submit, checks the username and password exactly like the login page
   (`FormPage._checked`): the attempt limiter first, then one CMS login, never
   retried, and the outcome is counted toward the same limits (T055). A wrong
   password revokes nothing.
4. On success, deletes the student with every connection, vault entry and token,
   and all their personal data (`giu_cms_mcp.auth.disconnect.Disconnector`). The
   shared file cache is kept.

The confirmation is the same whether or not the student had a connection, so the
page doesn't tell anyone who uses the service. As on the login page, the password
is never logged, stored or sent back, and usernames aren't logged.
"""

import hashlib
import hmac
import logging
import secrets
from collections.abc import Callable, Mapping
from html import escape
from typing import Protocol
from uuid import UUID

from starlette.requests import HTTPConnection, Request
from starlette.responses import Response

from giu_cms_mcp.cms.client import canonical_username
from giu_cms_mcp.config import Secret
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.web.login import (
    DISCONNECT_PATH,
    MAX_FIELD_LENGTH,
    CheckEvents,
    CredentialCheck,
    FormError,
    FormPage,
    FormState,
    LoginAttempt,
    LoginLimiter,
    Refused,
    form_field,
    invalid_attributes,
    read_form,
)

logger = logging.getLogger(__name__)

CSRF_COOKIE_MAX_AGE = 60 * 60
"""How long the disconnect form can stay open before it must be reloaded."""

_EVENTS = CheckEvents(
    limiter_failed="disconnect_limiter_failed",
    blocked="disconnect_blocked",
    wrong_credentials="disconnect_wrong_credentials",
    cms_unavailable="disconnect_cms_unavailable",
)


class UserLookup(Protocol):
    """Finds a student's user ID by username: `NtHashVault` (T054)."""

    async def user_id_for(self, username: Secret[str]) -> UUID | None: ...


class AllDisconnector(Protocol):
    """Ends every connection of a student: `Disconnector` (T057)."""

    async def disconnect_all(self, user_id: UUID) -> None: ...


class DisconnectPage(FormPage):
    """The "disconnect all devices" page at `DISCONNECT_PATH` (GET shows it, POST
    submits it)."""

    _events = _EVENTS
    _logger = logger
    _path = DISCONNECT_PATH

    def __init__(
        self,
        *,
        public_url: str,
        users: UserLookup,
        disconnector: AllDisconnector,
        check: CredentialCheck | None = None,
        limiter: LoginLimiter | None = None,
        client_ip: Callable[[HTTPConnection], str | None] | None = None,
        strings: Mapping[str, Mapping[str, str]] | None = None,
        site_url: str | None = None,
    ) -> None:
        super().__init__(
            public_url=public_url,
            check=check,
            limiter=limiter,
            client_ip=client_ip,
            strings=strings,
            site_url=site_url,
        )
        self._users = users
        self._disconnector = disconnector
        self._checking: set[bytes] = set()
        """The token hashes of the forms whose check is running."""

    async def _respond(self, request: Request) -> Response:
        if request.method == "POST":
            return await self._submit(request)
        logger.info("disconnect_page_shown")
        return self._new_form(FormState())

    async def _submit(self, request: Request) -> Response:
        form = await read_form(request)
        if form is None:
            logger.warning("disconnect_bad_form")
            return self._message(400, "disconnect_failed_title", "disconnect_failed")
        username = form.get("username", "").strip()
        state = FormState(username)
        cookie = request.cookies.get(self._cookie_name(), "")
        csrf = form.get("csrf", "")
        if not cookie or not hmac.compare_digest(csrf.encode(), cookie.encode()):
            logger.warning("disconnect_csrf_failed")
            state.errors.append(FormError(self._text["disconnect_form_expired"]))
            return self._new_form(state, status=403)
        token_hash = hashlib.sha256(cookie.encode()).digest()
        if token_hash in self._checking:
            state.errors.append(FormError(self._text["already_checking"]))
            return self._form(cookie, state, status=409)

        password = Secret(form.get("password", ""))
        if not username:
            state.errors.append(FormError(self._text["enter_username"], "username"))
        if not password.get_secret_value():
            state.errors.append(FormError(self._text["enter_password"], "password"))
        if state.errors:
            return self._form(cookie, state)
        if (
            len(username) > MAX_FIELD_LENGTH
            or len(password.get_secret_value()) > MAX_FIELD_LENGTH
        ):
            logger.info("disconnect_input_too_long")
            state.errors.append(FormError(self._text["wrong_credentials"]))
            return self._form(cookie, state)
        account = canonical_username(username)
        if account is None:
            logger.info("disconnect_username_rejected")
            state.errors.append(FormError(self._text["wrong_credentials"]))
            return self._form(cookie, state)

        attempt = LoginAttempt(Secret(account), self._client_ip(request))
        self._checking.add(token_hash)
        try:
            return await self._disconnect(cookie, state, attempt, password)
        finally:
            self._checking.discard(token_hash)

    async def _disconnect(
        self,
        cookie: str,
        state: FormState,
        attempt: LoginAttempt,
        password: Secret[str],
    ) -> Response:
        result = await self._checked(attempt, password, {})
        if isinstance(result, Refused):
            state.errors.append(FormError(result.message))
            response = self._form(cookie, state, status=result.status)
            if result.retry_after is not None:
                response.headers["Retry-After"] = str(result.retry_after)
            return response
        try:
            user_id = await self._users.user_id_for(attempt.username)
            if user_id is not None:
                await self._disconnector.disconnect_all(user_id)
        except Exception as exc:  # noqa: BLE001 - the student sees a page, not a 500
            logger.error("disconnect_all_failed", extra={"error": type(exc).__name__})
            return self._message(500, "disconnect_failed_title", "disconnect_failed")
        logger.info("disconnect_all_succeeded")
        response = self._message(200, "disconnected_all_title", "disconnected_all")
        response.delete_cookie(
            self._cookie_name(),
            path="/",
            secure=self._secure,
            httponly=True,
            samesite="strict",
        )
        return response

    # Rendering

    def _cookie_name(self) -> str:
        prefix = "__Host-" if self._secure else ""
        return f"{prefix}giu_disconnect"

    def _new_form(self, state: FormState, *, status: int = 200) -> Response:
        """The form with a new token, also set in the browser's cookie."""
        token = secrets.token_urlsafe(32)
        response = self._form(token, state, status=status)
        response.set_cookie(
            self._cookie_name(),
            token,
            max_age=CSRF_COOKIE_MAX_AGE,
            path="/",
            secure=self._secure,
            httponly=True,
            samesite="strict",
        )
        return response

    def _form(self, token: str, state: FormState, *, status: int = 200) -> Response:
        t = self._text
        errors = {e.target: e for e in state.errors if e.target is not None}
        parts = [f"<h1>{escape(t['disconnect_title'])}</h1>"]
        if state.errors:
            parts.append(self._error_summary(state.errors))
        parts.append(f"<p>{escape(t['disconnect_one'])}</p>")
        parts.append(f"<p>{escape(t['disconnect_intro'])}</p>")
        parts.append(
            f'<form class="login" method="post" action="{DISCONNECT_PATH}" novalidate>'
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
                'autocomplete="current-password" required'
                f"{invalid_attributes('password', errors)}>"
                '<button type="button" class="show-password" aria-controls="password" '
                f'aria-pressed="false" data-show="{escape(t["show_password"])}" '
                f'data-hide="{escape(t["hide_password"])}" hidden>'
                f"{escape(t['show_password'])}</button>"
                "</div>",
                errors,
            )
            + '<div class="actions">'
            '<button type="submit" name="action" value="disconnect" class="primary" '
            f'data-label="{escape(t["disconnect_all"])}" '
            f'data-checking="{escape(t["checking"])}">'
            f"{escape(t['disconnect_all'])}</button>"
            "</div>"
            "</form>"
        )
        parts.append(
            f'<p class="privacy-line">{escape(t["disconnect_kept"])}'
            f"{self._privacy_link('privacy_link', before=' ')}</p>"
        )
        return self._page(t["disconnect_title"], "".join(parts), status, script=True)


def add_disconnect_page(server: GiuServer, page: DisconnectPage) -> None:
    """Serve `page` at `DISCONNECT_PATH`. Its assets come with `add_login_page`."""

    # The SDK's `custom_route` has no return annotation.
    @server.custom_route(  # type: ignore[untyped-decorator]
        DISCONNECT_PATH, methods=["GET", "POST"], include_in_schema=False
    )
    async def disconnect(request: Request) -> Response:
        return await page(request)
