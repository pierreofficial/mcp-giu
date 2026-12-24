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

Dropdown postbacks (T096, D16 option C): `select` reads the page with a GET,
then posts back exactly one allowed dropdown choice with the page's own state
fields. `select_steps` does the chained dropdowns of one page (for example the
season, then the course on `CheckGradePreviousSemester_m.aspx`) under one lock,
so no other request of the session comes in between. A redirect after a POST is
never followed.

Page reuse (T143): with `reuse`, a choice on one of the `REUSABLE_PAGES` is posted
from the page this session read with GET at most a minute ago, so several courses
cost one GET. Every choice starts from that GET, never from another choice's answer.
The answer counts only if it marks the value that was posted as the chosen one;
otherwise, or when the portal refuses the POST, the page is read again, and this
session doesn't reuse that page any more. A new session or new credentials forget
the pages.
"""

import asyncio
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import parse_qs, urljoin, urlsplit

import requests
from requests.adapters import BaseAdapter, HTTPAdapter

from giu_cms_mcp.cms.client import (
    DEFAULT_TIMEOUT_SECONDS,
    GuardedNtlmAuth,
    LoginGate,
    _ntlm_auth,
    login_blocked,
)
from giu_cms_mcp.cms.kill_switch import KillSwitch, current_kill_switch
from giu_cms_mcp.config import DEFAULT_PORTAL_USER_AGENT, Secret
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.portal.allow_list import (
    PORTAL_HOST,
    PostbackGrant,
    check_request,
    normalize_path,
    postback_rule,
    refuse,
)
from giu_cms_mcp.portal.forms import (
    POSTBACK_PAGE,
    Option,
    PostbackForm,
    read_postback_form,
    shows_choice,
)
from giu_cms_mcp.portal.kill_switch import (
    PortalKillSwitch,
    current_portal_kill_switch,
)

logger = logging.getLogger(__name__)

PORTAL_BASE_URL = f"https://{PORTAL_HOST}"
BOOTSTRAP_PATH = "/"
HOME_PATH = "/GIUb/EXTStudent/Home.aspx"
SYSTEM_MESSAGE_PATH = "/WWW/SystemMessage.aspx"
TRANSCRIPT_PATH = "/GIUb/EXTStudent/Transcript_m.aspx"
MAX_REDIRECTS = 5
MAX_REASON_LENGTH = 200
PAGE_REUSE_SECONDS = 60.0

REUSABLE_PAGES = frozenset(
    {
        "/giub/extstudent/checkgrade_m.aspx",
        "/giub/extstudent/classattendance_viewstudentattendance_b.aspx",
    }
)
"""Pages whose GET may serve several choices, normalised (`normalize_path`).

Not the transcript, whose page with an enabled dropdown was never seen, nor the
previous semester, whose course list depends on the season posted before it.
"""

# Picks the value to post from a dropdown's options, or None if none fits.
type Chooser = Callable[[Sequence[Option]], str | None]
# One dropdown choice: the dropdown's name (`__EVENTTARGET`) and a value or a chooser.
type Selection = tuple[str, str | Chooser]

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


class PortalSelectionError(Exception):
    """The value to select is not one of the dropdown's options on the page read.

    Raised before anything is posted. `options` are the dropdown's options on
    that page, so a tool can say what the student may choose from.
    """

    code = "not_found"

    def __init__(self, path: str, target: str, options: Sequence[Option]) -> None:
        self.path = path
        self.target = target
        self.options = tuple(options)
        super().__init__("That choice is not offered on the portal page.")


class PortalSelectionLocked(Exception):
    """The dropdown is disabled on the page: the portal has locked the choice.

    Nothing is posted (a browser doesn't submit a disabled dropdown). The
    transcript's year dropdown is locked until the student has done the
    pending staff evaluations.
    """

    code = "selection_locked"

    def __init__(self, path: str) -> None:
        self.path = path
        if urlsplit(path).path.lower() == TRANSCRIPT_PATH.lower():
            message = (
                "The transcript is locked on the portal until the pending staff "
                "evaluations are done."
            )
        else:
            message = "The portal has locked this choice for now."
        super().__init__(message)


@dataclass(frozen=True)
class _Postback:
    """The last postback's page: where a chained dropdown takes its form from."""

    page: str
    target: str
    html: str


@dataclass(frozen=True)
class _KeptPage:
    """The form of a page read with GET, for the next choices on it."""

    form: PostbackForm
    read_at: float


class _KeptPageRefused(Exception):
    """The portal didn't answer a choice posted from a kept page as asked."""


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

    `postback` is the grant for the dropdown postback being sent. The client
    sets it, holding its lock, only for that POST, so the NTLM legs that resend
    the body pass the same check; it is None for every other request.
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
        self.postback: PostbackGrant | None = None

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
            method,
            request.url or "",
            body=request.body,
            headers=request.headers,
            postback=self.postback,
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
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._timeout = timeout
        self._clock = clock
        self._kept_pages: dict[str, _KeptPage] = {}
        self._never_kept: set[str] = set()
        self._lock = threading.Lock()
        self._invalid = False
        self._gate: LoginGate | None = None
        self._warm = False
        self._last_postback: _Postback | None = None
        self._session = requests.Session()
        self._session.trust_env = False
        self._session.auth = _ntlm_auth(username, nt_hash)
        self._session.headers["User-Agent"] = user_agent
        self._adapter = PortalAdapter(
            transport or HTTPAdapter(),
            kill_switch=kill_switch,
            portal_kill_switch=portal_kill_switch,
        )
        self._session.mount("https://", self._adapter)
        self._session.mount("http://", self._adapter)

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
        with self._lock:
            self._session.auth = _ntlm_auth(username, nt_hash, self._gate)
            self._kept_pages.clear()

    def guard_logins(self, gate: LoginGate) -> None:
        """Run every NTLM handshake of this client through `gate` (T122), including
        those with credentials given later to `use_credentials`."""
        with self._lock:
            self._gate = gate
            auth = self._session.auth
            assert isinstance(auth, GuardedNtlmAuth)
            auth.gate = gate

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
            return self._get(path, count)

    def select(
        self,
        path: str,
        target: str,
        value: str | Chooser,
        *,
        on_request: Callable[[], None] | None = None,
    ) -> requests.Response:
        """Choose `value` in the dropdown `target` of the page at `path` (T096).

        For a first-step dropdown, GETs the page first in this session, then
        posts back its `__VIEWSTATE`, `__VIEWSTATEGENERATOR`,
        `__EVENTVALIDATION`, `__EVENTTARGET`=`target`, an empty
        `__EVENTARGUMENT` and `target`=`value`: nothing else. A chained
        dropdown takes the form from the previous postback of this session,
        which must be the step before it on the same page; prefer
        `select_steps`, which can't be interleaved. Returns the portal's answer
        to the POST (HTTP 200); costs one request per GET hop and one for the
        POST.

        `value` is an option value, or a chooser called with the dropdown's
        options that returns one (or None). Raises `PortalSelectionError` when
        the value isn't offered, and `PortalSelectionLocked` when the dropdown is
        disabled; nothing is posted then. Raises `BlockedPortalRequestError` for
        a pair that is not allowed or a chained step without the step before it,
        and otherwise like `get`.
        """
        return self.select_steps(path, [(target, value)], on_request=on_request)

    def select_steps(
        self,
        path: str,
        steps: Sequence[Selection],
        *,
        on_request: Callable[[], None] | None = None,
        reuse: bool = False,
    ) -> requests.Response:
        """`select` each step in order on one page, holding the session meanwhile.

        For chained dropdowns: `[(season_target, season), (course_target,
        course)]` costs the GET and one POST per step. Returns the last answer.
        With `reuse`, a page this session read less than a minute ago saves the
        GET (see the module docstring).
        """
        if not path.startswith("/"):
            raise ValueError("path must start with '/'")
        if not steps:
            raise ValueError("no dropdown to select")
        count = on_request or (lambda: None)
        with self._lock:
            if self._invalid:
                raise PortalAuthError()
            response: requests.Response | None = None
            for target, value in steps:
                response = self._select(path, target, value, count, reuse)
            assert response is not None
            return response

    def least_requests(self, path: str, steps: Sequence[Selection]) -> int:
        """What `select_steps(path, steps, reuse=True)` costs now if all goes well,
        without the session's bootstrap.

        Doesn't take the lock, which a request in progress holds: the event loop
        calls this. A page that changes meanwhile only makes it an estimate.
        """
        page = normalize_path(urlsplit(path).path) or ""
        return len(steps) + (0 if self._kept_form(page) is not None else 1)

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

    async def aselect(
        self,
        path: str,
        target: str,
        value: str | Chooser,
        *,
        on_request: Callable[[], None] | None = None,
    ) -> requests.Response:
        """`select` in a worker thread, so the event loop isn't blocked."""
        return await asyncio.to_thread(
            self.select, path, target, value, on_request=on_request
        )

    async def aselect_steps(
        self,
        path: str,
        steps: Sequence[Selection],
        *,
        on_request: Callable[[], None] | None = None,
    ) -> requests.Response:
        """`select_steps` in a worker thread, so the event loop isn't blocked."""
        return await asyncio.to_thread(
            self.select_steps, path, steps, on_request=on_request
        )

    def close(self) -> None:
        """Close the session; waits for a request in progress to finish."""
        with self._lock:
            self._session.close()

    def _bootstrap(self, count: Callable[[], None]) -> None:
        self._last_postback = None
        self._kept_pages.clear()
        response, _ = self._follow(BOOTSTRAP_PATH, count)
        response.close()
        self._warm = True

    def _get(self, path: str, count: Callable[[], None]) -> requests.Response:
        """`get` with the lock held."""
        self._last_postback = None
        if not self._warm:
            self._bootstrap(count)
        response, restarted = self._follow(path, count)
        if restarted:
            self._kept_pages.clear()
        if restarted and urlsplit(path).path.lower() not in _START_PATHS:
            # The portal sent the request back to the start: the session
            # expired, and the redirects just started a new one. Ask once
            # more; never more than once.
            response.close()
            logger.info("portal_session_restarted", extra={"path": urlsplit(path).path})
            response, _ = self._follow(path, count)
        return response

    def _select(
        self,
        path: str,
        target: str,
        value: str | Chooser,
        count: Callable[[], None],
        reuse: bool,
    ) -> requests.Response:
        """One dropdown postback, with the lock held."""
        page = urlsplit(path).path
        key = normalize_path(page) or ""
        rule = postback_rule(page, target)
        if rule is None or urlsplit(path).query:
            self._last_postback = None
            raise refuse("POST", page)
        if rule.after is not None:
            last = self._last_postback
            self._last_postback = None
            if last is None or last.page != key or last.target != rule.after:
                raise refuse("POST", page)
            form = read_postback_form(page, last.html, after=rule.after)
            return self._choose(page, target, value, form, count)

        kept = self._kept_form(key) if reuse else None
        if kept is not None:
            try:
                return self._choose_from_kept(page, target, value, kept, count)
            except _KeptPageRefused:
                self._kept_pages.pop(key, None)
                self._never_kept.add(key)
                # The path only, as for every portal request.
                logger.info("portal_page_reuse_refused", extra={"path": page})
        response = self._get(page, count)
        html = response.text
        response.close()
        form = read_postback_form(page, html, after=None)
        self._kept_pages.pop(key, None)
        if (
            reuse
            and key in REUSABLE_PAGES
            and key not in self._never_kept
            and target not in form.locked
        ):
            self._kept_pages[key] = _KeptPage(form, self._clock())
        return self._choose(page, target, value, form, count)

    def _kept_form(self, page: str) -> PostbackForm | None:
        """The form of `page` (normalised) if this session read it recently enough."""
        kept = self._kept_pages.get(page)
        if kept is None or self._clock() - kept.read_at >= PAGE_REUSE_SECONDS:
            return None
        return kept.form

    def _choose_from_kept(
        self,
        page: str,
        target: str,
        value: str | Chooser,
        form: PostbackForm,
        count: Callable[[], None],
    ) -> requests.Response:
        """`_choose` on a page read before; `_KeptPageRefused` if it must be read again.

        No answer at all or a 401 is raised as it is: asking again wouldn't help.
        """
        posted: list[str] = []

        def choose(options: Sequence[Option]) -> str | None:
            chosen = value(options) if callable(value) else value
            posted.append(chosen or "")
            return chosen

        try:
            response = self._choose(page, target, choose, form, count)
        except PortalServiceClosed:
            raise _KeptPageRefused() from None
        except PortalUnavailableError as error:
            if error.status is None:
                self._kept_pages.pop(normalize_path(page) or "", None)
                raise
            raise _KeptPageRefused() from None
        if not shows_choice(response.text, target, posted[-1]):
            response.close()
            raise _KeptPageRefused()
        return response

    def _choose(
        self,
        page: str,
        target: str,
        value: str | Chooser,
        form: PostbackForm,
        count: Callable[[], None],
    ) -> requests.Response:
        """Post one choice from `form`, or raise before posting if it isn't offered."""
        self._last_postback = None
        if target in form.locked:
            raise PortalSelectionLocked(page)
        options = form.dropdowns.get(target)
        if options is None:
            raise LayoutChanged(POSTBACK_PAGE)
        chosen = value(options) if callable(value) else value
        if chosen is None or chosen not in form.grant.options.get(target, ()):
            raise PortalSelectionError(page, target, options)
        body = {
            "__EVENTTARGET": target,
            "__EVENTARGUMENT": "",
            **form.grant.state,
            target: chosen,
        }
        response = self._post(page, body, form.grant, count)
        self._last_postback = _Postback(
            normalize_path(page) or "", target, response.text
        )
        return response

    def _post(
        self,
        path: str,
        body: Mapping[str, str],
        grant: PostbackGrant,
        count: Callable[[], None],
    ) -> requests.Response:
        """POST one postback. A redirect is never followed. Called with the lock held."""
        url = PORTAL_BASE_URL + path
        count()
        self._adapter.postback = grant
        try:
            response = self._session.post(
                url, data=dict(body), allow_redirects=False, timeout=self._timeout
            )
        except requests.RequestException:
            raise PortalUnavailableError() from None
        finally:
            self._adapter.postback = None
        if response.status_code == 401:
            self._invalid = True
            response.close()
            _log_refused(path, response)
            raise PortalAuthError()
        if response.status_code in _REDIRECT_STATUSES:
            target = urljoin(url, response.headers.get("Location", ""))
            response.close()
            if _is_system_message(target):
                logger.info("portal_service_closed", extra={"path": path})
                raise PortalServiceClosed(path, closed_reason(target))
            if urlsplit(target).path.lower() in _BOOTSTRAP_PATHS:
                # The session expired: the next request starts a new one.
                self._warm = False
                self._kept_pages.clear()
            logger.warning("portal_postback_redirected", extra={"path": path})
            raise PortalUnavailableError(response.status_code)
        if response.status_code != 200:
            response.close()
            raise PortalUnavailableError(response.status_code)
        return response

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
            _log_refused(urlsplit(url).path, response)
            raise PortalAuthError()
        return response

    def __repr__(self) -> str:
        return f"PortalClient(invalid={self._invalid}, warm={self._warm})"


def _log_refused(path: str, response: requests.Response) -> None:
    if login_blocked(response):
        # The password already stopped working: nothing was sent (T122).
        logger.info("portal_login_blocked", extra={"path": path})
    else:
        # The path only: no query string, no account.
        logger.warning("portal_auth_rejected", extra={"path": path})
