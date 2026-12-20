"""Hosted mode: the MCP server over Streamable HTTP, behind the bearer gate (T051).

The app is served by uvicorn on a free loopback port, as in production, and the
SDK's HTTP client talks to it.
"""

import asyncio
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

import httpx2
import pytest
import uvicorn
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms
from mcp.client import Client
from mcp.client.oauth import BearerAuth
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver import Context
from starlette.applications import Starlette

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import ConfigError, Secret
from giu_cms_mcp.server import SERVER_NAME, GiuServer, ServerState, user_context
from giu_cms_mcp.web.app import (
    DEFAULT_PUBLIC_URL,
    NoCredentialVault,
    NoTokensYet,
    WebSettings,
    create_hosted_server,
    create_web_app,
    load_web_settings,
    token_user_id,
)

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

SETTINGS = WebSettings()
TOKENS = {"alice-token": "alice", "bob-token": "bob"}
MCP_HEADERS = {"accept": "application/json, text/event-stream"}
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}


class StaticTokens:
    """Accepts the tokens in `TOKENS`, issued for this server unless `resource` says otherwise."""

    def __init__(self, resource: str = SETTINGS.resource_url) -> None:
        self.resource = resource

    async def verify_token(self, token: str) -> AccessToken | None:
        if token not in TOKENS:
            return None
        return AccessToken(
            token=token,
            client_id="test-client",
            scopes=[],
            resource=self.resource,
            subject=TOKENS[token],
        )


class RecordingSource:
    """Every user gets the fake CMS account; records whose credentials were asked for."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def credentials(self, user_id: str) -> CmsCredentials:
        self.asked.append(user_id)
        return CmsCredentials(
            Secret(FAKE_USERNAME), nt_hash_from_password(Secret(FAKE_PASSWORD))
        )

    async def mark_invalid(self, user_id: str) -> None:
        return None


@contextmanager
def serve(app: Starlette) -> Iterator[str]:
    """Run `app` with uvicorn on a free loopback port; yields its base URL."""
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    )
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join()


def fake_pool_factory(fake_cms: FakeCms) -> Any:
    def factory(source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=fake_cms
            )

        return SessionPool(source, client_factory=client)

    return factory


def hosted_server(fake_cms: FakeCms, source: Any = None) -> GiuServer:
    return create_hosted_server(
        SETTINGS,
        token_verifier=StaticTokens(),
        source=source or NoCredentialVault(),
        pool_factory=fake_pool_factory(fake_cms),
    )


def test_lists_the_tools_over_http_with_a_valid_token(fake_cms: FakeCms) -> None:
    app = create_web_app(SETTINGS, hosted_server(fake_cms))

    async def run(url: str) -> tuple[str | None, list[str]]:
        async with Client(f"{url}/mcp", auth=BearerAuth("alice-token")) as client:
            info = client.server_info
            tools = await client.list_tools()
        return info.name if info else None, [tool.name for tool in tools.tools]

    with serve(app) as url:
        name, tools = asyncio.run(run(url))

    assert name == SERVER_NAME
    assert tools == [
        "list_courses",
        "get_course",
        "get_announcements",
        "get_notifications",
        "get_notification",
    ]
    assert fake_cms.requests == []


@pytest.mark.parametrize(
    "authorization",
    [None, "Bearer wrong-token", "Basic YWxpY2U6eA==", "alice-token"],
    ids=["no-header", "unknown-token", "basic", "no-scheme"],
)
def test_rejects_requests_without_a_valid_token(
    fake_cms: FakeCms, authorization: str | None
) -> None:
    app = create_web_app(SETTINGS, hosted_server(fake_cms))
    headers = dict(MCP_HEADERS)
    if authorization is not None:
        headers["authorization"] = authorization

    with serve(app) as url:
        response = httpx2.post(f"{url}/mcp", json=PING, headers=headers)
        metadata = httpx2.get(f"{url}/.well-known/oauth-protected-resource/mcp")

    assert response.status_code == 401
    challenge = response.headers["www-authenticate"]
    assert challenge.startswith("Bearer ")
    assert (
        f'resource_metadata="{DEFAULT_PUBLIC_URL}'
        '/.well-known/oauth-protected-resource/mcp"' in challenge
    )
    assert metadata.status_code == 200
    assert metadata.json()["resource"] == SETTINGS.resource_url
    assert fake_cms.requests == []


def test_rejects_a_token_issued_for_another_server(fake_cms: FakeCms) -> None:
    server = create_hosted_server(
        SETTINGS,
        token_verifier=StaticTokens(resource="https://other.example.com/mcp"),
        source=NoCredentialVault(),
        pool_factory=fake_pool_factory(fake_cms),
    )

    with serve(create_web_app(SETTINGS, server)) as url:
        response = httpx2.post(
            f"{url}/mcp",
            json=PING,
            headers={**MCP_HEADERS, "authorization": "Bearer alice-token"},
        )

    assert response.status_code == 401


def test_rejects_a_host_other_than_the_public_one(fake_cms: FakeCms) -> None:
    app = create_web_app(SETTINGS, hosted_server(fake_cms))

    with serve(app) as url:
        response = httpx2.post(
            f"{url}/mcp",
            json=PING,
            headers={
                **MCP_HEADERS,
                "authorization": "Bearer alice-token",
                "host": "attacker.example.com",
            },
        )

    assert response.status_code == 421


def test_tool_calls_run_as_the_token_subject(fake_cms: FakeCms) -> None:
    source = RecordingSource()
    server = hosted_server(fake_cms, source)

    # A test-only tool that returns the caller's user ID after one CMS request.
    @server.tool()
    async def whoami(ctx: Context[ServerState, Any]) -> str:
        user = user_context(ctx)
        await user.cms_get("/")
        return user.user_id

    async def call(url: str, token: str) -> str:
        async with Client(f"{url}/mcp", auth=BearerAuth(token)) as client:
            result = await client.call_tool("whoami", {})
        assert not result.is_error, result
        return str(result.structured_content)

    with serve(create_web_app(SETTINGS, server)) as url:
        users = [
            asyncio.run(call(url, token)) for token in ("alice-token", "bob-token")
        ]

    assert "alice" in users[0] and "bob" not in users[0]
    assert "bob" in users[1] and "alice" not in users[1]
    assert source.asked == ["alice", "bob"]


def test_production_verifier_accepts_no_token() -> None:
    assert asyncio.run(NoTokensYet().verify_token("alice-token")) is None


def test_a_call_without_an_authenticated_user_is_refused(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Outside a request that passed the bearer gate there is no access token.
    with pytest.raises(RuntimeError, match="no authenticated user"):
        token_user_id(cast(Context[Any, Any], None))
    assert [r.getMessage() for r in caplog.records] == ["token_without_subject"]


def test_web_settings_defaults() -> None:
    assert load_web_settings({}) == WebSettings(
        host="127.0.0.1", port=8000, public_url="http://localhost:8000"
    )


@pytest.mark.parametrize(
    ("public_url", "expected"),
    [
        ("https://mcp.example.com", "https://mcp.example.com"),
        ("https://MCP.Example.com/", "https://mcp.example.com"),
        ("https://mcp.example.com:443", "https://mcp.example.com"),
        ("http://localhost:8080", "http://localhost:8080"),
        ("http://[::1]:8000", "http://[::1]:8000"),
    ],
)
def test_web_settings_read_the_environment(public_url: str, expected: str) -> None:
    settings = load_web_settings(
        {"WEB_HOST": "0.0.0.0", "WEB_PORT": "8080", "PUBLIC_URL": public_url}
    )

    assert settings == WebSettings(host="0.0.0.0", port=8080, public_url=expected)
    assert settings.resource_url == f"{expected}/mcp"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("WEB_PORT", "http"),
        ("WEB_PORT", "0"),
        ("WEB_PORT", "70000"),
        ("PUBLIC_URL", "mcp.example.com"),
        ("PUBLIC_URL", "ftp://mcp.example.com"),
        ("PUBLIC_URL", "https://mcp.example.com/mcp"),
        ("PUBLIC_URL", "https://mcp.example.com?x=1"),
        ("PUBLIC_URL", "https://user:secret@mcp.example.com"),
        ("PUBLIC_URL", "https://mcp.example.com:port"),
    ],
)
def test_web_settings_reject_invalid_values(name: str, value: str) -> None:
    with pytest.raises(ConfigError, match=name) as exc:
        load_web_settings({name: value})
    assert "secret" not in str(exc.value)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def test_web_process_serves_mcp_and_rejects_every_token(tmp_path: Path) -> None:
    port = free_port()
    env = {
        **os.environ,
        "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
        "WEB_HOST": "127.0.0.1",
        "WEB_PORT": str(port),
        "PUBLIC_URL": f"http://localhost:{port}",
    }
    stderr_path = tmp_path / "stderr.txt"
    with stderr_path.open("w", encoding="utf-8") as stderr:
        process = subprocess.Popen(
            [sys.executable, "-m", "giu_cms_mcp", "web"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=stderr,
        )
        try:
            response = None
            deadline = time.monotonic() + 30
            while response is None:
                assert process.poll() is None, stderr_path.read_text("utf-8")
                assert time.monotonic() < deadline, "the web process didn't start"
                try:
                    response = httpx2.post(
                        f"http://127.0.0.1:{port}/mcp",
                        json=PING,
                        headers={**MCP_HEADERS, "authorization": "Bearer alice-token"},
                    )
                except httpx2.TransportError:
                    time.sleep(0.1)
        finally:
            process.terminate()
            process.wait(timeout=30)

    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer ")
    assert "hosted mode" in stderr_path.read_text("utf-8")
