"""Integration fixtures: a database migrated to head.

Tests that use `migrated_engine` are skipped when `DATABASE_URL` is not set. In CI it
points at the Postgres service container.
"""

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine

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
