"""Helpers for tests of the hosted app: serve it over HTTP, with the fake CMS."""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import uvicorn
from fake_cms import FakeCms
from starlette.applications import Starlette

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.session_pool import (
    CmsCredentials,
    CredentialSource,
    ReconnectRequired,
    SessionPool,
)


@contextmanager
def serve(app: Starlette) -> Iterator[str]:
    """Run `app` with uvicorn on a free loopback port; yields its base URL.

    Like `mcp-giu web`, uvicorn doesn't read proxy headers: `ClientIp` does.
    """
    server = uvicorn.Server(
        uvicorn.Config(
            app, host="127.0.0.1", port=0, log_level="warning", proxy_headers=False
        )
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


class NoCredentials:
    """A credential source with no credentials, for tests that send no CMS request."""

    async def credentials(self, user_id: str) -> CmsCredentials:
        raise ReconnectRequired()

    async def mark_invalid(self, user_id: str) -> None:
        return None
