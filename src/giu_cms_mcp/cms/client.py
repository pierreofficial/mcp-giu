"""HTTP client for the GIU CMS: NTLM login, the request allow-list, no retry on 401.

Every request the client sends, including each redirect hop and each leg of
the NTLM handshake, goes through `AllowListAdapter`, which calls
`check_request` (D08) and then the kill switch (`kill_switch.py`) before
anything reaches the network. Every response is
checked for the CMS's HTTP 200 error page (`error_page.py`) before it is
returned.
"""

import asyncio
import json
import logging
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any, Protocol
from urllib.parse import urlsplit

import requests
from requests.adapters import BaseAdapter, HTTPAdapter
from requests_ntlm import HttpNtlmAuth

from giu_cms_mcp.cms.allow_list import CMS_HOST, BlockedRequestError, check_request
from giu_cms_mcp.cms.error_page import NotFound, check_response
from giu_cms_mcp.cms.kill_switch import KillSwitch, current_kill_switch
from giu_cms_mcp.cms.nt_hash import is_nt_hash, nt_hash_from_password
from giu_cms_mcp.config import Secret

logger = logging.getLogger(__name__)

CMS_BASE_URL = f"https://{CMS_HOST}"
NTLM_DOMAIN = "GIUAS"
# The UPN suffix `canonical_username` maps (`jane@giu-uni.de` is `jane`; owner
# decision on T066 Q4). Other suffixes are passed as typed.
UPN_SUFFIX = "giu-uni.de"
DEFAULT_TIMEOUT_SECONDS = 30.0
JSON_CONTENT_TYPE = "application/json; charset=utf-8"

# pyspnego reads a password of the form `<LM hash>:<NT hash>` as hashes. The LM
# hash is unused by NTLMv2, so it is zeros.
_EMPTY_LM_HASH = "0" * 32

_blocked_lock = threading.Lock()
_blocked_count = 0


def canonical_username(username: str) -> str | None:
    """The CMS account name in one form, or None when it can't be a GIU account.

    `jane`, `GIUAS\\jane` and `jane@giu-uni.de` sign in to the same account
    (`_ntlm_auth` adds the domain), so the login limiter, the vault and "disconnect
    all" must see them as one username. Strips spaces, a leading `GIUAS\\` and a
    trailing `@giu-uni.de` (any case). Another domain, a second backslash, a slash,
    a control character, or an `@` left before `@giu-uni.de` gives None, without a
    CMS request. A name with another `@` suffix is passed as typed.
    """
    name = username.strip()
    domain, backslash, rest = name.partition("\\")
    if backslash:
        if domain.casefold() != NTLM_DOMAIN.casefold():
            return None
        name = rest.strip()
    local, at, suffix = name.rpartition("@")
    if at and suffix.strip().casefold() == UPN_SUFFIX:
        if "@" in local:
            return None
        name = local.strip()
    if not name or any(c in "\\/" or ord(c) < 32 or ord(c) == 127 for c in name):
        return None
    return name


def blocked_request_count() -> int:
    """How many requests the allow-list has blocked in this process (T062 alerts on it)."""
    with _blocked_lock:
        return _blocked_count


def _record_blocked(error: BlockedRequestError) -> None:
    global _blocked_count
    with _blocked_lock:
        _blocked_count += 1
        total = _blocked_count
    # Method and path only: the error never holds the query string or the body.
    logger.error(
        "cms_request_blocked",
        extra={"method": error.method, "path": error.path, "blocked_total": total},
    )


class CmsAuthError(Exception):
    """The CMS answered 401: the credentials were rejected. Never retried."""

    def __init__(self) -> None:
        super().__init__("The CMS rejected the credentials (HTTP 401); not retried.")


class CmsSessionEnded(Exception):
    """The CMS session had ended and this request wasn't allowed to log in again
    (T163). Nothing was sent with the student's credentials, and the client stays
    usable: the student's next request logs in."""

    def __init__(self) -> None:
        super().__init__("The CMS session ended.")


class AllowListAdapter(BaseAdapter):
    """Transport adapter that sends a request only if it passes the allow-list.

    It wraps the real transport (`inner`). Blocked requests are logged (method
    and path only), counted, and raised as `BlockedRequestError`. While the
    kill switch is on, nothing is sent and `CmsPausedError` is raised. Sent
    requests are logged with their method, path, status and duration.

    `kill_switch` defaults to the process's switch (`current_kill_switch()`),
    looked up for every request.
    """

    def __init__(
        self, inner: BaseAdapter, *, kill_switch: KillSwitch | None = None
    ) -> None:
        super().__init__()
        self._inner = inner
        self._kill_switch = kill_switch

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: None | float | tuple[float, float] | tuple[float, None] = None,
        verify: bool | str = True,
        cert: None | bytes | str | tuple[bytes | str, bytes | str] = None,
        proxies: Mapping[str, str] | None = None,
    ) -> requests.Response:
        try:
            check_request(
                request.method or "",
                request.url or "",
                body=request.body,
                headers=request.headers,
            )
        except BlockedRequestError as error:
            _record_blocked(error)
            raise
        kill_switch = self._kill_switch or current_kill_switch()
        kill_switch.check(request.method or "", urlsplit(request.url or "").path)
        started = time.monotonic()
        try:
            response = self._inner.send(
                request,
                stream=stream,
                timeout=timeout,
                verify=verify,
                cert=cert,
                proxies=proxies,
            )
        except requests.RequestException as error:
            # The error type only: its message quotes the URL.
            logger.warning(
                "cms_request_failed",
                extra={
                    "method": request.method,
                    "path": urlsplit(request.url or "").path,
                    "error_type": type(error).__name__,
                    "duration_ms": round((time.monotonic() - started) * 1000),
                },
            )
            raise
        # Method, path, status and duration only: no query string, headers or body.
        logger.info(
            "cms_request",
            extra={
                "method": request.method,
                "path": urlsplit(request.url or "").path,
                "status": response.status_code,
                "duration_ms": round((time.monotonic() - started) * 1000),
            },
        )
        # requests-ntlm sends the handshake legs with `response.connection.send`:
        # point it back at this adapter so they are checked too.
        response.connection = self  # type: ignore[assignment]
        return response

    def close(self) -> None:
        self._inner.close()


class LoginGate(Protocol):
    """Decides whether an NTLM handshake may run, and records its result (T122).

    `run` calls `handshake` (which sends the student's credentials) and returns its
    response, or returns None without calling it when the student's password must
    not be tried. The hosted processes pass a `giu_cms_mcp.auth.login_guard.
    LoginGuard`, which holds the per-student login lock in Postgres meanwhile.
    """

    def run(
        self, handshake: Callable[[], requests.Response]
    ) -> requests.Response | None: ...


def login_blocked(response: requests.Response) -> bool:
    """True for a 401 returned because the gate refused the handshake: nothing
    was sent with the student's credentials."""
    return bool(getattr(response, "login_blocked", False))


class GuardedNtlmAuth(HttpNtlmAuth):
    """`HttpNtlmAuth` whose handshakes go through a `LoginGate`, if one is set.

    The handshake runs whenever the server challenges with a 401: the first login
    and every new login after the session expires. When the gate refuses, the
    server's challenge is returned unchanged, so the client handles it as a 401
    without having sent the credentials.
    """

    gate: LoginGate | None = None
    may_login: bool = True
    """False while a request that must not log in runs (`CmsClient.get`)."""

    def retry_using_http_NTLM_auth(
        self,
        auth_header_field: str,
        auth_header: str,
        response: requests.Response,
        auth_type: str,
        args: Any,
    ) -> requests.Response:
        if not self.may_login and auth_header not in response.request.headers:
            response.session_ended = True  # type: ignore[attr-defined]
            return response
        gate = self.gate
        if gate is None or auth_header in response.request.headers:
            return super().retry_using_http_NTLM_auth(
                auth_header_field, auth_header, response, auth_type, args
            )

        def handshake() -> requests.Response:
            return HttpNtlmAuth.retry_using_http_NTLM_auth(
                self, auth_header_field, auth_header, response, auth_type, args
            )

        result = gate.run(handshake)
        if result is None:
            response.login_blocked = True  # type: ignore[attr-defined]
            return response
        return result


def _ntlm_auth(
    username: Secret[str], nt_hash: Secret[str], gate: LoginGate | None = None
) -> GuardedNtlmAuth:
    if not is_nt_hash(nt_hash.get_secret_value()):
        raise ValueError("nt_hash must be 32 hex digits")
    user = username.get_secret_value()
    account = user if "\\" in user else f"{NTLM_DOMAIN}\\{user}"
    auth = GuardedNtlmAuth(account, f"{_EMPTY_LM_HASH}:{nt_hash.get_secret_value()}")
    auth.gate = gate
    return auth


class CmsClient:
    """One student's CMS session (D01).

    Log in with the NT hash. After a 401 the client is invalid: it raises
    `CmsAuthError` and sends nothing more, because a retried 401 can lock the
    student's university account. While the kill switch is on it sends
    nothing and raises `CmsPausedError`.
    """

    def __init__(
        self,
        username: Secret[str],
        nt_hash: Secret[str],
        *,
        transport: BaseAdapter | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        kill_switch: KillSwitch | None = None,
    ) -> None:
        self._timeout = timeout
        self._lock = threading.Lock()
        self._invalid = False
        self._gate: LoginGate | None = None
        self._session = requests.Session()
        self._session.trust_env = False
        self._session.auth = _ntlm_auth(username, nt_hash)
        adapter = AllowListAdapter(transport or HTTPAdapter(), kill_switch=kill_switch)
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)

    @classmethod
    def from_password(
        cls,
        username: Secret[str],
        password: Secret[str],
        *,
        transport: BaseAdapter | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        kill_switch: KillSwitch | None = None,
    ) -> "CmsClient":
        """Compute the NT hash once; the password itself is not kept."""
        return cls(
            username,
            nt_hash_from_password(password),
            transport=transport,
            timeout=timeout,
            kill_switch=kill_switch,
        )

    @property
    def invalid(self) -> bool:
        """True after a 401: the client sends nothing more."""
        return self._invalid

    def use_credentials(self, username: Secret[str], nt_hash: Secret[str]) -> None:
        """Log in with these credentials from now on, when the session next expires.

        The current session is kept: nothing is sent. Waits for a request in
        progress to finish.
        """
        with self._lock:
            self._session.auth = _ntlm_auth(username, nt_hash, self._gate)

    def guard_logins(self, gate: LoginGate) -> None:
        """Run every NTLM handshake of this client through `gate` (T122), including
        those with credentials given later to `use_credentials`."""
        with self._lock:
            self._gate = gate
            auth = self._session.auth
            assert isinstance(auth, GuardedNtlmAuth)
            auth.gate = gate

    def get(
        self,
        path: str,
        *,
        allow_redirects: bool = True,
        stream: bool = False,
        login: bool = True,
    ) -> requests.Response:
        """GET `path` (with its query string) on the CMS.

        Raises `CmsAuthError` on a 401, `BlockedRequestError` for a request
        that is not on the allow-list, `CmsPausedError` while the kill switch
        is on, and `NotFound` when the CMS answers with its error page
        (HTTP 200), so no parser ever sees that page.

        With `stream`, the body is not read yet (file downloads): the caller reads
        it with `iter_content` and must close the response. Without `login`, a
        request that would have to log in raises `CmsSessionEnded` instead.
        """
        return self._send(
            "GET", path, allow_redirects=allow_redirects, stream=stream, login=login
        )

    def post(self, path: str, json_body: Mapping[str, object]) -> requests.Response:
        """POST `json_body` as JSON to `path` on the CMS (a page's PageMethod).

        Only the group chat's two read PageMethods pass the allow-list (D08); any
        other POST raises `BlockedRequestError` before it leaves the process.
        Redirects are not followed. Raises like `get`.
        """
        body = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        return self._send(
            "POST",
            path,
            allow_redirects=False,
            data=body,
            headers={"Content-Type": JSON_CONTENT_TYPE},
        )

    def _send(
        self,
        method: str,
        path: str,
        *,
        allow_redirects: bool,
        stream: bool = False,
        data: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        login: bool = True,
    ) -> requests.Response:
        if not path.startswith("/"):
            raise ValueError("path must start with '/'")
        with self._lock:
            if self._invalid:
                raise CmsAuthError()
            auth = self._session.auth
            assert isinstance(auth, GuardedNtlmAuth)
            auth.may_login = login
            try:
                response = self._session.request(
                    method,
                    CMS_BASE_URL + path,
                    data=data,
                    headers=headers,
                    allow_redirects=allow_redirects,
                    timeout=self._timeout,
                    stream=stream,
                )
            finally:
                auth.may_login = True
            if getattr(response, "session_ended", False):
                response.close()
                raise CmsSessionEnded()
            if response.status_code == 401:
                self._invalid = True
                response.close()
                if login_blocked(response):
                    # The password already stopped working: nothing was sent.
                    logger.info(
                        "cms_login_blocked", extra={"path": urlsplit(path).path}
                    )
                    raise CmsAuthError()
                # Counted by the `cms_auth_rejected_spike` alert (T062). The path only:
                # no query string, no account.
                logger.warning("cms_auth_rejected", extra={"path": urlsplit(path).path})
                raise CmsAuthError()
        try:
            check_response(response)
        except NotFound:
            response.close()
            raise
        return response

    def login(self) -> None:
        """Log in: `GET /`, which redirects to the student home page."""
        self.get("/").close()

    async def aget(
        self, path: str, *, allow_redirects: bool = True, stream: bool = False
    ) -> requests.Response:
        """`get` in a worker thread, so the event loop isn't blocked."""
        return await asyncio.to_thread(
            self.get, path, allow_redirects=allow_redirects, stream=stream
        )

    async def apost(
        self, path: str, json_body: Mapping[str, object]
    ) -> requests.Response:
        """`post` in a worker thread."""
        return await asyncio.to_thread(self.post, path, json_body)

    async def alogin(self) -> None:
        """`login` in a worker thread."""
        await asyncio.to_thread(self.login)

    def close(self, *, wait: bool = True) -> None:
        """Close the session; waits for a request in progress to finish, unless
        `wait` is False (a background request while the server stops)."""
        if not wait:
            self._session.close()
            return
        with self._lock:
            self._session.close()

    def __repr__(self) -> str:
        return f"CmsClient(invalid={self._invalid})"
