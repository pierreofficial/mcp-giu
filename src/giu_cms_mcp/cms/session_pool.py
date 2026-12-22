"""One reused CMS session per user, built from a credential source.

A login costs about 2.3 s, so the pool keeps one `CmsClient` per user and reuses
it, for every connection of that user (one shared session per student, T056).
Session expiry needs no separate login step: the CMS answers an expired session
with an NTLM challenge, and the client answers it once from the NT hash it holds
(docs/engineering/cms-reference.md#authentication).

The credential source is asked on every request. In hosted mode that opens the
caller's own vault entry (T056): it checks the connection is still valid,
records that it was used, and returns that connection's credentials, which the
shared client then logs in with if the session has expired.

A 401 left after the handshake means the credentials were rejected. The first
one refuses the user: the pool reports it to the credential source once (hosted
mode marks every connection of the student invalid), raises `CmsAuthError`, and
sends nothing more for that user, from any connection, so a changed password
can't lock the student's account. `reset` lifts the refusal after the student
reconnects with new credentials.

Every request first passes the per-user rate limiter, then the server-wide
cap of its upstream host (`rate_limiter.py`, T059): a request refused by the
per-user limit uses no global slot.

The pool also keeps one portal session per user (`PortalClient`, T088), next to
the CMS session and built from the same credentials. Portal requests, each
redirect hop and the session's `GET /` bootstrap included, count against the
same per-user rate limit, and each also passes the portal's own global cap.
A portal 401 is handled differently from a CMS 401
(T088 Q2): it is never retried and the vault is **not** invalidated, since the
same hash may still work on the CMS; instead no portal request is sent for that
user until `reset` (they sign in again), and `on_portal_refused` runs once
(hosted mode stops the student's notifications, D18 decision 2.3).

In hosted mode, `login_guard` gives each new client a `LoginGate` (T122): every
NTLM handshake runs under the per-student login lock shared with the notifier,
after reading the student's 401 flags in Postgres, so a password one process saw
refused is never sent again by the other. A login the gate blocks returns the
401 challenge unsent; the pool treats it as a 401 and its hooks run again, which
is harmless since they are idempotent.
"""

import asyncio
import hmac
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import requests

from giu_cms_mcp.cms.client import CmsAuthError, CmsClient, LoginGate
from giu_cms_mcp.cms.rate_limiter import GlobalLimiter, GlobalRateLimiter, RateLimiter
from giu_cms_mcp.config import Secret, load_portal_user_agent
from giu_cms_mcp.portal.client import PortalAuthError, PortalClient, Selection

logger = logging.getLogger(__name__)

LoginGuardFactory = Callable[[str, str], LoginGate]
"""`(user_id, upstream)` to the gate of a new client; upstream is "cms" or "portal"."""


@dataclass(frozen=True)
class CmsCredentials:
    """A user's CMS username and NT hash."""

    username: Secret[str]
    nt_hash: Secret[str]

    def same_as(self, other: "CmsCredentials") -> bool:
        """True if both hold the same username and NT hash (constant time)."""
        same_user = hmac.compare_digest(
            self.username.get_secret_value().encode(),
            other.username.get_secret_value().encode(),
        )
        same_hash = hmac.compare_digest(
            self.nt_hash.get_secret_value().lower().encode(),
            other.nt_hash.get_secret_value().lower().encode(),
        )
        return same_user and same_hash


class ReconnectRequired(Exception):
    """The caller's connection has no usable credentials: the student must reconnect.

    Raised by a credential source before anything is sent to the CMS, for example
    when the connection was revoked or its vault entry is gone (T056).
    """

    def __init__(self) -> None:
        super().__init__("The connection has no usable credentials; reconnect.")


class CredentialSource(Protocol):
    """Where the pool gets a user's CMS credentials.

    Dev mode reads environment variables (T011); hosted mode opens the vault
    entry of the calling connection (T056).
    """

    async def credentials(self, user_id: str) -> CmsCredentials:
        """The CMS credentials of `user_id`, asked for on every request.

        Raises `CmsAuthError` if they are known to be rejected and
        `ReconnectRequired` if there are none; the pool sends nothing then.
        """
        ...

    async def mark_invalid(self, user_id: str) -> None:
        """The CMS rejected the credentials of `user_id` (HTTP 401)."""
        ...


def _default_client(credentials: CmsCredentials) -> CmsClient:
    return CmsClient(credentials.username, credentials.nt_hash)


def _default_portal_client(credentials: CmsCredentials) -> PortalClient:
    return PortalClient(
        credentials.username,
        credentials.nt_hash,
        user_agent=load_portal_user_agent(),
    )


@dataclass
class _Session:
    client: CmsClient
    credentials: CmsCredentials


@dataclass
class _PortalSession:
    client: PortalClient
    credentials: CmsCredentials


class SessionPool:
    """Keeps one `CmsClient` per user and sends each user's requests through it."""

    def __init__(
        self,
        source: CredentialSource,
        *,
        client_factory: Callable[[CmsCredentials], CmsClient] = _default_client,
        portal_client_factory: Callable[
            [CmsCredentials], PortalClient
        ] = _default_portal_client,
        rate_limiter: RateLimiter | None = None,
        global_limiter: GlobalLimiter | None = None,
        portal_global_limiter: GlobalLimiter | None = None,
        on_portal_refused: Callable[[str], Awaitable[object]] | None = None,
        login_guard: LoginGuardFactory | None = None,
    ) -> None:
        self._source = source
        self._on_portal_refused = on_portal_refused
        self._login_guard = login_guard
        self._client_factory = client_factory
        self._portal_client_factory = portal_client_factory
        self._rate_limiter = rate_limiter or RateLimiter()
        self._global_limiter: GlobalLimiter = global_limiter or GlobalRateLimiter(
            upstream="cms"
        )
        self._portal_global_limiter: GlobalLimiter = (
            portal_global_limiter or GlobalRateLimiter(upstream="portal")
        )
        self._sessions: dict[str, _Session] = {}
        self._portal_sessions: dict[str, _PortalSession] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._portal_locks: dict[str, asyncio.Lock] = {}
        self._refused: set[str] = set()
        self._portal_refused: set[str] = set()

    async def session(self, user_id: str) -> CmsClient:
        """The user's CMS session, logged in with the caller's credentials when needed.

        Asks the credential source for the caller's credentials, creates the
        user's client on first use, and otherwise points the shared client at
        those credentials, so the next login after an expiry uses them.

        Raises `CmsAuthError` once the CMS has rejected the user's credentials,
        and whatever the credential source raises; nothing is sent then.
        """
        if user_id in self._refused:
            raise CmsAuthError()
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            if user_id in self._refused:
                raise CmsAuthError()
            credentials = await self._source.credentials(user_id)
            if user_id in self._refused:
                raise CmsAuthError()
            session = self._sessions.get(user_id)
            if session is None:
                client = self._client_factory(credentials)
                if self._login_guard is not None:
                    client.guard_logins(self._login_guard(user_id, "cms"))
                session = _Session(client, credentials)
                self._sessions[user_id] = session
            elif not session.credentials.same_as(credentials):
                await asyncio.to_thread(
                    session.client.use_credentials,
                    credentials.username,
                    credentials.nt_hash,
                )
                session.credentials = credentials
            return session.client

    async def get(
        self,
        user_id: str,
        path: str,
        *,
        allow_redirects: bool = True,
        stream: bool = False,
    ) -> requests.Response:
        """GET `path` on the CMS with the user's session.

        Raises `CmsAuthError` on a 401, and for every later call of the user
        without sending anything until `reset`. Raises `RateLimitedError`
        without sending anything when the user is over the per-user rate limit,
        or when the server-wide CMS cap has no slot within 2 seconds, and
        `NotFound` when the CMS answers with its error page. With `stream`, the
        caller reads the body and closes the response (`CmsClient.get`).
        """
        client = await self.session(user_id)
        await self._acquire_cms(user_id)
        try:
            return await client.aget(
                path, allow_redirects=allow_redirects, stream=stream
            )
        except CmsAuthError:
            await self._refuse(user_id, client)
            raise

    async def post(
        self, user_id: str, path: str, json_body: Mapping[str, object]
    ) -> requests.Response:
        """POST `json_body` as JSON to `path` with the user's session.

        Only the group chat's read PageMethods pass the allow-list (D08). The
        rate limit, 401 handling and errors are those of `get`.
        """
        client = await self.session(user_id)
        await self._acquire_cms(user_id)
        try:
            return await client.apost(path, json_body)
        except CmsAuthError:
            await self._refuse(user_id, client)
            raise

    async def portal_session(self, user_id: str) -> PortalClient:
        """The user's portal session, with the caller's credentials (like `session`).

        Raises `PortalAuthError` once the portal has refused the user (until
        `reset`), `CmsAuthError` once the CMS has rejected the user's credentials,
        and whatever the credential source raises; nothing is sent then.
        """
        self._check_portal_allowed(user_id)
        lock = self._portal_locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            self._check_portal_allowed(user_id)
            credentials = await self._source.credentials(user_id)
            self._check_portal_allowed(user_id)
            session = self._portal_sessions.get(user_id)
            if session is None:
                client = self._portal_client_factory(credentials)
                if self._login_guard is not None:
                    client.guard_logins(self._login_guard(user_id, "portal"))
                session = _PortalSession(client, credentials)
                self._portal_sessions[user_id] = session
            elif not session.credentials.same_as(credentials):
                await asyncio.to_thread(
                    session.client.use_credentials,
                    credentials.username,
                    credentials.nt_hash,
                )
                session.credentials = credentials
            return session.client

    async def portal_get(self, user_id: str, path: str) -> requests.Response:
        """GET `path` on the student portal with the user's portal session.

        A new session first sends `GET /` and follows it to the home page. Each
        request and redirect hop takes one request from the user's rate limit,
        then a slot of the portal's global cap; `RateLimitedError` stops the
        request before it is sent. On a 401 no portal request is sent for the user
        until `reset` (`PortalAuthError`); the vault is not touched. Raises like
        `PortalClient.get` otherwise.
        """
        client = await self.portal_session(user_id)
        try:
            return await client.aget(
                path, on_request=lambda: self._acquire_portal(user_id)
            )
        except PortalAuthError:
            await self._refuse_portal(user_id, client)
            raise

    async def portal_select(
        self, user_id: str, path: str, steps: Sequence[Selection]
    ) -> requests.Response:
        """Choose dropdown values on a portal page, in order (`PortalClient.select_steps`).

        Each step is `(target, value or chooser)`; the first step GETs the page.
        Every GET hop and POST takes one request from the user's rate limit, then
        a slot of the portal's global cap, like `portal_get` (T096 Q4: a
        postback costs at least two). Raises, and stops the user's portal
        requests on a 401, like `portal_get`; raises `PortalSelectionError` or
        `PortalSelectionLocked` before posting a choice the page doesn't offer.
        """
        client = await self.portal_session(user_id)
        try:
            return await client.aselect_steps(
                path, steps, on_request=lambda: self._acquire_portal(user_id)
            )
        except PortalAuthError:
            await self._refuse_portal(user_id, client)
            raise

    async def _acquire_cms(self, user_id: str) -> None:
        self._rate_limiter.acquire(user_id)
        await self._global_limiter.aacquire()

    def _acquire_portal(self, user_id: str) -> None:
        # Called by the portal client before each hop, in its worker thread, so
        # waiting for a global slot here doesn't block the event loop.
        self._rate_limiter.acquire(user_id)
        self._portal_global_limiter.acquire()

    def available_requests(self, user_id: str) -> int:
        """How many CMS requests the user's rate limit allows now (none used up)."""
        return self._rate_limiter.available(user_id)

    async def _refuse(self, user_id: str, client: CmsClient) -> None:
        # Check and set with no await in between: concurrent 401s of one user
        # report it once. A client dropped by `reset` meanwhile belongs to the
        # old credentials: its 401 must not refuse the reconnected user.
        session = self._sessions.get(user_id)
        if user_id in self._refused or session is None or session.client is not client:
            return
        self._refused.add(user_id)
        del self._sessions[user_id]
        try:
            await self._source.mark_invalid(user_id)
        except Exception as exc:  # noqa: BLE001 - the caller still gets CmsAuthError
            # The user stays refused in this process either way.
            logger.error("mark_invalid_failed", extra={"error": type(exc).__name__})
        await asyncio.to_thread(client.close)

    def _check_portal_allowed(self, user_id: str) -> None:
        if user_id in self._refused:
            raise CmsAuthError()
        if user_id in self._portal_refused:
            raise PortalAuthError()

    async def _refuse_portal(self, user_id: str, client: PortalClient) -> None:
        # As in `_refuse`: one refusal per 401, and a client dropped meanwhile
        # by `reset` must not refuse the reconnected user.
        session = self._portal_sessions.get(user_id)
        if session is None or session.client is not client:
            return
        self._portal_refused.add(user_id)
        del self._portal_sessions[user_id]
        # No user ID or account in the log.
        logger.warning("portal_user_refused")
        await asyncio.to_thread(client.close)
        if self._on_portal_refused is not None:
            # Hosted mode stops the student's notifications (D18 decision 2.3).
            try:
                await self._on_portal_refused(user_id)
            except Exception as exc:  # noqa: BLE001 - the refusal already applies
                logger.error(
                    "portal_refused_hook_failed", extra={"error": type(exc).__name__}
                )

    async def reset(self, user_id: str) -> None:
        """Forget the user's sessions and refusals: they reconnected with new
        credentials.

        The next request logs in again with the caller's credentials.
        """
        self._refused.discard(user_id)
        self._portal_refused.discard(user_id)
        session = self._sessions.pop(user_id, None)
        if session is not None:
            await asyncio.to_thread(session.client.close)
        portal = self._portal_sessions.pop(user_id, None)
        if portal is not None:
            await asyncio.to_thread(portal.client.close)

    def close(self) -> None:
        """Close every session. Refused users stay refused."""
        for session in self._sessions.values():
            session.client.close()
        for portal in self._portal_sessions.values():
            portal.client.close()
        self._sessions.clear()
        self._portal_sessions.clear()
        self._locks.clear()
        self._portal_locks.clear()

    def __repr__(self) -> str:
        return f"SessionPool(sessions={len(self._sessions)})"
