"""The health endpoint (T063) against the Postgres named by DATABASE_URL."""

import httpx2
from fake_cms import FakeCms
from hosted_app import NoCredentials, fake_pool_factory, serve
from sqlalchemy import Engine

from giu_cms_mcp.web.app import WebSettings, create_hosted_server, create_web_app
from giu_cms_mcp.web.health import HEALTH_PATH, DatabaseCheck, add_health_check

SETTINGS = WebSettings()


class NoTokens:
    async def verify_token(self, token: str) -> None:
        return None


def test_health_answers_ok_when_the_database_answers(
    migrated_engine: Engine, fake_cms: FakeCms
) -> None:
    server = create_hosted_server(
        SETTINGS,
        token_verifier=NoTokens(),
        source=NoCredentials(),
        pool_factory=fake_pool_factory(fake_cms),
    )
    add_health_check(server, DatabaseCheck(migrated_engine))

    with serve(create_web_app(SETTINGS, server)) as url:
        response = httpx2.get(f"{url}{HEALTH_PATH}")
        head = httpx2.head(f"{url}{HEALTH_PATH}")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"
    assert head.status_code == 200
    assert fake_cms.requests == []
