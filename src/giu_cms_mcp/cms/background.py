"""CMS requests of course loading, which run after a reply (T163, P05 R10).

A student has one CMS connection. `Traffic` keeps course loading off it while one of
the student's own requests needs it: no background request starts then, and one
already running gets `GIVE_WAY_SECONDS` to finish before it is stopped.

`BackgroundSession` sends a student's background requests, one at a time, over the
session the pool already holds. It never asks the credential source, so no vault key
is needed or kept for it. When the CMS ends the session, loading stops
(`CmsSessionEnded`): a request may log in again only as the first one after the
student's call, or after the loader itself dropped the connection by refusing a file
unread, `MAX_LOGINS` times in one run.
"""

import asyncio
import contextlib
import threading
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

import requests

from giu_cms_mcp.cms.client import CmsClient, CmsSessionEnded

if TYPE_CHECKING:
    from giu_cms_mcp.cms.session_pool import Allowance, SessionPool

GIVE_WAY_SECONDS = 3.0
"""How long a student's request waits for a background one to finish by itself.
Stopping it drops the connection, and a new login costs about 2.3 s."""
STOPPED_SECONDS = 1.0
"""How long a student's request waits for a stopped background one to end."""
MAX_BACKGROUND_REQUESTS = 4
"""Background requests running at once in this process, for all students together."""
MAX_LOGINS = 3
"""Logins one run of the course loader may need at most."""
MIN_POLL_SECONDS = 0.05


class StudentWaiting(Exception):
    """The student's own CMS request needed the connection; try again after it."""


class NoTimeLeft(Exception):
    """The background request couldn't start before the loading's time was up."""


class CmsTurn(Protocol):
    """One request on the student's CMS connection, until its body is read."""

    async def get(
        self,
        path: str,
        *,
        allow_redirects: bool = True,
        stream: bool = False,
        allowance: "Allowance | None" = None,
    ) -> requests.Response: ...

    async def run[**P, T](
        self, function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
    ) -> T:
        """Run the blocking `function`, which reads the response, in a thread."""
        ...


@dataclass
class Traffic:
    """Who uses one student's CMS connection now."""

    own: int = 0
    """The student's own requests, running or waiting for a background one."""
    clear: asyncio.Event = field(default_factory=asyncio.Event)
    """Set while `own` is 0."""
    background: "BackgroundTurn | None" = None

    def __post_init__(self) -> None:
        self.clear.set()

    @contextlib.asynccontextmanager
    async def own_request(self) -> AsyncIterator[None]:
        """A student's own request: goes before every background one."""
        self.own += 1
        self.clear.clear()
        try:
            if self.background is not None:
                await self.background.give_way()
            yield
        finally:
            self.own -= 1
            if self.own == 0:
                self.clear.set()


class BackgroundTurn:
    """A running background request (`CmsTurn`)."""

    def __init__(self, client: CmsClient, *, login: bool) -> None:
        self._client = client
        self._login = login
        self._response: requests.Response | None = None
        self._stopped = threading.Event()
        self.done = asyncio.Event()

    async def get(
        self,
        path: str,
        *,
        allow_redirects: bool = True,
        stream: bool = False,
        allowance: "Allowance | None" = None,
    ) -> requests.Response:
        if allowance is not None:
            allowance.used = True

        def send() -> requests.Response:
            response = self._client.get(
                path, allow_redirects=allow_redirects, stream=stream, login=self._login
            )
            self._response = response
            if self._stopped.is_set():
                response.close()
            return response

        return await self.run(send)

    async def run[**P, T](
        self, function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
    ) -> T:
        try:
            result = await in_daemon_thread(lambda: function(*args, **kwargs))
        except Exception:
            if self._stopped.is_set():
                raise StudentWaiting() from None
            raise
        # A response closed while it was read can end like a complete one.
        if self._stopped.is_set():
            raise StudentWaiting()
        return result

    async def give_way(self) -> None:
        """Wait for this request to finish; stop it when that takes too long."""
        try:
            await asyncio.wait_for(self.done.wait(), GIVE_WAY_SECONDS)
        except TimeoutError:
            self.stop()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.done.wait(), STOPPED_SECONDS)

    def stop(self) -> None:
        """End the reading of the response, without waiting for it. Closing the response
        here would block the event loop until the CMS sends something; the thread that
        reads it closes it."""
        self._stopped.set()
        if self._response is not None:
            # Read to its end meanwhile, or the CMS closed the connection.
            with contextlib.suppress(ValueError, RuntimeError, OSError):
                self._response.raw.shutdown()


class BackgroundSession:
    """One student's background requests, for one run of the course loader."""

    def __init__(self, pool: "SessionPool", user_id: str) -> None:
        self._pool = pool
        self._user_id = user_id
        self._logins_left = MAX_LOGINS
        self._may_login = True
        self.seconds_left: Callable[[], float] = lambda: 0.0
        """How long new requests may still start; set by the course loader."""

    @contextlib.asynccontextmanager
    async def turn(self) -> AsyncIterator[CmsTurn]:
        """The student's connection for one request, once it is free, fewer than
        `MAX_BACKGROUND_REQUESTS` run, and the CMS cap has a slot students don't need.

        Raises `StudentWaiting` when the student's own request comes first,
        `NoTimeLeft`, `CmsSessionEnded` when the pool holds no session, and what the
        shared rate budget raises.
        """
        traffic = self._pool.traffic(self._user_id)
        async with self._pool.background_slots:
            await self._wait_for_slot(traffic)
            client = self._pool.open_client(self._user_id)
            login = self._may_login and self._logins_left > 0
            self._logins_left -= login
            self._may_login = False
            turn = BackgroundTurn(client, login=login)
            traffic.background = turn
            try:
                yield turn
            except asyncio.CancelledError:
                turn.stop()
                raise
            except (CmsSessionEnded, StudentWaiting, requests.RequestException):
                raise
            except Exception:
                # The response was refused unread, which drops the connection.
                self._may_login = True
                raise
            finally:
                traffic.background = None
                turn.done.set()

    async def _wait_for_slot(self, traffic: Traffic) -> None:
        # One student at a time asks for a slot, in order: many loadings polling the
        # shared budget at once would only load the database.
        async with self._pool.spare_slot_lock:
            while True:
                if traffic.own:
                    raise StudentWaiting()
                left = self.seconds_left()
                if left <= 0:
                    raise NoTimeLeft()
                retry = await self._pool.try_spare_slot()
                if retry is None:
                    break
                await asyncio.sleep(min(max(retry, MIN_POLL_SECONDS), left))
        if traffic.own:
            raise StudentWaiting()


async def in_daemon_thread[T](function: Callable[[], T]) -> T:
    """Run `function` in its own daemon thread.

    Not in the default executor: that one serves everyone's database calls, and a
    stopping process waits for its threads.
    """
    loop = asyncio.get_running_loop()
    result: asyncio.Future[T] = loop.create_future()

    def finish(value: T | None, error: BaseException | None) -> None:
        if result.done():
            return
        if error is not None:
            result.set_exception(error)
        else:
            result.set_result(value)  # type: ignore[arg-type]

    def work() -> None:
        value: T | None = None
        error: BaseException | None = None
        try:
            value = function()
        except BaseException as exc:  # noqa: BLE001 - raised in the event loop
            error = exc
        # The loop is gone when the server stopped meanwhile.
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(finish, value, error)

    threading.Thread(target=work, name="course-loading", daemon=True).start()
    return await result
