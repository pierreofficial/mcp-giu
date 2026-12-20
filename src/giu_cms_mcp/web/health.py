"""The health endpoint at `/healthz` (T063): is the web process up and Postgres reachable?

For monitoring and the platform's probes (docs/engineering/operations.md#monitoring).
`GET /healthz` needs no authentication. It runs `SELECT 1` on the database within
`DATABASE_TIMEOUT` and answers:

- `200` with `{"status": "ok"}` when the database answered;
- `503` with `{"status": "unavailable"}` when it failed or didn't answer in time.

It sends no CMS request, reads no credentials or vault keys, and its body never holds
a version, host name or error text. The response is `Cache-Control: no-store`, so no
cache answers for the server. A failure is logged by exception type only.

At most one database check runs at a time. While one is still waiting on a database
that doesn't answer, the next requests get `503` at once instead of starting more.
"""

import asyncio
import logging
import threading
from collections.abc import Awaitable, Callable

from sqlalchemy import Engine
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from giu_cms_mcp.server import GiuServer

logger = logging.getLogger(__name__)

HEALTH_PATH = "/healthz"
DATABASE_TIMEOUT = 2.0
"""Seconds the database has to answer before the check reports it down."""

_NO_STORE = {"Cache-Control": "no-store"}

HealthCheck = Callable[[], Awaitable[bool]]
"""Returns whether the service can serve requests."""


class DatabaseCheck:
    """A `HealthCheck`: `SELECT 1` on the engine within `timeout` seconds."""

    def __init__(self, engine: Engine, *, timeout: float = DATABASE_TIMEOUT) -> None:
        self._engine = engine
        self._timeout = timeout
        self._busy = threading.Lock()

    async def __call__(self) -> bool:
        try:
            error = await asyncio.wait_for(asyncio.to_thread(self._ping), self._timeout)
        except TimeoutError:
            error = "TimeoutError"
        if error is not None:
            logger.warning("health_database_down", extra={"error": error})
            return False
        return True

    def _ping(self) -> str | None:
        """The type of the error, or `None` when the database answered.

        Runs in a worker thread, which a timeout can't stop, so it never raises.
        """
        if not self._busy.acquire(blocking=False):
            return "CheckStillRunning"
        try:
            with self._engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
        except Exception as exc:  # noqa: BLE001 - any failure means the database is down
            return type(exc).__name__
        finally:
            self._busy.release()
        return None


def add_health_check(server: GiuServer, check: HealthCheck) -> None:
    """Serve `GET /healthz` (and `HEAD`), answering from `check`."""

    # The SDK's `custom_route` has no return annotation.
    @server.custom_route(  # type: ignore[untyped-decorator]
        HEALTH_PATH, methods=["GET"], include_in_schema=False
    )
    async def health(_: Request) -> Response:
        if await check():
            return JSONResponse({"status": "ok"}, headers=_NO_STORE)
        return JSONResponse(
            {"status": "unavailable"}, status_code=503, headers=_NO_STORE
        )
