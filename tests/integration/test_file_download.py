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
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.pool import QueuePool
from tool_harness import FakeCredentialSource, fake_user, fixture, page_requests

from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.rate_limiter import RateLimiter, waiting_allowed
from giu_cms_mcp.cms.session_pool import CmsCredentials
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
from giu_cms_mcp.store.volume import FileStore, PendingFile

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


def student_cms(pages: dict[str, bytes]) -> FakeCms:
    """The CMS for one student. A fake checks one NTLM login at a time, so students
    who log in at once each need their own."""
    nt_hash = nt_hash_from_password(Secret(FAKE_PASSWORD)).get_secret_value()
    fake = FakeCms(bytes.fromhex(nt_hash))
    for url, body in pages.items():
        fake.pages[url] = Page(body=body)
    return fake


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


def test_concurrent_requests_for_a_new_file_download_it_once(
    engine: Engine, store: FileStore, cms: FakeCms
) -> None:
    cms.pages[URL] = Page(body=BODY, read_delay=0.05)
    downloader = FileDownloader(engine, store)

    async def both() -> tuple[StoredFile, StoredFile]:
        return await asyncio.gather(
            downloader.ensure_file(fake_user(cms), URL),
            downloader.ensure_file(fake_user(cms, "user-2"), URL),
        )

    results = asyncio.run(both())

    assert sorted(result.downloaded for result in results) == [False, True]
    assert {result.id for result in results} == {results[0].id}
    assert downloads(cms) == [CMS_URL]
    file_rows, job_rows = rows(engine)
    assert (len(file_rows), len(job_rows)) == (1, 1)
    assert len(files_in(store)) == 1


def test_two_processes_downloading_the_same_new_file_share_one_row(
    engine: Engine, store: FileStore
) -> None:
    both_downloading = asyncio.Barrier(2)
    fakes = [student_cms({URL: BODY}) for _ in range(2)]

    class Source(FakeCredentialSource):
        async def credentials(self, user_id: str) -> CmsCredentials:
            await both_downloading.wait()
            return await super().credentials(user_id)

    async def one(fake: FakeCms) -> StoredFile:
        user = fake_user(fake, source=Source())
        return await FileDownloader(engine, store).ensure_file(user, URL)

    async def both() -> tuple[StoredFile, StoredFile]:
        async with asyncio.timeout(10):
            return await asyncio.gather(one(fakes[0]), one(fakes[1]))

    results = asyncio.run(both())

    assert [downloads(fake) for fake in fakes] == [[CMS_URL], [CMS_URL]]
    assert sorted(result.downloaded for result in results) == [False, True]
    assert {result.id for result in results} == {results[0].id}
    file_rows, job_rows = rows(engine)
    assert (len(file_rows), len(job_rows)) == (1, 1)
    assert files_in(store) == [store.path(results[0].original_path)]


def test_more_downloads_than_the_pool_has_connections_all_succeed(
    engine: Engine, store: FileStore
) -> None:
    # The credentials come from the same pool, as the vault's do (T153).
    small = create_engine(engine.url, pool_size=1, max_overflow=0, pool_timeout=5)

    def query() -> None:
        with small.connect() as connection:
            connection.execute(text("SELECT 1"))

    class Source(FakeCredentialSource):
        async def credentials(self, user_id: str) -> CmsCredentials:
            await asyncio.to_thread(query)
            return await super().credentials(user_id)

    urls = [URL.replace("20261130120000", f"2026113012000{n}") for n in range(4)]
    downloader = FileDownloader(small, store)

    async def one(url: str) -> StoredFile:
        fake = student_cms({url: BODY + url.encode()})
        return await downloader.ensure_file(fake_user(fake, source=Source()), url)

    async def run() -> list[StoredFile]:
        return await asyncio.gather(*(one(url) for url in urls))

    try:
        stored = asyncio.run(run())
    finally:
        small.dispose()

    assert [file.url for file in stored] == urls
    assert all(file.downloaded for file in stored)


def test_content_already_on_the_volume_is_not_replaced(
    engine: Engine, store: FileStore, cms: FakeCms
) -> None:
    other = URL.replace("20261130120000", "20261130120001")
    cms.pages[other] = Page(body=BODY)
    downloader = FileDownloader(engine, store)
    first = asyncio.run(downloader.ensure_file(fake_user(cms), URL))
    written = store.path(first.original_path).stat()

    second = asyncio.run(downloader.ensure_file(fake_user(cms), other))

    assert second.downloaded
    assert (second.original_path, second.size_bytes) == (
        first.original_path,
        first.size_bytes,
    )
    assert files_in(store) == [store.path(first.original_path)]
    now = store.path(first.original_path).stat()
    assert (now.st_ino, now.st_mtime_ns) == (written.st_ino, written.st_mtime_ns)


def test_a_rename_that_loses_to_another_process_still_stores_the_file(
    engine: Engine,
    store: FileStore,
    cms: FakeCms,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # What the SMB share does when two processes rename to the same name (D15).
    def lose(pending: PendingFile, relative: str) -> Path:
        store.path(relative).write_bytes(BODY)
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(PendingFile, "commit", lose)

    stored = asyncio.run(FileDownloader(engine, store).ensure_file(fake_user(cms), URL))

    assert stored.downloaded
    assert files_in(store) == [store.path(stored.original_path)]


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
    # A file waits at every sample, so one that held a connection would keep it above 0.
    assert min(waiting_with) == 0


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
    cms.pages[URL] = Page(
        body=BODY, headers={"Content-Type": "application/pdf"}, read_delay=0.2
    )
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
