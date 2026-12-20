"""Reading an extracted file's pages for `read_file` (T039).

`FileReader` downloads a course file if needed (`FileDownloader`, T029), waits a
bounded time for the worker to extract it, then reads its pages from `file_pages`.
The clock and sleep are injectable so the wait can be tested without waiting.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy import Engine, func, select

from giu_cms_mcp.config import DownloadLimits
from giu_cms_mcp.store.download import FileDownloader
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.volume import FileStore

EXTRACTION_WAIT_SECONDS = 20.0
"""How long `read_file` waits for the worker before `still_processing` (T039 Q1)."""
POLL_SECONDS = 0.5
FINISHED = frozenset({"ready", "failed"})


@dataclass(frozen=True)
class FileState:
    """A file's extraction status: `queued`, `processing`, `ready` or `failed`."""

    status: str
    error: str | None
    """Why extraction failed (safe to show), when `status` is `failed`."""


@dataclass(frozen=True)
class StoredPage:
    page_no: int
    text: str
    ocr: bool
    has_images: bool


@dataclass(frozen=True)
class FileReader:
    """What `read_file` needs: the downloader, the database and the wait limits."""

    downloader: FileDownloader
    engine: Engine
    wait_seconds: float = EXTRACTION_WAIT_SECONDS
    poll_seconds: float = POLL_SECONDS
    clock: Callable[[], float] = field(default=time.monotonic)
    sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep)

    @classmethod
    def create(
        cls, engine: Engine, store: FileStore, limits: DownloadLimits | None = None
    ) -> "FileReader":
        return cls(FileDownloader(engine, store, limits), engine)

    async def wait_until_extracted(self, file_id: int) -> FileState:
        """The file's state once it is `ready` or `failed`, or its state when
        `wait_seconds` have passed, whichever comes first."""
        deadline = self.clock() + self.wait_seconds
        while True:
            state = await asyncio.to_thread(self._state, file_id)
            remaining = deadline - self.clock()
            if state.status in FINISHED or remaining <= 0:
                return state
            await self.sleep(min(self.poll_seconds, remaining))

    async def page_count(self, file_id: int, inner_path: str = "") -> int:
        """The number of pages stored for the file (`""`) or one of its inner files."""
        return await asyncio.to_thread(self._page_count, file_id, inner_path)

    async def pages(
        self, file_id: int, inner_path: str, first: int, last: int
    ) -> list[StoredPage]:
        """Pages `first` to `last` of the file or inner file, in order."""
        return await asyncio.to_thread(self._pages, file_id, inner_path, first, last)

    def _state(self, file_id: int) -> FileState:
        with self.engine.connect() as connection:
            row = connection.execute(
                select(files.c.status, files.c.error).where(files.c.id == file_id)
            ).one()
        return FileState(status=row.status, error=row.error)

    def _page_count(self, file_id: int, inner_path: str) -> int:
        with self.engine.connect() as connection:
            # Pages are numbered from 1 without gaps, so the last number is the count.
            count = connection.execute(
                select(func.coalesce(func.max(file_pages.c.page_no), 0)).where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.inner_path == inner_path,
                )
            ).scalar_one()
        return int(count)

    def _pages(
        self, file_id: int, inner_path: str, first: int, last: int
    ) -> list[StoredPage]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(
                    file_pages.c.page_no,
                    file_pages.c.text,
                    file_pages.c.ocr,
                    file_pages.c.has_images,
                )
                .where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.inner_path == inner_path,
                    file_pages.c.page_no.between(first, last),
                )
                .order_by(file_pages.c.page_no)
            ).all()
        return [StoredPage(**row._asdict()) for row in rows]
