"""The client IP behind trusted proxies, and the `/register` limit (T055)."""

import asyncio
import ipaddress
from typing import Any

import httpx2
import pytest
from hosted_app import serve
from mcp.server.auth.provider import AccessToken
from starlette.requests import HTTPConnection

from giu_cms_mcp.web.app import (
    NoCredentialVault,
    WebSettings,
    create_hosted_server,
    create_web_app,
)
from giu_cms_mcp.web.client_ip import ClientIp, ip_bucket, parse_trusted_proxies
from giu_cms_mcp.web.rate_limit import MAX_REGISTRATIONS_PER_IP, RegistrationRateLimit

PROXIES = parse_trusted_proxies("10.0.0.0/8, 192.0.2.1")


def connection(peer: str | None, *forwarded_for: str) -> HTTPConnection:
    return HTTPConnection(
        {
            "type": "http",
            "client": None if peer is None else (peer, 51234),
            "headers": [(b"x-forwarded-for", v.encode()) for v in forwarded_for],
        }
    )


@pytest.mark.parametrize(
    ("peer", "forwarded_for", "expected"),
    [
        # From an untrusted peer the header is ignored: it could be anything.
        ("203.0.113.7", ["198.51.100.1"], "203.0.113.7"),
        # A trusted proxy: the rightmost address it isn't trusted for.
        ("10.1.2.3", ["203.0.113.7"], "203.0.113.7"),
        ("10.1.2.3", ["6.6.6.6, 203.0.113.7, 10.9.9.9"], "203.0.113.7"),
        ("10.1.2.3", ["6.6.6.6", "203.0.113.7"], "203.0.113.7"),
        ("192.0.2.1", ["203.0.113.7:4431"], "203.0.113.7"),
        ("10.1.2.3", ["[2001:db8::1]:443"], "2001:db8::1"),
        ("::ffff:10.1.2.3", ["::ffff:203.0.113.7"], "203.0.113.7"),
        # Nothing forwarded, or only proxies: the last proxy.
        ("10.1.2.3", [], "10.1.2.3"),
        ("10.1.2.3", ["10.4.4.4"], "10.4.4.4"),
        # Not an address: stop at the last hop that is.
        ("10.1.2.3", ["203.0.113.7, unknown, 10.5.5.5"], "10.5.5.5"),
        ("10.1.2.3", ["unknown"], "10.1.2.3"),
    ],
)
def test_the_client_ip_trusts_forwarded_for_only_from_trusted_proxies(
    peer: str, forwarded_for: list[str], expected: str
) -> None:
    assert ClientIp(PROXIES)(connection(peer, *forwarded_for)) == expected


def test_without_trusted_proxies_the_peer_is_the_client() -> None:
    assert ClientIp()(connection("10.1.2.3", "203.0.113.7")) == "10.1.2.3"
    assert ClientIp()(connection(None, "203.0.113.7")) is None


@pytest.mark.parametrize(
    ("client_ip", "bucket"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        (None, "unknown"),
        ("testclient", "unknown"),
    ],
)
def test_rate_limits_count_ipv6_per_64(client_ip: str | None, bucket: str) -> None:
    assert ip_bucket(client_ip) == bucket


def test_trusted_proxies_are_addresses_or_networks() -> None:
    assert parse_trusted_proxies(None) == ()
    assert parse_trusted_proxies("2001:db8::/32") == (
        ipaddress.ip_network("2001:db8::/32"),
    )


class NoTokens:
    async def verify_token(self, token: str) -> AccessToken | None:
        return None


def test_register_is_limited_per_client_ip() -> None:
    settings = WebSettings(trusted_proxies=parse_trusted_proxies("127.0.0.1"))
    server = create_hosted_server(
        settings, token_verifier=NoTokens(), source=NoCredentialVault()
    )
    with (
        serve(create_web_app(settings, server)) as url,
        httpx2.Client(base_url=url) as http,
    ):
        statuses = [
            http.post("/register", json={}).status_code
            for _ in range(MAX_REGISTRATIONS_PER_IP)
        ]
        blocked = http.post("/register", json={})
        other_ip = http.post(
            "/register", json={}, headers={"X-Forwarded-For": "203.0.113.7"}
        )
        other_path = http.post("/token", data={})

    assert 429 not in statuses
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) == 3600
    assert blocked.json()["error"] == "too_many_requests"
    assert other_ip.status_code != 429
    assert other_path.status_code != 429


def test_the_register_limit_is_a_sliding_hour() -> None:
    now = [0.0]
    seen: list[str] = []

    async def app(scope: Any, receive: Any, send: Any) -> None:
        seen.append(scope["path"])

    limit = RegistrationRateLimit(app, limit=2, clock=lambda: now[0])
    statuses: list[int] = []

    async def send(message: Any) -> None:
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    async def receive() -> Any:
        return {"type": "http.request"}

    def post() -> None:
        scope = {
            "type": "http",
            "path": "/register",
            "method": "POST",
            "client": ("203.0.113.7", 1),
            "headers": [],
        }
        asyncio.run(limit(scope, receive, send))

    post()
    now[0] = 1800
    post()
    post()
    assert (len(seen), statuses) == (2, [429])
    now[0] = 3600
    post()
    now[0] = 3601
    post()
    assert (len(seen), statuses) == (3, [429, 429])
