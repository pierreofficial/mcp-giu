"""Downloading a course file to the volume (T029), without a database."""

import asyncio
import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fake_cms import FakeCms, Page
from tool_harness import fake_user, fixture, page_requests

from giu_cms_mcp.config import DownloadLimits
from giu_cms_mcp.parsers.course_page import parse_course_page
from giu_cms_mcp.store.download import (
    DownloadTimedOut,
    FileNotFound,
    FileTooLarge,
    Original,
    UnsupportedFile,
    _timeout_message,
    download_original,
    file_extension,
    find_item,
    item_file_url,
    upload_ids,
)
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.user_context import UserContext

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

URL = "/Uploads/70/2617/9001/GIU_2617_70_9001_20261130120000.pdf"
BODY = b"%PDF-fake " * 20_000  # 200 kB: several chunks


def download(
    fake_cms: FakeCms, store: FileStore, limits: DownloadLimits, url: str = URL
) -> Original:
    return asyncio.run(download_original(fake_user(fake_cms), url, store, limits))


def files_in(store: FileStore) -> list[Path]:
    """Every file under the store root, temporary ones included."""
    if not store.root.exists():
        return []
    return [path for path in store.root.rglob("*") if path.is_file()]


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "files")


def test_course_item_resolves_to_its_uploads_url() -> None:
    page = parse_course_page(fixture("normal", "course_page"))

    assert item_file_url(find_item(page, 5001)) == URL
    with pytest.raises(FileNotFound):
        find_item(page, 1)
    with pytest.raises(FileNotFound):
        item_file_url(find_item(page, 5004))  # an item without a file


def test_videos_are_refused_as_unsupported() -> None:
    page = parse_course_page(fixture("normal", "course_page"))

    with pytest.raises(UnsupportedFile) as refused:
        item_file_url(find_item(page, 5003))
    assert refused.value.code == "unsupported"


@pytest.mark.parametrize(
    ("url", "ext"),
    [
        (URL, "pdf"),
        ("/Uploads/70/2617/9001/Slides.PPTX", "pptx"),
        ("/Uploads/70/2617/9001/no-extension", ""),
        ("/Uploads/70/2617/9001/odd.ext with space", ""),
    ],
)
def test_file_extension(url: str, ext: str) -> None:
    assert file_extension(url) == ext


def test_upload_ids_are_course_season_week() -> None:
    assert upload_ids(URL) == (2617, 70, 9001)
    assert upload_ids("/Uploads/old-file.pdf") == (None, None, None)


def test_download_streams_the_file_to_originals(
    fake_cms: FakeCms, store: FileStore
) -> None:
    fake_cms.pages[URL] = Page(body=BODY, headers={"Content-Length": str(len(BODY))})

    original = download(fake_cms, store, DownloadLimits())

    sha256 = hashlib.sha256(BODY).hexdigest()
    assert original == Original(
        path=f"originals/{sha256}.pdf", size_bytes=len(BODY), sha256=sha256
    )
    assert store.read(f"originals/{sha256}.pdf") == BODY
    assert files_in(store) == [store.path(f"originals/{sha256}.pdf")]
    assert page_requests(fake_cms) == [f"https://cms.giu-uni.de{URL}"]


def test_a_too_large_content_length_is_refused_before_reading(
    fake_cms: FakeCms, store: FileStore
) -> None:
    fake_cms.pages[URL] = Page(body=BODY, headers={"Content-Length": str(len(BODY))})

    with pytest.raises(FileTooLarge) as refused:
        download(fake_cms, store, DownloadLimits(max_bytes=len(BODY) - 1))

    assert refused.value.code == "too_large"
    assert files_in(store) == []


def test_a_too_large_body_without_content_length_is_stopped_while_streaming(
    fake_cms: FakeCms, store: FileStore
) -> None:
    fake_cms.pages[URL] = Page(body=BODY)

    with pytest.raises(FileTooLarge):
        download(fake_cms, store, DownloadLimits(max_bytes=100_000))

    assert files_in(store) == []


def test_the_default_limit_is_100_mb_and_says_so(
    fake_cms: FakeCms, store: FileStore
) -> None:
    too_large = 100 * 1024 * 1024 + 1
    fake_cms.pages[URL] = Page(body=b"", headers={"Content-Length": str(too_large)})

    with pytest.raises(FileTooLarge) as refused:
        download(fake_cms, store, DownloadLimits())

    assert "larger than 100 MB" in str(refused.value)


def test_a_slow_download_is_stopped_at_the_time_limit(
    fake_cms: FakeCms, store: FileStore
) -> None:
    # Each 64 KiB read takes 0.2 s, so the 200 kB body needs about 0.8 s.
    fake_cms.pages[URL] = Page(
        body=BODY, headers={"Content-Type": "application/pdf"}, read_delay=0.2
    )

    with pytest.raises(DownloadTimedOut) as stopped:
        download(fake_cms, store, DownloadLimits(timeout_seconds=0.3))

    assert "longer than 0.3 seconds" in str(stopped.value)
    assert files_in(store) == []


def test_waiting_for_a_turn_at_the_cms_is_not_download_time(
    fake_cms: FakeCms, store: FileStore
) -> None:
    fake_cms.pages[URL] = Page(body=BODY)
    user = fake_user(fake_cms)

    @asynccontextmanager
    async def queued() -> AsyncIterator[Any]:
        async with user.cms_turn() as turn:

            async def get(*args: Any, **kwargs: Any) -> Any:
                await asyncio.sleep(0.4)
                return await turn.get(*args, **kwargs)

            yield SimpleNamespace(get=get, run=turn.run)

    waiting = cast(UserContext, SimpleNamespace(cms_turn=queued))
    limits = DownloadLimits(timeout_seconds=0.3)

    assert asyncio.run(
        download_original(waiting, URL, store, limits)
    ).size_bytes == len(BODY)


def test_the_default_time_limit_says_2_minutes() -> None:
    assert DownloadLimits().timeout_seconds == 120
    assert "longer than 2 minutes" in _timeout_message(DownloadLimits())


def test_a_missing_file_is_not_found(fake_cms: FakeCms, store: FileStore) -> None:
    with pytest.raises(FileNotFound):
        download(fake_cms, store, DownloadLimits())

    assert files_in(store) == []
