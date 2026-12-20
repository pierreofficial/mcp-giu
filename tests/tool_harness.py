"""Shared helpers for tests that call tools on a dev server backed by `FakeCms`."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms
from mcp.client import Client
from mcp.types import CallToolResult, TextContent

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import Secret, load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.store.cache import CacheEntry, Json
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.user_context import CacheStore, UserContext

FIXTURES = Path(__file__).parent / "fixtures" / "cms"
HTML = {"Content-Type": "text/html; charset=utf-8"}
CMS = "https://cms.giu-uni.de"


def fixture(name: str, page: str = "home") -> str:
    return (FIXTURES / page / f"{name}.html").read_text(encoding="utf-8")


def dev_server(
    fake_cms: FakeCms,
    password: str = FAKE_PASSWORD,
    file_reader: FileReader | None = None,
    cache: CacheStore | None = None,
) -> GiuServer:
    settings = load_settings(
        {
            "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": password,
        }
    )

    def pool_factory(source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=fake_cms
            )

        return SessionPool(source, client_factory=client)

    return create_dev_server(
        settings, pool_factory=pool_factory, file_reader=file_reader, cache=cache
    )


def call(
    server: GiuServer, tool: str = "list_courses", **arguments: Any
) -> CallToolResult:
    async def run() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)

    return asyncio.run(run())


def text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


class FakeCredentialSource:
    """The fake student's credentials, for any user ID."""

    async def credentials(self, user_id: str) -> CmsCredentials:
        return CmsCredentials(
            Secret(FAKE_USERNAME), nt_hash_from_password(Secret(FAKE_PASSWORD))
        )

    async def mark_invalid(self, user_id: str) -> None:
        pass


def fake_user(
    fake_cms: FakeCms,
    user_id: str = "user-1",
    *,
    cache: CacheStore | None = None,
    refresh: bool = False,
) -> UserContext:
    """A student whose CMS session goes to `fake_cms`."""

    def client(credentials: CmsCredentials) -> CmsClient:
        return CmsClient(credentials.username, credentials.nt_hash, transport=fake_cms)

    return UserContext(
        user_id,
        SessionPool(FakeCredentialSource(), client_factory=client),
        cache=cache,
        refresh=refresh,
    )


class MemoryCache:
    """`UserCache` in memory, on a clock the test moves with `advance`."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        self.entries: dict[tuple[str, str], tuple[Json, datetime, datetime]] = {}

    def advance(self, by: timedelta) -> None:
        self.now += by

    def get(self, user_id: str, key: str) -> CacheEntry | None:
        found = self.entries.get((user_id, key))
        if found is None or found[2] <= self.now:
            return None
        payload, fetched_at, _ = found
        return CacheEntry(payload, self.now - fetched_at)

    def put(self, user_id: str, key: str, payload: Json, ttl: timedelta) -> None:
        self.entries[user_id, key] = (payload, self.now, self.now + ttl)


def page_requests(fake_cms: FakeCms) -> list[str]:
    return [r.url for r in fake_cms.requests if r.ntlm_message_type is None]
