"""The health endpoint at `/healthz` (T063).

The app is served by uvicorn on a free loopback port, as in production. The database
checks run against a port with nothing listening (down) and a socket that never
answers (hung). The healthy check against Postgres is in tests/integration.
"""

import asyncio
import logging
import socket
import time
from collections.abc import Iterator

import httpx2
import pytest
from fake_cms import FakeCms
from hosted_app import fake_pool_factory, serve
from mcp.server.auth.provider import AccessToken
from sqlalchemy import Engine, create_engine

from giu_cms_mcp.cms.session_pool import CmsCredentials, ReconnectRequired
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.web.app import WebSettings, create_hosted_server, create_web_app
from giu_cms_mcp.web.health import (
    HEALTH_PATH,
    DatabaseCheck,
    HealthCheck,
    add_health_check,
)

SETTINGS = WebSettings()


class NoTokens:
    async def verify_token(self, token: str) -> AccessToken | None:
        return None


class CountingSource:
    """A credential source that counts how often credentials were asked for."""

    def __init__(self) -> None:
        self.asked = 0

    async def credentials(self, user_id: str) -> CmsCredentials:
        self.asked += 1
        raise ReconnectRequired()

    async def mark_invalid(self, user_id: str) -> None:
        return None


def hosted_server(fake_cms: FakeCms, source: CountingSource) -> GiuServer:
    return create_hosted_server(
        SETTINGS,
        token_verifier=NoTokens(),
        source=source,
        pool_factory=fake_pool_factory(fake_cms),
    )


def get_health(check: HealthCheck, fake_cms: FakeCms) -> httpx2.Response:
    """`GET /healthz` without a token, with the Host a platform probe could send."""
    source = CountingSource()
    server = hosted_server(fake_cms, source)
    add_health_check(server, check)
    with serve(create_web_app(SETTINGS, server)) as url:
        response = httpx2.get(f"{url}{HEALTH_PATH}", headers={"host": "10.0.0.5:8000"})
    # No CMS request, and no credentials were read.
    assert fake_cms.requests == []
    assert source.asked == 0
    return response


def closed_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
    return port


def engine_at(port: int, **connect_args: object) -> Engine:
    return create_engine(
        f"postgresql+psycopg://giu:not-a-secret@127.0.0.1:{port}/giu",
        connect_args=connect_args,
    )


@pytest.fixture
def silent_port() -> Iterator[int]:
    """A port that accepts TCP connections but never answers, like a hung database."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        yield listener.getsockname()[1]


async def healthy() -> bool:
    return True


async def unhealthy() -> bool:
    return False


def test_healthy_answers_ok_without_a_token_or_cms_request(fake_cms: FakeCms) -> None:
    response = get_health(healthy, fake_cms)

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"


def test_unhealthy_answers_503(fake_cms: FakeCms) -> None:
    response = get_health(unhealthy, fake_cms)

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert response.headers["cache-control"] == "no-store"


def test_a_down_database_answers_503_and_reveals_nothing(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    port = closed_port()
    engine = engine_at(port)
    caplog.set_level(logging.WARNING, logger="giu_cms_mcp.web.health")

    response = get_health(DatabaseCheck(engine, timeout=10), fake_cms)

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    assert str(port) not in response.text
    assert "127.0.0.1" not in response.text
    # Logged by exception type only: the driver's message names the host and port.
    [record] = caplog.records
    assert record.getMessage() == "health_database_down"
    assert record.__dict__["error"] == "OperationalError"
    engine.dispose()


def test_a_database_that_does_not_answer_fails_within_the_timeout(
    silent_port: int, caplog: pytest.LogCaptureFixture
) -> None:
    # psycopg's shortest connect timeout: the hung thread ends soon after the test.
    engine = engine_at(silent_port, connect_timeout=2)
    check = DatabaseCheck(engine, timeout=0.3)
    caplog.set_level(logging.WARNING, logger="giu_cms_mcp.web.health")

    async def run() -> tuple[bool, float, bool, float]:
        start = time.monotonic()
        first = await check()
        first_took = time.monotonic() - start
        start = time.monotonic()
        # The first check's thread still waits on the database: no second one starts.
        second = await check()
        second_took = time.monotonic() - start
        return first, first_took, second, second_took

    first, first_took, second, second_took = asyncio.run(run())

    assert first is False
    assert first_took < 1.5
    assert second is False
    assert second_took < 0.3
    assert [record.__dict__["error"] for record in caplog.records] == [
        "TimeoutError",
        "CheckStillRunning",
    ]
    engine.dispose()
