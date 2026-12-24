"""One log event per refused request to `/mcp` (T138).

There is no access log, and `tool_call` only exists once a tool starts, so without
this nothing shows why an AI app fails to connect. Each response to `/mcp` with a
status of 400 or more writes

    {"event": "mcp_request_refused", "method": "POST", "status": 401, "duration_ms": 2, ...}

and nothing else about the request: no IP, user, token, session ID, query string,
header or body (docs/engineering/security.md#logging-rules). Successful requests and
other paths are not logged. Which refusals are normal is in
docs/engineering/operations.md#metrics-from-logs.
"""

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

_METHODS = frozenset(
    {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"}
)


class McpRefusalLog:
    """ASGI middleware: logs `mcp_request_refused` for each error response on `path`.

    Add it last, so that it is outside every middleware that can refuse a request.
    """

    def __init__(self, app: ASGIApp, *, path: str) -> None:
        self._app = app
        self._path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != self._path:
            await self._app(scope, receive, send)
            return

        started = time.monotonic()
        responded = False
        disconnected = False

        def log(status: int) -> None:
            # After a disconnect the SDK still sends a 400, which nobody receives:
            # the client gave up, the server refused nothing.
            if status < 400 or disconnected:
                return
            method = scope["method"]
            logger.info(
                "mcp_request_refused",
                extra={
                    # A method the caller made up is not logged.
                    "method": method if method in _METHODS else "other",
                    "status": status,
                    "duration_ms": round((time.monotonic() - started) * 1000),
                },
            )

        async def watched_receive() -> Message:
            nonlocal disconnected
            message = await receive()
            if message["type"] == "http.disconnect":
                disconnected = True
            return message

        async def logged_send(message: Message) -> None:
            nonlocal responded
            if message["type"] == "http.response.start":
                responded = True
                log(message["status"])
            await send(message)

        try:
            await self._app(scope, watched_receive, logged_send)
        except Exception:
            # Starlette answers 500, outside this middleware.
            if not responded:
                log(500)
            raise
