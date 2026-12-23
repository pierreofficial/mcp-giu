"""Downloading a course file into the shared store (T029), against Postgres and the
fake CMS."""

import asyncio
import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from sqlalchemy import Engine, select, text
from sqlalchemy.pool import QueuePool
from tool_harness import fake_user, fixture, page_requests

from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.rate_limiter import RateLimiter, waiting_allowed
from giu_cms_mcp.config import DownloadLimits, Secret
from giu_cms_mcp.parsers.course_page import parse_course_page
from giu_cms_mcp.store.download import (
    DownloadTimedOut,
    FileDownloader,
    FileTooLarge,
    StoredFile,
    UnsupportedFile,
)
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.volume import FileStore

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

URL = "/Uploads/70/2617/9001/GIU_2617_70_9001_20261130120000.pdf"
VIDEO = "/Uploads/70/2617/9001/GIU_2617_70_9001_20261130140000.mp4"
BODY = b"%PDF-fake " * 20_000  # 200 kB: several chunks
SHA256 = hashlib.sha256(BODY).hexdigest()
CMS_URL = f"https://cms.giu-uni.de{URL}"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "files")


@pytest.fixture
def cms(fake_cms: FakeCms) -> FakeCms:
    fake_cms.pages[URL] = Page(body=BODY, headers={"Content-Length": str(len(BODY))})
    return fake_cms


def downloads(fake_cms: FakeCms) -> list[str]:
    return [url for url in page_requests(fake_cms) if "/Uploads/" in url]


def files_in(store: FileStore) -> list[Path]:
    """Every file under the store root, temporary ones included."""
    if not store.root.exists():
        return []
    return [path for path in store.root.rglob("*") if path.is_file()]


def rows(engine: Engine) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    with engine.connect() as connection:
        file_rows = [dict(r._mapping) for r in connection.execute(select(files))]
        job_rows = [dict(r._mapping) for r in connection.execute(select(jobs))]
    return file_rows, job_rows


def test_a_course_item_is_downloaded_once_and_queued_for_extraction(
    engine: Engine, store: FileStore, cms: FakeCms
) -> None:
    page = parse_course_page(fixture("normal", "course_page"))
    downloader = FileDownloader(engine, store)

    stored = asyncio.run(downloader.ensure_course_file(fake_user(cms), page, 5001))

    path = f"originals/{SHA256}.pdf"
    assert stored == StoredFile(
        id=stored.id,
        url=URL,
        ext="pdf",
        size_bytes=len(BODY),
        sha256=SHA256,
        original_path=path,
        status="queued",
        downloaded=True,
    )
    assert store.read(path) == BODY
    assert files_in(store) == [store.path(path)]
    assert downloads(cms) == [CMS_URL]
    (file_row,), (job,) = rows(engine)
    assert file_row["url"] == URL
    assert (file_row["course_id"], file_row["season_id"], file_row["week_id"]) == (
        2617,
        70,
        9001,
    )
    assert (job["kind"], job["file_id"], job["status"]) == (
        "extract",
        stored.id,
        "queued",
    )
    assert job["payload"] == {"path": path}


def test_the_job_payload_has_no_cookie_or_credential(
    engine: Engine, store: FileStore, cms: FakeCms
) -> None:
    asyncio.run(FileDownloader(engine, store).ensure_file(fake_user(cms), URL))

    _, (job,) = rows(engine)
    payload = json.dumps(job["payload"]).lower()
    nt_hash = nt_hash_from_password(Secret(FAKE_PASSWORD)).get_secret_value()
    for secret in (FAKE_USERNAME, FAKE_PASSWORD, nt_hash, "cookie", "authorization"):
        assert secret.lower() not in payload
    assert set(job["payload"]) == {"path"}


def test_a_second_request_reuses_the_stored_file(
    engine: Engine, store: FileStore, cms: FakeCms
) -> None:
    downloader = FileDownloader(engine, store)
    first = asyncio.run(downloader.ensure_file(fake_user(cms), URL))

    # Another student, and another process: still no second download (D06).
    second = asyncio.run(
        FileDownloader(engine, store).ensure_file(fake_user(cms, "user-2"), URL)
    )

    assert second == StoredFile(**{**first.__dict__, "downloaded": False})
    assert downloads(cms) == [CMS_URL]
    file_rows, job_rows = rows(engine)
    assert (len(file_rows), len(job_rows)) == (1, 1)


@pytest.mark.parametrize("same_process", [True, False])
def test_concurrent_requests_for_a_new_file_download_it_once(
    engine: Engine, store: FileStore, cms: FakeCms, same_process: bool
) -> None:
    cms.pages[URL] = Page(body=BODY, read_delay=0.05)
    first = FileDownloader(engine, store)
    second = first if same_process else FileDownloader(engine, store)

    async def both() -> tuple[StoredFile, StoredFile]:
        return await asyncio.gather(
            first.ensure_file(fake_user(cms), URL),
            second.ensure_file(fake_user(cms, "user-2"), URL),
        )

    results = asyncio.run(both())

    assert sorted(result.downloaded for result in results) == [False, True]
    assert {result.id for result in results} == {results[0].id}
    assert downloads(cms) == [CMS_URL]
    file_rows, job_rows = rows(engine)
    assert (len(file_rows), len(job_rows)) == (1, 1)
    assert len(files_in(store)) == 1


def test_several_files_at_once_wait_without_holding_a_connection(
    engine: Engine, store: FileStore, cms: FakeCms
) -> None:
    urls = [URL.replace("20261130120000", f"2026113012000{n}") for n in range(6)]
    for url in urls:
        cms.pages[url] = Page(body=BODY + url.encode())
    now = 1000.0
    waiting_with: list[int] = []
    pool = cast(QueuePool, engine.pool)

    async def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds
        # Long enough for a download that has its allowance to finish meanwhile.
        await asyncio.sleep(0.05)
        waiting_with.append(pool.checkedout())

    limiter = RateLimiter(clock=lambda: now, async_sleep=sleep)
    for _ in range(10):
        limiter.acquire("user-1")
    downloader = FileDownloader(engine, store)
    user = fake_user(cms, rate_limiter=limiter)

    async def one(url: str) -> StoredFile:
        with waiting_allowed():
            return await downloader.ensure_file(user, url)

    async def run() -> list[StoredFile]:
        return await asyncio.gather(*(one(url) for url in urls))

    stored = asyncio.run(run())

    assert [file.url for file in stored] == urls
    assert len(downloads(cms)) == 6
    # Up to 6 files waited at a time; one downloading holds one connection.
    assert min(waiting_with) == 0
    assert max(waiting_with) <= 1


def test_a_file_that_was_stored_meanwhile_costs_no_allowance(
    engine: Engine, store: FileStore, cms: FakeCms
) -> None:
    limiter = RateLimiter(clock=lambda: 1000.0)
    user = fake_user(cms, rate_limiter=limiter)
    downloader = FileDownloader(engine, store)

    async def run() -> None:
        await asyncio.gather(
            downloader.ensure_file(user, URL), downloader.ensure_file(user, URL)
        )

    asyncio.run(run())

    assert downloads(cms) == [CMS_URL]
    assert limiter.available("user-1") == 9


@pytest.mark.parametrize("content_length", [True, False])
def test_a_file_over_the_limit_is_refused_and_leaves_nothing(
    engine: Engine, store: FileStore, cms: FakeCms, content_length: bool
) -> None:
    if not content_length:
        cms.pages[URL] = Page(body=BODY)
    downloader = FileDownloader(engine, store, DownloadLimits(max_bytes=100_000))

    with pytest.raises(FileTooLarge):
        asyncio.run(downloader.ensure_file(fake_user(cms), URL))

    assert rows(engine) == ([], [])
    assert files_in(store) == []


def test_a_download_over_the_time_limit_is_stopped_and_leaves_nothing(
    engine: Engine, store: FileStore, cms: FakeCms
) -> None:
    cms.pages[URL] = Page(body=BODY, read_delay=0.2)
    downloader = FileDownloader(engine, store, DownloadLimits(timeout_seconds=0.3))

    with pytest.raises(DownloadTimedOut):
        asyncio.run(downloader.ensure_file(fake_user(cms), URL))

    assert rows(engine) == ([], [])
    assert files_in(store) == []

    # The URL isn't stuck: a later request can still download it.
    cms.pages[URL] = Page(body=BODY)
    stored = asyncio.run(FileDownloader(engine, store).ensure_file(fake_user(cms), URL))
    assert stored.downloaded


def test_videos_are_refused_without_a_request(
    engine: Engine, store: FileStore, fake_cms: FakeCms
) -> None:
    with pytest.raises(UnsupportedFile):
        asyncio.run(
            FileDownloader(engine, store).ensure_file(fake_user(fake_cms), VIDEO)
        )

    assert fake_cms.requests == []
    assert rows(engine) == ([], [])
