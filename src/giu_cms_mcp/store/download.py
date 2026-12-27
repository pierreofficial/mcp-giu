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

`load_file` is the same for a file of a whole course being loaded (T163): it uses the
student's allowance for loading, skips a file another request is downloading, and its
extraction runs after everything students wait for. A failed download is remembered in
this process (`DownloadFailure`), so loading tries a temporary one again only
`MAX_ATTEMPTS` times, `RETRY_SECONDS` apart, and a permanent one never. A student's own
`read_file` always tries.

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
from collections.abc import AsyncIterator, Callable, Collection, Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import requests
from sqlalchemy import Connection, Engine, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from giu_cms_mcp.cms.background import CmsTurn
from giu_cms_mcp.cms.error_page import NotFound
from giu_cms_mcp.cms.session_pool import Allowance
from giu_cms_mcp.config import DownloadLimits
from giu_cms_mcp.parsers.course_page import ContentItem, CoursePage
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import (
    JOB_PRIORITY,
    LOADING_OCR_PRIORITY,
    LOADING_PRIORITY,
    jobs,
    queue_job,
    raise_loading_job,
)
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

MAX_ATTEMPTS = 3
"""How often loading tries a file whose download fails for a temporary reason."""
RETRY_SECONDS = 300.0
"""How long loading waits before it tries such a file again."""
LARGE_FILE_BYTES = 10 * _MEGABYTE
"""Loading leaves a larger file until the course's other files are stored."""
MAX_REMEMBERED = 2000
"""Failed downloads kept in memory; the oldest are dropped."""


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


class FileBusy(Exception):
    """Another request is downloading the file."""


class LargeFilePutOff(Exception):
    """The file is over `LARGE_FILE_BYTES`: load the smaller ones first."""


@dataclass(frozen=True)
class DownloadFailure:
    """Why a file couldn't be downloaded, as far as this process remembers."""

    message: str
    permanent: bool
    """Trying again won't help: no such file, or too large."""
    attempts: int
    retry_at: float
    """When loading may try again, on the downloader's clock."""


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
    error: str | None = None
    """Why its text couldn't be read; only set by `FileReader.stored_files`."""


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


_PERMANENT = (FileNotFound, UnsupportedFile, FileTooLarge)
_NOT_FOUND_MESSAGE = "The CMS doesn't have this file."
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
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._engine = engine
        self._store = store
        self._limits = limits or DownloadLimits()
        self._locks: dict[str, _UrlLock] = {}
        self._clock = clock
        self._failures: dict[str, DownloadFailure] = {}
        self._large: set[str] = set()
        self._claimed: set[str] = set()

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
        stored = await asyncio.to_thread(self._lookup, url, asked=True)
        if stored is not None:
            return stored
        # The student's rate limit comes first (T143): waiting for it under the lock
        # would keep other students waiting for this file.
        async with user.cms_allowance() as allowance, self._url_lock(url):
            stored = await asyncio.to_thread(self._lookup, url, asked=True)
            if stored is not None:
                return stored
            with self._remember(url):
                original = await download_original(
                    user, url, self._store, self._limits, allowance=allowance
                )
            return await asyncio.to_thread(self._insert, url, original)

    async def load_file(
        self,
        user: UserContext,
        url: str,
        *,
        asked: bool = False,
        put_off_large: bool = False,
    ) -> StoredFile:
        """`ensure_file` for a file of a whole course being loaded (T163).

        `asked` says a student is waiting for its text. Also raises `FileBusy` when
        another request is downloading it, `LargeFilePutOff` (once per file, with
        `put_off_large`), and what `UserContext.cms_turn` raises.
        """
        async with user.loading_allowance() as allowance:
            if self.is_busy(url):
                raise FileBusy()
            # Claimed while it waits for its turn, so classmates load other files. A
            # student's own read doesn't look at the claim: it goes first.
            self._claimed.add(url)
            try:
                stored = await asyncio.to_thread(self._lookup, url, asked=asked)
                if stored is not None:
                    return stored
                async with user.cms_turn() as turn:
                    if url in self._locks:
                        raise FileBusy()
                    async with self._url_lock(url):
                        return await self._load(
                            turn, url, allowance, asked, put_off_large
                        )
            finally:
                self._claimed.discard(url)

    async def _load(
        self,
        turn: CmsTurn,
        url: str,
        allowance: Allowance,
        asked: bool,
        put_off_large: bool,
    ) -> StoredFile:
        stored = await asyncio.to_thread(self._lookup, url, asked=asked)
        if stored is not None:
            return stored
        with self._remember(url):
            try:
                original = await _download(
                    turn,
                    url,
                    self._store,
                    self._limits,
                    allowance=allowance,
                    put_off_over=LARGE_FILE_BYTES if put_off_large else None,
                )
            except LargeFilePutOff:
                self._large.add(url)
                raise
        return await asyncio.to_thread(self._insert, url, original, loading=not asked)

    def raise_stored(self, urls: Collection[str]) -> None:
        """Read these stored files before the others of a course being loaded: a
        student asks about them (T163). Synchronous, like `retry_failed`."""
        with self._engine.begin() as connection:
            ids = connection.scalars(
                select(files.c.id).where(
                    files.c.url.in_(urls), files.c.status.in_(("queued", "processing"))
                )
            ).all()
            for file_id in ids:
                raise_loading_job(connection, file_id)

    def retry_failed(self, urls: Collection[str]) -> int:
        """Queue the files of `urls` again whose extraction failed for a reason that
        may pass (T163). Synchronous: callers run it in a thread."""
        with self._engine.begin() as connection:
            return _requeue_failed(connection, urls)

    def is_busy(self, url: str) -> bool:
        """Whether a request of this process is downloading `url`, or about to."""
        return url in self._locks or url in self._claimed

    def is_large(self, url: str) -> bool:
        """Whether loading put `url` off because of its size."""
        return url in self._large

    def failure(self, url: str) -> DownloadFailure | None:
        """Why `url` couldn't be downloaded the last time, if it couldn't."""
        return self._failures.get(url)

    def may_load(self, url: str) -> bool:
        """Whether loading may try `url` now, after what happened to it before."""
        failure = self._failures.get(url)
        return failure is None or (
            not failure.permanent
            and failure.attempts < MAX_ATTEMPTS
            and self._clock() >= failure.retry_at
        )

    @contextlib.contextmanager
    def _remember(self, url: str) -> Iterator[None]:
        """Record why the download in the block failed, or that it worked."""
        try:
            yield
        except FileDownloadError as error:
            self._failed(url, str(error), isinstance(error, _PERMANENT))
            raise
        except requests.RequestException:
            self._failed(url, "The CMS didn't answer.", False)
            raise
        self._failures.pop(url, None)
        self._large.discard(url)

    def _failed(self, url: str, message: str, permanent: bool) -> None:
        before = self._failures.pop(url, None)
        self._failures[url] = DownloadFailure(
            message=message,
            permanent=permanent,
            attempts=1 if before is None else before.attempts + 1,
            retry_at=self._clock() + RETRY_SECONDS,
        )
        if len(self._failures) > MAX_REMEMBERED:
            del self._failures[next(iter(self._failures))]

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

    def _lookup(self, url: str, *, asked: bool) -> StoredFile | None:
        with self._engine.begin() as connection:
            stored = _select_file(connection, url)
            if stored is not None and asked:
                raise_loading_job(connection, stored.id)
        return stored

    def _insert(
        self, url: str, original: Original, *, loading: bool = False
    ) -> StoredFile:
        with self._engine.begin() as connection:
            stored = _insert_file(connection, url, original, loading=loading)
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
    async with user.cms_turn() as turn:
        return await _download(turn, url, store, limits, allowance=allowance)


async def _download(
    turn: CmsTurn,
    url: str,
    store: FileStore,
    limits: DownloadLimits,
    *,
    allowance: Allowance | None = None,
    put_off_over: int | None = None,
) -> Original:
    try:
        response = await turn.get(url, stream=True, allowance=allowance)
    except NotFound:
        raise FileNotFound(_NOT_FOUND_MESSAGE) from None
    deadline = time.monotonic() + limits.timeout_seconds
    return await turn.run(_save, response, url, store, limits, deadline, put_off_over)


def _save(
    response: requests.Response,
    url: str,
    store: FileStore,
    limits: DownloadLimits,
    deadline: float,
    put_off_over: int | None = None,
) -> Original:
    with contextlib.closing(response):
        if response.status_code == 404:
            raise FileNotFound(_NOT_FOUND_MESSAGE)
        if response.status_code != 200:
            raise FileDownloadError("The CMS didn't send the file. Try again later.")
        length = _content_length(response)
        if length is not None and length > limits.max_bytes:
            raise FileTooLarge(_too_large_message(limits))
        if length is not None and put_off_over is not None and length > put_off_over:
            raise LargeFilePutOff()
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


def _insert_file(
    connection: Connection, url: str, original: Original, *, loading: bool = False
) -> StoredFile:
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
    payload: dict[str, Any] = {"path": original.path}
    if loading:
        payload["ocr_priority"] = LOADING_OCR_PRIORITY
    queue_job(
        connection,
        kind="extract",
        file_id=row.id,
        payload=payload,
        priority=LOADING_PRIORITY if loading else JOB_PRIORITY["extract"],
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


# Failures of an extraction that may not happen again. The others name a fault of the
# file itself, or a file that stopped the worker several times.
_MAY_PASS = or_(
    files.c.error.like("Unexpected error (%"),
    files.c.error == "The original file is missing from the file store.",
)


def _requeue_failed(connection: Connection, urls: Collection[str]) -> int:
    """Queue an extraction again for each file of `urls` whose extraction or OCR failed
    fewer than `MAX_ATTEMPTS` times, the last time `RETRY_SECONDS` ago or longer."""
    if not urls:
        return 0
    failures = (
        select(
            jobs.c.file_id,
            func.count().label("count"),
            func.max(jobs.c.locked_at).label("last"),
        )
        .where(
            jobs.c.kind.in_(("extract", "ocr")),
            jobs.c.status == "failed",
            # A failed OCR batch fails the file's other batches, which never ran.
            jobs.c.locked_at.is_not(None),
        )
        .group_by(jobs.c.file_id)
        .subquery()
    )
    rows = connection.execute(
        update(files)
        .where(
            files.c.url.in_(urls),
            files.c.status == "failed",
            _MAY_PASS,
            files.c.id == failures.c.file_id,
            failures.c.count < MAX_ATTEMPTS,
            failures.c.last < func.now() - timedelta(seconds=RETRY_SECONDS),
        )
        .values(status="queued", error=None)
        .returning(files.c.id, files.c.original_path)
    ).all()
    for row in rows:
        queue_job(
            connection,
            kind="extract",
            file_id=row.id,
            payload={"path": row.original_path, "ocr_priority": LOADING_OCR_PRIORITY},
            priority=LOADING_PRIORITY,
        )
    return len(rows)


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
