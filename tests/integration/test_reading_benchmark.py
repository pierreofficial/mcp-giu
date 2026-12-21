"""The reading benchmark (T083) on the in-process server: every fixture reads
losslessly, and server mode's output holds nothing from the files."""

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from benchmark.fixture_mode import fake_cms, fixture_server, run_fixtures
from benchmark.measure import Tokenizer
from benchmark.server import measure, server_report
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME
from file_reading import FakeClock
from mcp.client import Client
from reading_fixtures import COURSE_ID, HEADER, KINDS, SEASON_ID
from sqlalchemy import Engine, text

from giu_cms_mcp.store.volume import FileStore

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE archive_entries, jobs, file_pages, files, file_access "
                "RESTART IDENTITY CASCADE"
            )
        )
    yield migrated_engine


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "files")


def test_every_fixture_reads_to_the_end_without_losing_a_line(
    engine: Engine, store: FileStore
) -> None:
    results = asyncio.run(run_fixtures(engine, store, Tokenizer(enabled=False)))

    assert len(results) == 25
    assert {result.fixture.kind for result in results} == set(KINDS)
    for result in results:
        name = result.fixture.name
        assert result.read.error is None, name
        assert result.final.complete, (name, result.final.missing[:5])
        assert result.final.markers_found == result.final.markers, name
        assert result.read.pages_read == result.read.pages_total, name


def test_server_mode_prints_numbers_only(engine: Engine, store: FileStore) -> None:
    clock = FakeClock(engine, store)
    server, placed = fixture_server(engine, store, fake_cms(), clock)
    items = [item for _, group in placed for item in group][:7]

    async def run() -> str:
        async with Client(server) as client:
            reads = await measure(
                client,
                COURSE_ID,
                SEASON_ID,
                [item.content_id for item in items],
                [],
                Tokenizer(enabled=False),
                sleep=clock.sleep,
            )
        assert [read.read.error for read in reads] == [None] * 14
        return server_report(reads)

    report = asyncio.run(run())

    assert "file 7" in report
    assert "fact" not in report
    for item in items:
        assert item.fixture.title not in report
        assert item.fixture.name not in report
        assert item.url not in report
    for secret in (FAKE_USERNAME, FAKE_PASSWORD, HEADER, "Example Course"):
        assert secret not in report
