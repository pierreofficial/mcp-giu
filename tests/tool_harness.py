"""Shared helpers for tests that call tools on a dev server backed by `FakeCms`."""

import asyncio
from pathlib import Path
from typing import Any

from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms
from mcp.client import Client
from mcp.types import CallToolResult, TextContent

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.server import GiuServer

FIXTURES = Path(__file__).parent / "fixtures" / "cms"
HTML = {"Content-Type": "text/html; charset=utf-8"}
CMS = "https://cms.giu-uni.de"


def fixture(name: str, page: str = "home") -> str:
    return (FIXTURES / page / f"{name}.html").read_text(encoding="utf-8")


def dev_server(fake_cms: FakeCms, password: str = FAKE_PASSWORD) -> GiuServer:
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

    return create_dev_server(settings, pool_factory=pool_factory)


def call(
    server: GiuServer, tool: str = "list_courses", **arguments: Any
) -> CallToolResult:
    async def run() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)

    return asyncio.run(run())


def text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


def page_requests(fake_cms: FakeCms) -> list[str]:
    return [r.url for r in fake_cms.requests if r.ntlm_message_type is None]
