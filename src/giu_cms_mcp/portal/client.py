"""HTTP client for the student portal (`portal.giu-uni.de`, T088, D16).

It is built like `CmsClient` (D01): NTLM with the username and NT hash from the
vault, one `requests` session per student, and no retry on a 401. Every request,
including each redirect hop and each leg of the NTLM handshake, goes through
`PortalAdapter`, which runs the portal allow-list (`allow_list.check_request`,
T089), then the CMS kill switch and the portal's own switch, before anything
reaches the network.

Portal quirks handled here (docs/engineering/cms-reference.md#student-portal):

- A new session must `GET /` first; it redirects through `/GIUb/Default.aspx` to
  `/GIUb/EXTStudent/Home.aspx`. The client does that once per session before its
  first page, and again if the portal later sends a page request back to `/` or
  `Default.aspx` (its session expired).
- The portal serves downlevel markup to browsers it doesn't know, so every
  request carries one desktop Chrome `User-Agent` (`PORTAL_USER_AGENT`).
- A closed service redirects to `/WWW/SystemMessage.aspx?err=<reason>`. That
  redirect is never followed: `PortalServiceClosed` carries the reason, read from
  the `Location` header.

Redirects are followed by the client, one hop at a time, so each hop is checked
and counted against the student's rate limit (`on_request`).
"""

import asyncio
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping
from urllib.parse import parse_qs, urljoin, urlsplit

import requests
from requests.adapters import BaseAdapter, HTTPAdapter

from giu_cms_mcp.cms.client import DEFAULT_TIMEOUT_SECONDS, _ntlm_auth
from giu_cms_mcp.cms.kill_switch import KillSwitch, current_kill_switch
from giu_cms_mcp.config import DEFAULT_PORTAL_USER_AGENT, Secret
from giu_cms_mcp.portal.allow_list import PORTAL_HOST, check_request
from giu_cms_mcp.portal.kill_switch import (
    PortalKillSwitch,
    current_portal_kill_switch,
)

logger = logging.getLogger(__name__)

PORTAL_BASE_URL = f"https://{PORTAL_HOST}"
BOOTSTRAP_PATH = "/"
HOME_PATH = "/GIUb/EXTStudent/Home.aspx"
SYSTEM_MESSAGE_PATH = "/WWW/SystemMessage.aspx"
MAX_REDIRECTS = 5
MAX_REASON_LENGTH = 200

# Pages the portal sends an expired (or new) session back to, lowercased.
_BOOTSTRAP_PATHS = frozenset({"/", "/giub/default.aspx"})
_START_PATHS = _BOOTSTRAP_PATHS | {HOME_PATH.lower()}
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]+")


class PortalAuthError(Exception):
    """The portal answered 401: it refused the student's login. Never retried.

    The vault is not invalidated: the same hash may still work on the CMS
    (T088 Q2).
    """

    code = "auth_invalid"

    def __init__(self) -> None:
        super().__init__("The portal refused the login (HTTP 401); not retried.")


class PortalUnavailableError(Exception):
    """The portal didn't answer, or answered with an error status."""

    code = "portal_unavailable"

    def __init__(self, status: int | None = None) -> None:
        self.status = status
        detail = f"HTTP {status}" if status is not None else "no answer"
        super().__init__(f"The portal is unavailable ({detail}).")


class PortalServiceClosed(Exception):
    """The portal redirected to `SystemMessage.aspx`: the service is closed.

    `reason` is the portal's own message from the redirect's `err` parameter,
    decoded and at most 200 characters ("" if it gave none). `path` is the page
    that was asked for. Not a failure of the client: tools that report service
    status (T095) catch it and may cache it like a page.
    """

    code = "service_closed"

    def __init__(self, path: str, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__("The portal service is closed.")


def closed_reason(location: str) -> str:
    """The `err` reason of a `SystemMessage.aspx` redirect, decoded and shortened."""
    values = parse_qs(urlsplit(location).query).get("err", [])
    reason = _CONTROL_CHARACTERS.sub(" ", values[0] if values else "")
    return " ".join(reason.split())[:MAX_REASON_LENGTH]


def _is_system_message(url: str) -> bool:
    parts = urlsplit(url)
    return (
        parts.hostname is None or parts.hostname.lower() == PORTAL_HOST
    ) and parts.path.lower() == SYSTEM_MESSAGE_PATH.lower()


class PortalAdapter(BaseAdapter):
    """Transport adapter that sends a request only if the portal gate allows it.

    It wraps the real transport (`inner`). The portal `check_request` counts,
    logs and alerts on blocked requests itself and raises
    `BlockedPortalRequestError`. While the CMS kill switch or the portal switch
    is on, nothing is sent and `CmsPausedError` (or `PortalPausedError`) is
    raised. Sent requests are logged as `portal_request` with their method, path,
    status and duration only.

    The switches default to the process's (`current_kill_switch()`,
    `current_portal_kill_switch()`), looked up for every request.
    """

    def __init__(
        self,
        inner: BaseAdapter,
        *,
        kill_switch: KillSwitch | None = None,
        portal_kill_switch: PortalKillSwitch | None = None,
    ) -> None:
        super().__init__()
        self._inner = inner
        self._kill_switch = kill_switch
        self._portal_kill_switch = portal_kill_switch

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: None | float | tuple[float, float] | tuple[float, None] = None,
        verify: bool | str = True,
        cert: None | bytes | str | tuple[bytes | str, bytes | str] = None,
        proxies: Mapping[str, str] | None = None,
    ) -> requests.Response:
        method = request.method or ""
        path = urlsplit(request.url or "").path
        check_request(
            method, request.url or "", body=request.body, headers=request.headers
        )
        (self._kill_switch or current_kill_switch()).check(method, path)
        (self._portal_kill_switch or current_portal_kill_switch()).check(method, path)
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
                "portal_request_failed",
                extra={
                    "method": method,
                    "path": path,
                    "error_type": type(error).__name__,
                    "duration_ms": round((time.monotonic() - started) * 1000),
                },
            )
            raise
        # Method, path, status and duration only: no query string, headers or body.
        logger.info(
            "portal_request",
            extra={
                "method": method,
                "path": path,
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


class PortalClient:
    """One student's portal session.

    Log in with the NT hash. After a 401 the client is invalid: it raises
    `PortalAuthError` and sends nothing more. `on_request` is called before each
    page request and each redirect hop (not the NTLM legs), so the session pool
    can count them against the student's rate limit; it may raise to stop the
    request before it is sent.
    """

    def __init__(
        self,
        username: Secret[str],
        nt_hash: Secret[str],
        *,
        transport: BaseAdapter | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        user_agent: str = DEFAULT_PORTAL_USER_AGENT,
        kill_switch: KillSwitch | None = None,
        portal_kill_switch: PortalKillSwitch | None = None,
    ) -> None:
        self._timeout = timeout
        self._lock = threading.Lock()
        self._invalid = False
        self._warm = False
        self._session = requests.Session()
        self._session.trust_env = False
        self._session.auth = _ntlm_auth(username, nt_hash)
        self._session.headers["User-Agent"] = user_agent
        adapter = PortalAdapter(
            transport or HTTPAdapter(),
            kill_switch=kill_switch,
            portal_kill_switch=portal_kill_switch,
        )
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)

    @property
    def invalid(self) -> bool:
        """True after a 401: the client sends nothing more."""
        return self._invalid

    @property
    def warm(self) -> bool:
        """True once the session has done its `GET /` bootstrap."""
        return self._warm

    def use_credentials(self, username: Secret[str], nt_hash: Secret[str]) -> None:
        """Log in with these credentials when the session next expires. Sends nothing."""
        auth = _ntlm_auth(username, nt_hash)
        with self._lock:
            self._session.auth = auth

    def get(
        self, path: str, *, on_request: Callable[[], None] | None = None
    ) -> requests.Response:
        """GET `path` on the portal, after the session's bootstrap if it has none yet.

        Returns the final page (HTTP 200). Raises `PortalServiceClosed` for a
        `SystemMessage.aspx` redirect, `PortalAuthError` on a 401,
        `PortalUnavailableError` for a network failure or an error status,
        `BlockedPortalRequestError` for a request or redirect off the allow-list,
        and `CmsPausedError` while either switch is on. Nothing is retried.
        """
        if not path.startswith("/"):
            raise ValueError("path must start with '/'")
        count = on_request or (lambda: None)
        with self._lock:
            if self._invalid:
                raise PortalAuthError()
            if not self._warm:
                self._bootstrap(count)
            response, restarted = self._follow(path, count)
            if restarted and urlsplit(path).path.lower() not in _START_PATHS:
                # The portal sent the request back to the start: the session
                # expired, and the redirects just started a new one. Ask once
                # more; never more than once.
                response.close()
                logger.info(
                    "portal_session_restarted", extra={"path": urlsplit(path).path}
                )
                response, _ = self._follow(path, count)
        return response

    def login(self) -> None:
        """Start the session: `GET /`, which redirects to the student home page."""
        with self._lock:
            if self._invalid:
                raise PortalAuthError()
            self._bootstrap(lambda: None)

    async def aget(
        self, path: str, *, on_request: Callable[[], None] | None = None
    ) -> requests.Response:
        """`get` in a worker thread, so the event loop isn't blocked."""
        return await asyncio.to_thread(self.get, path, on_request=on_request)

    def close(self) -> None:
        """Close the session; waits for a request in progress to finish."""
        with self._lock:
            self._session.close()

    def _bootstrap(self, count: Callable[[], None]) -> None:
        response, _ = self._follow(BOOTSTRAP_PATH, count)
        response.close()
        self._warm = True

    def _follow(
        self, path: str, count: Callable[[], None]
    ) -> tuple[requests.Response, bool]:
        """GET `path` and follow its redirects one hop at a time.

        Returns the final response, and whether a redirect went through the
        session bootstrap pages. Called with the lock held.
        """
        url = PORTAL_BASE_URL + path
        restarted = False
        for hop in range(MAX_REDIRECTS + 1):
            if hop and urlsplit(url).path.lower() in _BOOTSTRAP_PATHS:
                restarted = True
            response = self._send(url, count)
            if response.status_code not in _REDIRECT_STATUSES:
                if response.status_code != 200:
                    response.close()
                    raise PortalUnavailableError(response.status_code)
                return response, restarted
            location = response.headers.get("Location", "")
            response.close()
            target = urljoin(url, location)
            if _is_system_message(target):
                # Not followed: the reason is in the Location header.
                logger.info(
                    "portal_service_closed", extra={"path": urlsplit(path).path}
                )
                raise PortalServiceClosed(urlsplit(path).path, closed_reason(target))
            url = target
        logger.warning("portal_too_many_redirects", extra={"path": urlsplit(path).path})
        raise PortalUnavailableError()

    def _send(self, url: str, count: Callable[[], None]) -> requests.Response:
        count()
        try:
            response = self._session.get(
                url, allow_redirects=False, timeout=self._timeout
            )
        except requests.RequestException:
            raise PortalUnavailableError() from None
        if response.status_code == 401:
            self._invalid = True
            response.close()
            # The path only: no query string, no account.
            logger.warning("portal_auth_rejected", extra={"path": urlsplit(url).path})
            raise PortalAuthError()
        return response

    def __repr__(self) -> str:
        return f"PortalClient(invalid={self._invalid}, warm={self._warm})"
