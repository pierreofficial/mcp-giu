"""Download a course file into the shared file store and queue its extraction (T029).

Only the web process talks to the CMS (D09). When a file isn't in `files` yet, it is
downloaded once, for everyone (D06), with the calling student's CMS session:

1. the item's `/Uploads/...` URL comes from the course page (`contentId`);
2. a URL already in `files` is not downloaded again;
3. the body is streamed to a temporary file on the volume while its size and
   `sha256` are counted, then renamed to `originals/<sha256>.<ext>` unless that
   content is already there; the original is kept there after extraction (D12);
4. a file over the size limit or a download over the time limit is refused, and
   nothing partial is left on the volume;
5. the `files` row and an `extract` job whose payload is the volume path only are
   inserted in one transaction. No cookie or credential is ever in a payload.

Two requests for the same new URL in this process download it once: the second waits
on a per-URL lock. Two processes can both download it; `files.url` is unique, so the
second to finish uses the first's row and queues nothing.

No database connection is held during a download (T153). `cms_get` needs one itself, to
read the student's credentials, so downloads that kept theirs could use up the pool and
then all wait for each other.

Videos (`/Uploads/` MP4, MKV, WMV...) are never downloaded: `read_file` returns their
link only (T039, user decision). Asked for one, the downloader raises `UnsupportedFile`.
"""

import asyncio
import contextlib
import hashlib
import logging
import re
import threading
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import requests
from sqlalchemy import Connection, Engine, select
from sqlalchemy.dialects.postgresql import insert

from giu_cms_mcp.cms.session_pool import Allowance
from giu_cms_mcp.config import DownloadLimits
from giu_cms_mcp.parsers.course_page import ContentItem, CoursePage
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import queue_job
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.user_context import UserContext

logger = logging.getLogger(__name__)

ORIGINALS = "originals"
CHUNK_BYTES = 64 * 1024
UPLOADS_PREFIX = "/Uploads/"
VIDEO_EXTENSIONS = frozenset(
    {"3gp", "avi", "flv", "m4v", "mkv", "mov", "mp4", "mpeg", "mpg", "webm", "wmv"}
)

# `/Uploads/{seasonId}/{courseId}/{weekId}/...` (docs/engineering/cms-reference.md).
_UPLOAD_IDS = re.compile(r"^/Uploads/([0-9]{1,9})/([0-9]{1,9})/([0-9]{1,9})/")
_EXTENSION = re.compile(r"[a-z0-9]{1,10}")
_MEGABYTE = 1024 * 1024


class FileDownloadError(Exception):
    """A file couldn't be downloaded. The message is safe to show the student.

    `code` is the design system's error code a tool should use.
    """

    code = "cms_unavailable"


class FileNotFound(FileDownloadError):
    """No such content item, the item has no file, or the CMS has no such file."""

    code = "not_found"


class UnsupportedFile(FileDownloadError):
    """A file the server doesn't download: a video."""

    code = "unsupported"


class FileTooLarge(FileDownloadError):
    code = "too_large"


class DownloadTimedOut(FileDownloadError):
    code = "cms_unavailable"


@dataclass(frozen=True)
class StoredFile:
    """A file's row in `files`."""

    id: int
    url: str
    ext: str
    size_bytes: int
    sha256: str
    original_path: str
    """The kept original, relative to the file store root."""
    status: str
    """`queued`, `processing`, `ready` or `failed`."""
    downloaded: bool
    """True if this call downloaded the file, False if it was already stored."""


def find_item(page: CoursePage, content_id: int) -> ContentItem:
    """The item `content_id` on the course page. Raises `FileNotFound`."""
    for week in page.weeks:
        for item in week.items:
            if item.content_id == content_id:
                return item
    raise FileNotFound(f"Content {content_id} is not on this course page.")


def item_file_url(item: ContentItem) -> str:
    """The `/Uploads/...` URL of the item's file.

    Raises `UnsupportedFile` for a video and `FileNotFound` for an item without a file.
    """
    if item.video_url is not None or file_extension(item.file_url or "") in (
        VIDEO_EXTENSIONS
    ):
        raise UnsupportedFile(_VIDEO_MESSAGE)
    if item.file_url is None:
        raise FileNotFound(f"Content {item.content_id} has no file to read.")
    return item.file_url


def file_extension(url: str) -> str:
    """The URL's file extension in lower case, or `''` if it has none we can use."""
    name = url.rsplit("/", 1)[-1]
    if "." not in name:
        return ""
    ext = name.rsplit(".", 1)[-1].lower()
    return ext if _EXTENSION.fullmatch(ext) else ""


def is_video(item: ContentItem) -> bool:
    """Whether `item` is a video: a video link, or a file with a video extension."""
    return item.video_url is not None or (
        file_extension(item.file_url or "") in VIDEO_EXTENSIONS
    )


def upload_ids(url: str) -> tuple[int | None, int | None, int | None]:
    """`(course_id, season_id, week_id)` from an `/Uploads/{season}/{course}/{week}/`
    URL, or Nones when the URL doesn't have that form. Reused content keeps the IDs
    of the course and season it was first uploaded to."""
    match = _UPLOAD_IDS.match(url)
    if match is None:
        return None, None, None
    season, course, week = (int(part) for part in match.groups())
    return course, season, week


_VIDEO_MESSAGE = (
    "Videos aren't downloaded or read; open the video's link in the CMS instead."
)


@dataclass(frozen=True)
class Original:
    """A downloaded original on the volume."""

    path: str
    """`originals/<sha256>.<ext>`, relative to the file store root."""
    size_bytes: int
    sha256: str


@dataclass
class _UrlLock:
    lock: asyncio.Lock
    users: int = 0


class FileDownloader:
    """Downloads course files into the shared store. Keep one per process, so
    concurrent requests for a URL share its lock."""

    def __init__(
        self,
        engine: Engine,
        store: FileStore,
        limits: DownloadLimits | None = None,
    ) -> None:
        self._engine = engine
        self._store = store
        self._limits = limits or DownloadLimits()
        self._locks: dict[str, _UrlLock] = {}

    @property
    def limits(self) -> DownloadLimits:
        return self._limits

    @property
    def store(self) -> FileStore:
        return self._store

    async def ensure_course_file(
        self, user: UserContext, page: CoursePage, content_id: int
    ) -> StoredFile:
        """The stored file of item `content_id` on `page`, downloaded if needed.

        `page` must have been fetched with `user`'s session. See `ensure_file`.
        """
        return await self.ensure_file(user, item_file_url(find_item(page, content_id)))

    async def ensure_file(self, user: UserContext, url: str) -> StoredFile:
        """The stored file for `url` (`/Uploads/...`), downloaded with `user`'s
        session and queued for extraction if it isn't stored yet.

        Raises `UnsupportedFile` (videos), `FileNotFound` (the CMS has no such file),
        `FileTooLarge`, `DownloadTimedOut`, `FileDownloadError` (other HTTP errors),
        and the CMS errors of `UserContext.cms_get` (`CmsAuthError`,
        `RateLimitedError`, `requests.RequestException`).
        """
        if not url.startswith(UPLOADS_PREFIX) or "?" in url or "#" in url:
            raise ValueError("url must be an /Uploads/ path without a query")
        if file_extension(url) in VIDEO_EXTENSIONS:
            raise UnsupportedFile(_VIDEO_MESSAGE)
        stored = await asyncio.to_thread(self._lookup, url)
        if stored is not None:
            return stored
        # The student's rate limit comes first (T143): waiting for it under the lock
        # would keep other students waiting for this file.
        async with user.cms_allowance() as allowance, self._url_lock(url):
            stored = await asyncio.to_thread(self._lookup, url)
            if stored is not None:
                return stored
            original = await download_original(
                user, url, self._store, self._limits, allowance=allowance
            )
            return await asyncio.to_thread(self._insert, url, original)

    @contextlib.asynccontextmanager
    async def _url_lock(self, url: str) -> AsyncIterator[None]:
        entry = self._locks.setdefault(url, _UrlLock(asyncio.Lock()))
        entry.users += 1
        try:
            async with entry.lock:
                yield
        finally:
            entry.users -= 1
            if entry.users == 0:
                del self._locks[url]

    def _lookup(self, url: str) -> StoredFile | None:
        with self._engine.connect() as connection:
            return _select_file(connection, url)

    def _insert(self, url: str, original: Original) -> StoredFile:
        with self._engine.begin() as connection:
            stored = _insert_file(connection, url, original)
        if stored.downloaded:
            logger.info(
                "Downloaded file %d (%d bytes); extract job queued",
                stored.id,
                stored.size_bytes,
            )
        return stored


async def download_original(
    user: UserContext,
    url: str,
    store: FileStore,
    limits: DownloadLimits,
    *,
    allowance: Allowance | None = None,
) -> Original:
    """Stream `url` with `user`'s CMS session to `originals/` on the volume.

    The bytes go to a temporary file, renamed to `originals/<sha256>.<ext>` only when
    the download is complete. A file over `limits.max_bytes` (by its Content-Length,
    before reading, or while reading) raises `FileTooLarge`; a body still arriving
    `limits.timeout_seconds` after the CMS answered is stopped and raises
    `DownloadTimedOut`, so waiting for a turn at the CMS doesn't count. On any error
    nothing is left on the volume. This doesn't touch the database; use
    `FileDownloader.ensure_file`.
    """
    response = await user.cms_get(url, stream=True, allowance=allowance)
    deadline = time.monotonic() + limits.timeout_seconds
    return await asyncio.to_thread(_save, response, url, store, limits, deadline)


def _save(
    response: requests.Response,
    url: str,
    store: FileStore,
    limits: DownloadLimits,
    deadline: float,
) -> Original:
    with contextlib.closing(response):
        if response.status_code == 404:
            raise FileNotFound("The CMS doesn't have this file.")
        if response.status_code != 200:
            raise FileDownloadError("The CMS didn't send the file. Try again later.")
        length = _content_length(response)
        if length is not None and length > limits.max_bytes:
            raise FileTooLarge(_too_large_message(limits))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DownloadTimedOut(_timeout_message(limits))
        # A read can block for the client's socket timeout; closing the response at
        # the deadline ends it, and the checks below report the timeout.
        timed_out = threading.Event()

        def stop() -> None:
            timed_out.set()
            response.close()

        watchdog = threading.Timer(remaining, stop)
        watchdog.daemon = True
        watchdog.start()
        try:
            with store.create(ORIGINALS) as pending:
                digest = hashlib.sha256()
                size = 0
                try:
                    for chunk in response.iter_content(CHUNK_BYTES):
                        if timed_out.is_set() or time.monotonic() > deadline:
                            raise DownloadTimedOut(_timeout_message(limits))
                        size += len(chunk)
                        if size > limits.max_bytes:
                            raise FileTooLarge(_too_large_message(limits))
                        digest.update(chunk)
                        pending.file.write(chunk)
                except FileDownloadError:
                    raise
                except Exception:
                    if timed_out.is_set():
                        raise DownloadTimedOut(_timeout_message(limits)) from None
                    raise
                # A response closed at the deadline can end like a complete one.
                if timed_out.is_set() or time.monotonic() > deadline:
                    raise DownloadTimedOut(_timeout_message(limits))
                if length is not None and _identity(response) and size != length:
                    raise FileDownloadError(
                        "The CMS sent an incomplete file. Try again later."
                    )
                sha256 = digest.hexdigest()
                ext = file_extension(url)
                path = f"{ORIGINALS}/{sha256}.{ext}" if ext else f"{ORIGINALS}/{sha256}"
                # The name is the content's hash, so a file there has the same bytes.
                # On the SMB share, replacing it can fail while the worker reads it or
                # another process writes it (D15).
                target = store.path(path)
                if not target.exists():
                    try:
                        pending.commit(path)
                    except OSError:
                        if not target.exists():
                            raise
        finally:
            watchdog.cancel()
    return Original(path=path, size_bytes=size, sha256=sha256)


def _select_file(connection: Connection, url: str) -> StoredFile | None:
    row = connection.execute(
        select(
            files.c.id,
            files.c.url,
            files.c.ext,
            files.c.size_bytes,
            files.c.sha256,
            files.c.original_path,
            files.c.status,
        ).where(files.c.url == url)
    ).one_or_none()
    if row is None:
        return None
    return StoredFile(**row._asdict(), downloaded=False)


def _insert_file(connection: Connection, url: str, original: Original) -> StoredFile:
    course_id, season_id, week_id = upload_ids(url)
    ext = file_extension(url)
    row = connection.execute(
        insert(files)
        .values(
            url=url,
            course_id=course_id,
            season_id=season_id,
            week_id=week_id,
            ext=ext,
            size_bytes=original.size_bytes,
            sha256=original.sha256,
            original_path=original.path,
        )
        .on_conflict_do_nothing(index_elements=[files.c.url])
        .returning(files.c.id, files.c.status)
    ).one_or_none()
    if row is None:
        # Another process stored it meanwhile: keep its row and its job.
        existing = _select_file(connection, url)
        assert existing is not None
        return existing
    queue_job(
        connection, kind="extract", file_id=row.id, payload={"path": original.path}
    )
    return StoredFile(
        id=row.id,
        url=url,
        ext=ext,
        size_bytes=original.size_bytes,
        sha256=original.sha256,
        original_path=original.path,
        status=row.status,
        downloaded=True,
    )


def _content_length(response: requests.Response) -> int | None:
    value = response.headers.get("Content-Length")
    if value is None or not value.strip().isdigit():
        return None
    return int(value)


def _identity(response: requests.Response) -> bool:
    encoding = response.headers.get("Content-Encoding", "")
    return encoding.strip().lower() in ("", "identity")


def _too_large_message(limits: DownloadLimits) -> str:
    return (
        f"This file is larger than {_size_label(limits.max_bytes)}, the limit for "
        "reading a file. Open it in the CMS instead."
    )


def _timeout_message(limits: DownloadLimits) -> str:
    return (
        f"Downloading the file from the CMS took longer than "
        f"{_duration_label(limits.timeout_seconds)}, so it was stopped. "
        "Try again later."
    )


def _size_label(size: int) -> str:
    if size >= _MEGABYTE and size % _MEGABYTE == 0:
        return f"{size // _MEGABYTE} MB"
    return f"{size} bytes"


def _duration_label(seconds: float) -> str:
    if seconds >= 60 and seconds % 60 == 0:
        minutes = int(seconds // 60)
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"{seconds:g} seconds"
