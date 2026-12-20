"""Integration fixtures: a database migrated to head, and `no_cms`.

Tests that use `migrated_engine` are skipped when `DATABASE_URL` is not set. In CI it
points at the Postgres service container.
"""

import os
from collections.abc import Iterator

import pytest
import requests.adapters
from sqlalchemy import Engine

import giu_cms_mcp.cms.client
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.migrate import upgrade_to_head


@pytest.fixture(scope="session")
def migrated_engine() -> Iterator[Engine]:
    if not os.environ.get("DATABASE_URL"):
        pytest.skip("DATABASE_URL is not set")
    engine = create_engine()
    upgrade_to_head(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def no_cms(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make any CMS client use or any HTTP request fail. Returns the attempts, which
    a test should check are none: code that catches every error (a worker job) would
    hide the failure."""
    attempts: list[str] = []

    def fail(name: str) -> object:
        def failing(*args: object, **kwargs: object) -> None:
            attempts.append(name)
            raise AssertionError(f"contacted the CMS: {name}")

        return failing

    client = giu_cms_mcp.cms.client.CmsClient
    for name in ("__init__", "from_password", "get", "login"):
        monkeypatch.setattr(client, name, fail(f"CmsClient.{name}"))
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", fail("HTTPAdapter.send"))
    monkeypatch.setattr(
        giu_cms_mcp.cms.client.AllowListAdapter, "send", fail("AllowListAdapter.send")
    )
    return attempts
