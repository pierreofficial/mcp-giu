"""The per-IP limit on dynamic client registration (`POST /register`, T055).

Anyone can register an OAuth client, so without a limit one host could fill the
`oauth_clients` table. Each client IP (`ip_bucket`) may register at most
`MAX_REGISTRATIONS_PER_IP` (10) clients per `REGISTRATION_WINDOW` (1 hour); more get
HTTP 429 with `Retry-After`, before the request body is read. An AI app registers
once per install, so 10 an hour leaves room for retries and reinstalls.

The counts are in memory, per process: a restart forgets them, and with several
replicas each counts on its own. That is enough against filling the table; the login
limiter, which guards student accounts, is the one kept in Postgres.
"""

import json
import logging
import math
import time
from collections import deque
from collections.abc import Callable

from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Receive, Scope, Send

from giu_cms_mcp.web.client_ip import ClientIp, ip_bucket

logger = logging.getLogger(__name__)

REGISTER_PATH = "/register"
MAX_REGISTRATIONS_PER_IP = 10
REGISTRATION_WINDOW_SECONDS = 3600.0
_MAX_TRACKED_IPS = 10_000


class RegistrationRateLimit:
    """ASGI middleware: limits `POST /register` per client IP."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        client_ip: Callable[[HTTPConnection], str | None] | None = None,
        limit: int = MAX_REGISTRATIONS_PER_IP,
        window: float = REGISTRATION_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._app = app
        self._client_ip = client_ip or ClientIp()
        self._limit = limit
        self._window = window
        self._clock = clock
        self._times: dict[str, deque[float]] = {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["path"] == REGISTER_PATH
            and scope["method"] == "POST"
        ):
            wait = self._retry_after(ip_bucket(self._client_ip(HTTPConnection(scope))))
            if wait is not None:
                logger.info("registration_limit_reached")
                await _too_many_requests(wait, send)
                return
        await self._app(scope, receive, send)

    def _retry_after(self, bucket: str) -> float | None:
        """Seconds until `bucket` may register again; else counts this registration."""
        now = self._clock()
        if len(self._times) > _MAX_TRACKED_IPS:
            self._forget_before(now - self._window)
        times = self._times.setdefault(bucket, deque())
        while times and times[0] <= now - self._window:
            times.popleft()
        if len(times) >= self._limit:
            return times[0] + self._window - now
        times.append(now)
        return None

    def _forget_before(self, cutoff: float) -> None:
        for bucket in [b for b, times in self._times.items() if times[-1] <= cutoff]:
            del self._times[bucket]


async def _too_many_requests(wait: float, send: Send) -> None:
    seconds = max(1, math.ceil(wait))
    body = json.dumps(
        {
            "error": "too_many_requests",
            "error_description": (
                f"Too many client registrations. Try again in {seconds} seconds."
            ),
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 429,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"retry-after", str(seconds).encode()),
                (b"cache-control", b"no-store"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
