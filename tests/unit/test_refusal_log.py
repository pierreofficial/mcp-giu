"""Refused `/mcp` requests are logged, without anything about the caller (T138)."""

import asyncio
import json
import logging
import threading
from typing import Any

import httpx2
import pytest
from fake_cms import FakeCms
from hosted_app import NoCredentials, fake_pool_factory, serve
from mcp.server.auth.provider import AccessToken
from starlette.types import Message, Receive, Scope, Send

from giu_cms_mcp.auth.oauth import SCOPE
from giu_cms_mcp.logs import JsonFormatter
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.web.app import WebSettings, create_hosted_server, create_web_app
from giu_cms_mcp.web.refusal_log import McpRefusalLog

SETTINGS = WebSettings()
VALID = {"authorization": "Bearer valid-token"}
MCP_HEADERS = {"accept": "application/json, text/event-stream"}
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
CALLER = {
    "x-forwarded-for": "203.0.113.7",
    "user-agent": "agent-marker",
    "mcp-session-id": "session-marker",
}
"""What a request says about its caller. None of it may reach the log."""
MARKERS = [*CALLER.values(), "127.0.0.1", "-token", "student-1", "query-marker"]


class Tokens:
    async def verify_token(self, token: str) -> AccessToken | None:
        if token == "broken-token":
            raise RuntimeError("the database is down")
        if token != "valid-token":
            return None
        return AccessToken(
            token=token,
            client_id="test-client",
            scopes=[SCOPE],
            resource=SETTINGS.resource_url,
            subject="student-1",
        )


@pytest.fixture
def server(fake_cms: FakeCms, caplog: pytest.LogCaptureFixture) -> GiuServer:
    caplog.set_level(logging.INFO, logger="giu_cms_mcp")
    return create_hosted_server(
        SETTINGS,
        token_verifier=Tokens(),
        source=NoCredentials(),
        pool_factory=fake_pool_factory(fake_cms),
    )


def refusals(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The `mcp_request_refused` lines, as production writes them."""
    formatter = JsonFormatter("web")
    return [
        formatter.format(record)
        for record in caplog.records
        if record.getMessage() == "mcp_request_refused"
    ]


@pytest.mark.parametrize(
    ("method", "headers", "status", "logged_method"),
    [
        ("POST", {}, 401, "POST"),
        ("POST", {"authorization": "Bearer wrong-token"}, 401, "POST"),
        ("GET", VALID, 405, "GET"),
        ("DELETE", VALID, 405, "DELETE"),
        ("POST", {**VALID, "host": "attacker.example.com"}, 421, "POST"),
        ("POST", {**VALID, "accept": "text/html"}, 406, "POST"),
        ("METHOD-MARKER", VALID, 405, "other"),
        # Checking the token fails, so the app raises before any response.
        ("POST", {"authorization": "Bearer broken-token"}, 500, "POST"),
    ],
    ids=[
        "no-token",
        "wrong-token",
        "get",
        "delete",
        "wrong-host",
        "not-acceptable",
        "made-up-method",
        "app-raises",
    ],
)
def test_a_refused_request_is_one_event_without_the_caller(
    server: GiuServer,
    caplog: pytest.LogCaptureFixture,
    method: str,
    headers: dict[str, str],
    status: int,
    logged_method: str,
) -> None:
    with serve(create_web_app(SETTINGS, server)) as url:
        response = httpx2.request(
            method,
            f"{url}/mcp?key=query-marker",
            json=PING,
            headers={**MCP_HEADERS, **CALLER, **headers},
        )

    assert response.status_code == status
    [line] = refusals(caplog)
    entry = json.loads(line)
    assert isinstance(entry.pop("duration_ms"), int)
    assert entry.pop("ts")
    assert entry == {
        "level": "info",
        "process": "web",
        "logger": "giu_cms_mcp.web.refusal_log",
        "event": "mcp_request_refused",
        "method": logged_method,
        "status": status,
    }
    assert [marker for marker in [*MARKERS, "MARKER"] if marker in line] == []


def test_successful_requests_and_other_paths_are_not_logged(
    server: GiuServer, caplog: pytest.LogCaptureFixture
) -> None:
    with serve(create_web_app(SETTINGS, server)) as url:
        ok = httpx2.post(f"{url}/mcp", json=PING, headers={**MCP_HEADERS, **VALID})
        others = [
            httpx2.get(f"{url}/no-such-page"),
            httpx2.get(f"{url}/mcp/no-such-page"),
        ]

    assert ok.status_code == 200
    assert [response.status_code for response in others] == [404, 404]
    assert refusals(caplog) == []


def test_a_client_that_leaves_before_the_reply_is_not_a_refusal(
    server: GiuServer, caplog: pytest.LogCaptureFixture
) -> None:
    started = threading.Event()

    @server.tool()
    async def wait() -> str:
        started.set()
        await asyncio.sleep(30)
        return "done"

    version = "2026-07-28"
    call: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "wait",
            "arguments": {},
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": version,
                "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        },
    }
    headers = {
        **MCP_HEADERS,
        **VALID,
        "mcp-protocol-version": version,
        "mcp-method": "tools/call",
        "mcp-name": "wait",
    }

    async def leave(url: str) -> None:
        async with httpx2.AsyncClient() as client:
            request = asyncio.create_task(
                client.post(f"{url}/mcp", json=call, headers=headers)
            )
            assert await asyncio.to_thread(started.wait, 10)
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)

    # Leaving `serve` waits until the server has finished the request.
    with serve(create_web_app(SETTINGS, server)) as url:
        asyncio.run(leave(url))

    outcomes = [
        getattr(record, "outcome", None)
        for record in caplog.records
        if record.getMessage() == "tool_call"
    ]
    assert outcomes == ["cancelled"]
    assert refusals(caplog) == []


def test_an_error_after_a_successful_start_is_not_a_refusal(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="giu_cms_mcp")
    sent: list[Message] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("failed while streaming")

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": "/mcp"}
    with pytest.raises(RuntimeError):
        asyncio.run(McpRefusalLog(app, path="/mcp")(scope, receive, send))

    assert [message["status"] for message in sent] == [200]
    assert refusals(caplog) == []
