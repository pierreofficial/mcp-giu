"""Fixture mode: the benchmark on the synthetic fixtures (T083).

The dev server runs in-process on `FakeCms` and a Postgres database, with the worker's
jobs run while a tool or the reader waits (as `tests/file_reading.py` does). F1-F7
are served in week 1 of a fake course page and course C's 18 files in week 2; each
file is read fully by the simulated reader, then checked against its stored page
text.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from benchmark.lossless import Coverage, coverage
from benchmark.measure import FileRead, Tokenizer, read_fully
from fake_cms import FAKE_PASSWORD, FakeCms
from file_reading import FakeClock, reader
from mcp.client import Client
from reading_fixtures import (
    COURSE,
    CourseItem,
    ReadingFixture,
    course_c,
    place,
    serve_course,
    single_fixtures,
)
from sqlalchemy import Engine, select
from tool_harness import dev_server

from giu_cms_mcp.cms.nt_hash import md4
from giu_cms_mcp.cms.rate_limiter import RateLimiter
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker import ocr

SINGLE = "F1-F7"
UNLIMITED = 1_000_000
COURSE_C = "course C"


@dataclass(frozen=True)
class FileResult:
    """One fixture's full read: its fixture and group (`SINGLE` or `COURSE_C`), the
    read, and the coverage after the first call and at the end."""

    fixture: ReadingFixture
    group: str
    read: FileRead
    first: Coverage
    final: Coverage


def stored_documents(engine: Engine, url: str) -> list[list[str]]:
    """The stored page texts of the file at `url`: one list per document (the file,
    or a ZIP's listing then each file in it), in page order."""
    with engine.connect() as connection:
        rows = connection.execute(
            select(file_pages.c.inner_path, file_pages.c.text)
            .join(files, files.c.id == file_pages.c.file_id)
            .where(files.c.url.endswith(url))
            .order_by(file_pages.c.inner_path, file_pages.c.page_no)
        ).all()
    documents: dict[str, list[str]] = {}
    for inner_path, text in rows:
        documents.setdefault(inner_path, []).append(text)
    return list(documents.values())


def fake_cms() -> FakeCms:
    return FakeCms(md4(FAKE_PASSWORD.encode("utf-16-le")))


def groups() -> list[tuple[str, list[CourseItem]]]:
    """F1-F7 and course C, placed in two weeks with their own content IDs."""
    return [
        (SINGLE, place(single_fixtures(), first_content_id=6001, folder=6001)),
        (COURSE_C, place(course_c(), first_content_id=6101, folder=6101)),
    ]


def fixture_server(
    engine: Engine, store: FileStore, cms: FakeCms, clock: FakeClock | None = None
) -> tuple[GiuServer, list[tuple[str, list[CourseItem]]]]:
    """The in-process dev server on `cms`, serving every fixture on one course
    page, and the fixtures by group. `clock` runs the worker's jobs while a tool
    or the reader waits (a new one by default)."""
    placed = groups()
    serve_course(cms, [items for _, items in placed])
    # No per-student CMS limit: the fake CMS is local, and a limit hit would stop a
    # read part-way through the course.
    server = dev_server(
        cms,
        file_reader=reader(engine, store, clock or FakeClock(engine, store)),
        rate_limiter=RateLimiter(per_minute=UNLIMITED, burst=UNLIMITED),
    )
    return server, placed


async def run_fixtures(
    engine: Engine,
    store: FileStore,
    tokenizer: Tokenizer,
    cms: FakeCms | None = None,
    only: Sequence[str] = (),
) -> list[FileResult]:
    """Read every fixture fully on an in-process dev server on `engine` and `store`
    (whose `files` and `file_pages` should hold none of them yet). `only` limits
    the run to the fixtures with those names. A file's OCR batches share one
    child, as in the worker; code before T101 has one OCR job per file."""
    process = ocr.OcrProcess() if hasattr(ocr, "OcrProcess") else None
    clock = FakeClock(engine, store, ocr_process=process)
    server, placed = fixture_server(
        engine, store, cms if cms is not None else fake_cms(), clock
    )
    try:
        return await _read_fixtures(server, placed, engine, tokenizer, clock, only)
    finally:
        if process is not None:
            process.close()


async def _read_fixtures(
    server: GiuServer,
    placed: list[tuple[str, list[CourseItem]]],
    engine: Engine,
    tokenizer: Tokenizer,
    clock: FakeClock,
    only: Sequence[str],
) -> list[FileResult]:
    results = []
    async with Client(server) as client:
        for group, items in placed:
            for item in items:
                fixture = item.fixture
                if only and fixture.name not in only:
                    continue
                read = await read_fully(
                    client.call_tool,
                    {**COURSE, "contentId": item.content_id},
                    tokenizer,
                    clock.sleep,
                )
                stored = stored_documents(engine, item.url)
                markers = fixture.markers
                results.append(
                    FileResult(
                        fixture=fixture,
                        group=group,
                        read=read,
                        first=coverage(
                            stored, read.outputs[0] if read.outputs else "", markers
                        ),
                        final=coverage(stored, "\n".join(read.outputs), markers),
                    )
                )
    return results
