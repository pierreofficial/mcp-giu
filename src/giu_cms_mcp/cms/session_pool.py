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
per-user limit uses no global slot. In a tool call a request over the per-user
limit waits for its allowance (T143): a CMS request on the event loop, a portal
request in its worker thread. After a wait the student's session is looked up
again, since they may have disconnected or signed in again meanwhile.

One portal request of a student runs at a time, in the pool's own threads, never in
the default executor that serves everyone's database calls: a student whose requests
wait holds one of those threads and slows nobody else. The student's other portal
requests queue on the event loop. The time they queue while the student's allowance
is used up counts against their own wait budgets; the time a slow portal takes
doesn't.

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

Course loading (T163) sends its requests through `background`, over the session kept
here; `background.py` has its rules. Its file downloads have their own per-user
allowance (`loading_allowance`), and take only server-wide slots students don't need.
"""

import asyncio
import contextlib
import contextvars
import hmac
import logging
import threading
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Protocol

import requests

from giu_cms_mcp.cms.background import (
    MAX_BACKGROUND_REQUESTS,
    BackgroundSession,
    CmsTurn,
    Traffic,
)
from giu_cms_mcp.cms.client import (
    CmsAuthError,
    CmsClient,
    CmsSessionEnded,
    LoginGate,
)
from giu_cms_mcp.cms.rate_limiter import (
    POLL_SECONDS,
    GlobalLimiter,
    GlobalRateLimiter,
    RateLimitedError,
    RateLimiter,
    WaitBudget,
    WaitStopped,
    current_wait_budget,
)
from giu_cms_mcp.config import Secret, load_portal_user_agent
from giu_cms_mcp.portal.client import (
    PortalAuthError,
    PortalClient,
    PortalUnavailableError,
    Selection,
)

logger = logging.getLogger(__name__)

LoginGuardFactory = Callable[[str, str], LoginGate]
"""`(user_id, upstream)` to the gate of a new client; upstream is "cms" or "portal"."""

LOADING_FILES_PER_MINUTE = 40
"""Files course loading and `sync` may download for one student in any 60 seconds,
all of them in a row (T163). Next to the student's 30 requests a minute; both stay
under the server-wide cap."""

PORTAL_THREADS = 64
"""Students whose portal requests can run or wait at the same time."""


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


@dataclass
class _PortalGate:
    """Lets one portal request of a student run at a time."""

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    stop: threading.Event | None = None
    """Stops the running request before its next hop, also while it waits."""


@dataclass
class Allowance:
    """One CMS request already taken from the student's rate limit."""

    used: bool = False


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
        loading_limiter: RateLimiter | None = None,
    ) -> None:
        self._source = source
        self._on_portal_refused = on_portal_refused
        self._login_guard = login_guard
        self._client_factory = client_factory
        self._portal_client_factory = portal_client_factory
        self._rate_limiter = rate_limiter or RateLimiter()
        self._loading_limiter = loading_limiter or RateLimiter(
            per_minute=LOADING_FILES_PER_MINUTE, burst=LOADING_FILES_PER_MINUTE
        )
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
        self._portal_gates: dict[str, _PortalGate] = {}
        self._portal_threads: ThreadPoolExecutor | None = None
        self._refused: set[str] = set()
        self._portal_refused: set[str] = set()
        self._traffic: dict[str, Traffic] = {}
        self.background_slots = asyncio.Semaphore(MAX_BACKGROUND_REQUESTS)
        self.spare_slot_lock = asyncio.Lock()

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
        allowance: Allowance | None = None,
    ) -> requests.Response:
        """GET `path` on the CMS with the user's session.

        Raises `CmsAuthError` on a 401, and for every later call of the user
        without sending anything until `reset`. A request over the per-user rate
        limit waits as long as the tool call's budget allows; `RateLimitedError`
        is raised, without sending anything, when that isn't enough or when the
        server-wide CMS cap has no slot in time (`WaitBudget.cap_wait` in a tool
        call, else 2 seconds). Raises `NotFound` when
        the CMS answers with its error page. With `stream`, the caller reads the
        body and closes the response (`CmsClient.get`). `allowance` is a request
        taken before with `allowance()`.
        """
        client = await self._cms_client(user_id, allowance)
        async with self.traffic(user_id).own_request():
            client = await self._take_slot(user_id, client)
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
        client = await self._cms_client(user_id, None)
        async with self.traffic(user_id).own_request():
            client = await self._take_slot(user_id, client)
            try:
                return await client.apost(path, json_body)
            except CmsAuthError:
                await self._refuse(user_id, client)
                raise

    @contextlib.asynccontextmanager
    async def allowance(self, user_id: str) -> AsyncIterator[Allowance]:
        """Take one CMS request from the user's rate limit for a `get` in the block.

        For a caller that must not wait later, while it holds a lock or a database
        connection. Waits and raises like `get`; a request that wasn't used is
        given back.
        """
        if self._rate_limiter.seconds_until(user_id) > 0:
            # Don't make the student wait for a request that can't be sent anyway.
            await self.session(user_id)
        await self._rate_limiter.wait(user_id, current_wait_budget())
        allowance = Allowance()
        try:
            yield allowance
        finally:
            if not allowance.used:
                self._rate_limiter.give_back(user_id)

    @contextlib.asynccontextmanager
    async def loading_allowance(self, user_id: str) -> AsyncIterator[Allowance]:
        """`allowance` from the student's allowance for loading whole courses
        (`LOADING_FILES_PER_MINUTE`); never waits, `RateLimitedError` when used up."""
        self._loading_limiter.acquire(user_id)
        allowance = Allowance()
        try:
            yield allowance
        finally:
            if not allowance.used:
                self._loading_limiter.give_back(user_id)

    @contextlib.asynccontextmanager
    async def turn(self, user_id: str) -> AsyncIterator[CmsTurn]:
        """The student's CMS connection for one of their own requests, until the
        block has read its body: no background request runs meanwhile."""
        async with self.traffic(user_id).own_request():
            yield _OwnTurn(self, user_id)

    # Course loading (T163)

    def traffic(self, user_id: str) -> Traffic:
        """Who uses the student's CMS connection now."""
        return self._traffic.setdefault(user_id, Traffic())

    def background(self, user_id: str) -> BackgroundSession:
        """The student's session for one run of the course loader."""
        return BackgroundSession(self, user_id)

    def has_session(self, user_id: str) -> bool:
        """Whether this process holds a CMS session of the student."""
        return user_id in self._sessions

    def open_client(self, user_id: str) -> CmsClient:
        """The client the pool already holds for the student, without asking the
        credential source. Raises `CmsSessionEnded` when there is none."""
        session = self._sessions.get(user_id)
        if session is None or user_id in self._refused:
            raise CmsSessionEnded()
        return session.client

    def take_request(self, user_id: str) -> None:
        """Take one request from the student's rate limit for a background page
        read. Raises `RateLimitedError` instead of waiting."""
        self._rate_limiter.acquire(user_id)

    async def try_spare_slot(self) -> float | None:
        """Take a slot of the server-wide CMS cap that students don't need now: None
        if one was taken, else how many seconds until it is worth trying again."""
        return await self._global_limiter.atry_spare()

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
        waiting for it like `get`, then a slot of the portal's global cap;
        `RateLimitedError` stops the request before it is sent. On a 401 no portal
        request is sent for the user until `reset` (`PortalAuthError`); the vault is
        not touched. Raises like `PortalClient.get` otherwise.
        """
        return await self._portal_call(
            user_id,
            lambda client: 1,
            lambda client, count: client.get(path, on_request=count),
        )

    async def portal_select(
        self, user_id: str, path: str, steps: Sequence[Selection]
    ) -> requests.Response:
        """Choose dropdown values on a portal page, in order (`PortalClient.select_steps`).

        Each step is `(target, value or chooser)`; the first step GETs the page,
        unless this session read it less than a minute ago and the page may be
        reused (T143, `REUSABLE_PAGES`). Every GET hop and POST takes one request
        from the user's rate limit, then a slot of the portal's global cap, like
        `portal_get` (T096 Q4). Raises, and stops the user's portal
        requests on a 401, like `portal_get`; raises `PortalSelectionError` or
        `PortalSelectionLocked` before posting a choice the page doesn't offer.
        """
        return await self._portal_call(
            user_id,
            lambda client: client.least_requests(path, steps),
            lambda client, count: client.select_steps(
                path, steps, on_request=count, reuse=True
            ),
        )

    async def _cms_client(self, user_id: str, allowance: Allowance | None) -> CmsClient:
        """The user's CMS session, once a request may be sent with it."""
        client = await self.session(user_id)
        if allowance is not None and not allowance.used:
            allowance.used = True
        elif await self._rate_limiter.wait(user_id, current_wait_budget()):
            try:
                client = await self.session(user_id)
            except BaseException:
                self._rate_limiter.give_back(user_id)
                raise
        return client

    async def _take_slot(self, user_id: str, client: CmsClient) -> CmsClient:
        """Take a slot of the server-wide CMS cap for `client`'s next request, and
        return the session to send it with."""
        budget = current_wait_budget()
        if await self._global_limiter.aacquire(
            max_wait=None if budget is None else budget.cap_wait()
        ):
            # The student may have disconnected or signed in again meanwhile.
            return await self.session(user_id)
        return client

    async def _portal_call(
        self,
        user_id: str,
        least: Callable[[PortalClient], int],
        call: Callable[[PortalClient, Callable[[], None]], requests.Response],
    ) -> requests.Response:
        """Run `call` with the user's portal client in a worker thread, after the
        user's earlier portal requests. `least` is how many requests it costs at
        least: one that can't afford them in time is refused before the first."""
        self._check_portal_allowed(user_id)
        gate = self._portal_gates.setdefault(user_id, _PortalGate())
        budget = current_wait_budget()
        await self._enter_gate(user_id, gate, budget)
        running: Future[requests.Response] | None = None
        try:
            while True:
                client = await self.portal_session(user_id)
                if budget is not None:
                    self._rate_limiter.check(user_id, budget, least(client))
                gate.stop = stop = threading.Event()
                if self._portal_gates.get(user_id) is not gate:
                    # The pool was closed: the server is stopping.
                    raise PortalUnavailableError()
                running = self._start_portal_call(user_id, budget, stop, client, call)
                try:
                    return await asyncio.wrap_future(running)
                except WaitStopped:
                    # `reset` dropped this session: go on with the caller's new
                    # credentials, or raise what the credential source says.
                    if self._portal_gates.get(user_id) is not gate:
                        raise PortalUnavailableError() from None
                except PortalAuthError:
                    await self._refuse_portal(user_id, client)
                    raise
                except asyncio.CancelledError:
                    # Cancelling the task doesn't stop the thread.
                    stop.set()
                    raise
        finally:
            gate.stop = None
            if running is None or running.done():
                gate.lock.release()
            else:
                loop = asyncio.get_running_loop()
                running.add_done_callback(
                    lambda _: _call_in_loop(loop, gate.lock.release)
                )

    async def _enter_gate(
        self, user_id: str, gate: _PortalGate, budget: WaitBudget | None
    ) -> None:
        """Wait for the user's earlier portal requests to finish.

        Raises `RateLimitedError` when they waited for the allowance longer than
        `budget` has left, or at all when there is none.
        """
        limiter = self._rate_limiter
        limiter.check(user_id, budget)
        entering = asyncio.ensure_future(gate.lock.acquire())
        with limiter.queued(user_id, budget):
            try:
                while not (await asyncio.wait({entering}, timeout=POLL_SECONDS))[0]:
                    if limiter.out_of_time(user_id, budget):
                        raise RateLimitedError(limiter.seconds_until(user_id))
            except BaseException:
                if entering.done() and not entering.cancelled():
                    gate.lock.release()
                else:
                    entering.cancel()
                raise

    def _start_portal_call(
        self,
        user_id: str,
        budget: WaitBudget | None,
        stop: threading.Event,
        client: PortalClient,
        call: Callable[[PortalClient, Callable[[], None]], requests.Response],
    ) -> Future[requests.Response]:
        def acquire() -> None:
            # Called by the portal client before each hop, in its worker thread, so
            # waiting here doesn't block the event loop.
            self._rate_limiter.wait_in_thread(user_id, budget, stop)
            self._portal_global_limiter.acquire()
            if stop.is_set():
                self._rate_limiter.give_back(user_id)
                raise WaitStopped()

        if self._portal_threads is None:
            self._portal_threads = ThreadPoolExecutor(
                PORTAL_THREADS, thread_name_prefix="portal"
            )
        context = contextvars.copy_context()
        return self._portal_threads.submit(context.run, call, client, acquire)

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
            # A request waiting for the allowance holds the client until it stops.
            self._stop_portal_call(user_id)
            await asyncio.to_thread(portal.client.close)

    def _stop_portal_call(self, user_id: str) -> None:
        gate = self._portal_gates.get(user_id)
        if gate is not None and gate.stop is not None:
            gate.stop.set()

    def close(self) -> None:
        """Close every session. Refused users stay refused."""
        loading = set()
        for user_id, traffic in self._traffic.items():
            if traffic.background is not None:
                traffic.background.stop()
                loading.add(user_id)
        # Forgotten before they are stopped: that is how a stopped request tells this
        # from a `reset`, and `close` can run beside the event loop.
        gates = list(self._portal_gates.values())
        self._portal_gates.clear()
        for gate in gates:
            if gate.stop is not None:
                gate.stop.set()
        if self._portal_threads is not None:
            self._portal_threads.shutdown(wait=False, cancel_futures=True)
            self._portal_threads = None
        for user_id, session in self._sessions.items():
            # A background request must not hold up the shutdown.
            session.client.close(wait=user_id not in loading)
        for portal in self._portal_sessions.values():
            portal.client.close()
        self._sessions.clear()
        self._portal_sessions.clear()
        self._locks.clear()
        self._portal_locks.clear()

    def __repr__(self) -> str:
        return f"SessionPool(sessions={len(self._sessions)})"


class _OwnTurn:
    """A student's own request (`CmsTurn`)."""

    def __init__(self, pool: SessionPool, user_id: str) -> None:
        self._pool = pool
        self._user_id = user_id

    async def get(
        self,
        path: str,
        *,
        allow_redirects: bool = True,
        stream: bool = False,
        allowance: Allowance | None = None,
    ) -> requests.Response:
        return await self._pool.get(
            self._user_id,
            path,
            allow_redirects=allow_redirects,
            stream=stream,
            allowance=allowance,
        )

    async def run[**P, T](
        self, function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
    ) -> T:
        return await asyncio.to_thread(function, *args, **kwargs)


def _call_in_loop(loop: asyncio.AbstractEventLoop, call: Callable[[], None]) -> None:
    # The loop can be gone when the server stops while a request finishes.
    with contextlib.suppress(RuntimeError):
        loop.call_soon_threadsafe(call)
