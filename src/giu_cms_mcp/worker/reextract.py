"""Reads stored files again after the text extraction changed (T144, D14 decision 4).

`files.extraction_version` says which version read a file. When the worker has no job,
it takes the newest file with an older version and reads its kept original again, one
file each time it is idle, so a new file waits for at most the one in progress. The
CMS is never asked.

- A `ready` file stays `ready` and readable: its pages are read in memory, and those
  that changed are replaced in one transaction with the search index (a generated
  column) and `text_sha256`. A page whose text didn't change keeps its rendered image.
  OCR for the other pages runs as `ocr` jobs after everything else
  (`BACKGROUND_PRIORITY`), and `read_file` names those pages as still being read.
- A page whose text didn't change keeps its OCR'd text too, and OCR isn't repeated for
  it, unless the file was read before `OCR_VERSION`. Then its scanned pages and
  pictures are read again by the same kind of jobs (T160).
- OCR text a page already has stays until there is a new one, and for good if OCR fails,
  finds nothing or runs out of time. The jobs' entries for these pages are marked
  `renew`, and `read_file` doesn't name them.
- A `failed` file has nothing to keep: it gets a normal `extract` job, also last in
  the queue.

A `ready` file gets the new version before it is read. If reading it fails, or stops
the worker, it keeps the text it has and isn't tried again in a loop.
"""

import logging
import time
from collections.abc import Callable
from typing import Any, NamedTuple

from sqlalchemy import Connection, Engine, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from giu_cms_mcp.extract import EXTRACTION_VERSION, OCR_VERSION, Page
from giu_cms_mcp.extract.embedded import (
    IMAGE_TEXT,
    LIMIT_REACHED,
    picture_texts,
    stored_image_text,
    with_section,
)
from giu_cms_mcp.extract.image import IMAGE_EXTENSIONS
from giu_cms_mcp.store.files import (
    PAGE_NOT_READ,
    file_pages,
    files,
    page_text_sha256,
)
from giu_cms_mcp.store.jobs import BACKGROUND_PRIORITY, jobs, queue_job
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.errors import safe_error
from giu_cms_mcp.worker.extract import ocr_batches, page_count, read_original

# The types whose text or hints changed since version 0. Version 2 changed only PDFs
# (and ZIPs with PDFs in them), but a file of another type can still be at version 0,
# and `store.reader` expects lecture images only of files at the current version.
# Reading an unchanged file again writes nothing but its version. Image files are here
# for their OCR text (`OCR_VERSION`).
CHANGED_TYPES = (
    "docx",
    "ipynb",
    "pdf",
    "pptx",
    "text",
    "zip",
    *sorted(IMAGE_EXTENSIONS),
)
# With no file left, how long until the next look: the previous image may still add
# files while a deployment replaces it, and a file may have been busy.
RECHECK_SECONDS = 10 * 60
# How long after the worker starts: during a deployment the previous image still runs
# for a short time, and would read some of the queued pages with its own, older OCR.
START_DELAY_SECONDS = 2 * 60

logger = logging.getLogger(__name__)


class OutdatedFile(NamedTuple):
    id: int
    ext: str
    original_path: str
    status: str
    extraction_version: int


class Reextraction:
    """Reads one outdated file again per call of `run_next`."""

    def __init__(
        self,
        engine: Engine,
        store: FileStore,
        clock: Callable[[], float] = time.monotonic,
        start_delay: float = 0,
    ) -> None:
        self._engine = engine
        self._store = store
        self._clock = clock
        self._next_check: float | None = clock() + start_delay

    def run_next(self) -> bool:
        """Returns whether there was a file to read or queue."""
        if self._next_check is not None and self._clock() < self._next_check:
            return False
        try:
            file = take_outdated(self._engine)
            if file is not None and file.status == "ready":
                read_again(self._engine, self._store, file)
        # The file keeps the text it has; it must not stop the jobs.
        except Exception as exc:  # noqa: BLE001
            logger.warning("reextraction_failed", extra={"error": safe_error(exc)})
            return True
        self._next_check = self._clock() + RECHECK_SECONDS if file is None else None
        return file is not None


def take_outdated(engine: Engine) -> OutdatedFile | None:
    """The newest outdated file with no `extract` or `ocr` job waiting: a `ready` one
    is given the new version, a `failed` one an `extract` job."""
    busy = (
        select(jobs.c.id)
        .where(
            jobs.c.file_id == files.c.id,
            jobs.c.kind.in_(("extract", "ocr")),
            jobs.c.status.in_(("queued", "running")),
        )
        .exists()
    )
    with engine.begin() as connection:
        row = connection.execute(
            select(
                files.c.id,
                files.c.ext,
                files.c.original_path,
                files.c.status,
                files.c.extraction_version,
            )
            .where(
                files.c.extraction_version < EXTRACTION_VERSION,
                files.c.ext.in_(CHANGED_TYPES),
                files.c.status.in_(("ready", "failed")),
                ~busy,
            )
            .order_by(files.c.id.desc())
            .limit(1)
            .with_for_update(skip_locked=True)
        ).one_or_none()
        if row is None:
            return None
        file = OutdatedFile(*row)
        if file.status == "ready":
            connection.execute(
                update(files)
                .where(files.c.id == file.id)
                .values(extraction_version=EXTRACTION_VERSION)
            )
        else:
            queue_job(
                connection,
                kind="extract",
                file_id=file.id,
                payload={
                    "path": file.original_path,
                    "ocr_priority": BACKGROUND_PRIORITY,
                },
                priority=BACKGROUND_PRIORITY,
            )
    return file


def read_again(engine: Engine, store: FileStore, file: OutdatedFile) -> None:
    """Replace the pages of a `ready` file that its kept original now gives other text
    or hints for, and queue OCR for them. The OCR text of the other pages is renewed if
    the file was read before `OCR_VERSION`."""
    renew_ocr = file.extraction_version < OCR_VERSION
    pages, image_paths = read_original(store, file.ext, file.original_path)
    with engine.begin() as connection:
        connection.execute(
            select(files.c.id).where(files.c.id == file.id).with_for_update()
        ).one()
        stored = {
            (row.inner_path, row.page_no): row
            for row in connection.execute(
                select(
                    file_pages.c.inner_path,
                    file_pages.c.page_no,
                    file_pages.c.text,
                    file_pages.c.ocr,
                    file_pages.c.has_images,
                    file_pages.c.has_formula,
                ).where(file_pages.c.file_id == file.id)
            )
        }
        # What has text missing is read first: a file's batches share one time limit.
        missing: list[Page] = []
        complete: list[Page] = []
        read_before: set[tuple[str, int]] = set()
        rows = []
        for page in pages:
            key = (page.inner_path, page.page_no)
            old = stored.pop(key, None)
            # Large images on a page that had none were missed before: OCR reads them.
            kept = (
                old is not None
                and same_text(page, old.text, old.ocr)
                and (old.has_images or not page.large_images)
            )
            if old is None or not kept:
                missing.append(page)
                text, ocr = page.text, False
                image_text = stored_image_text(old.text) if old is not None else ""
                if image_text and page.large_images:
                    # Until OCR replaces it, and for good if OCR fails.
                    text = with_section(text, image_text)
                    if picture_texts(image_text):
                        read_before.add(key)
            else:
                text, ocr = old.text, old.ocr
                if renew_ocr:
                    image_text = stored_image_text(text)
                    skipped = text == PAGE_NOT_READ or LIMIT_REACHED in image_text
                    (missing if skipped else complete).append(page)
                    if not skipped or picture_texts(image_text):
                        read_before.add(key)
            if (
                old is None
                or not kept
                or (old.has_images, old.has_formula)
                != (page.has_images, page.has_formula)
            ):
                rows.append(
                    {
                        "file_id": file.id,
                        "inner_path": page.inner_path,
                        "page_no": page.page_no,
                        "text": text,
                        "ocr": ocr,
                        "has_images": page.has_images,
                        "has_formula": page.has_formula,
                        "image_path": image_paths.get(key),
                    }
                )
        missing_batches = ocr_batches(missing)
        for batch in missing_batches + ocr_batches(complete):
            mark_renewals(batch, read_before)
            queue_job(
                connection,
                kind="ocr",
                file_id=file.id,
                payload=batch,
                priority=BACKGROUND_PRIORITY,
            )
        # With new OCR only, the fingerprint and the images' state stay as they are.
        if not rows and not stored:
            return
        replace_pages(connection, file.id, rows, list(stored))
        # `worker.visuals` looks at the file again; the images it drew stay.
        connection.execute(
            update(file_pages)
            .where(file_pages.c.file_id == file.id)
            .values(visual=None, visual_queued=False)
        )
        connection.execute(
            update(files)
            .where(files.c.id == file.id)
            .values(
                # The last OCR batch sets it, as after a first extraction.
                text_sha256=None if missing_batches else page_text_sha256(file.id),
                page_count=page_count(pages),
                extracted_at=func.now(),
                visual_attempts=0,
            )
        )


def mark_renewals(batch: dict[str, Any], read_before: set[tuple[str, int]]) -> None:
    """Mark the batch's entries for pages that already have their OCR text."""
    for key in ("pages", "images"):
        for entry in batch.get(key, ()):
            if (entry["inner_path"], entry["page_no"]) in read_before:
                entry["renew"] = True


def replace_pages(
    connection: Connection,
    file_id: int,
    rows: list[dict[str, object]],
    removed: list[tuple[str, int]],
) -> None:
    for inner_path, page_no in removed:
        connection.execute(
            delete(file_pages).where(
                file_pages.c.file_id == file_id,
                file_pages.c.inner_path == inner_path,
                file_pages.c.page_no == page_no,
            )
        )
    if not rows:
        return
    statement = insert(file_pages)
    connection.execute(
        statement.on_conflict_do_update(
            index_elements=["file_id", "inner_path", "page_no"],
            # Not `image_path`: the original is the same, so is its rendered page.
            set_={
                name: statement.excluded[name]
                for name in ("text", "ocr", "has_images", "has_formula")
            },
        ),
        rows,
    )


def same_text(page: Page, stored: str, ocr: bool) -> bool:
    """Whether the stored text is what `page` gives, with or without the text of its
    images (`extract.embedded`), so the OCR text it has still belongs to it."""
    if page.needs_ocr:
        return ocr or stored == PAGE_NOT_READ
    if ocr:
        return False
    if stored == page.text:
        return True
    expected = page.text.split("\n\n") if page.text else []
    found = 0
    in_image = False
    for paragraph in stored.split("\n\n"):
        if found < len(expected) and paragraph == expected[found]:
            found += 1
            in_image = False
        elif paragraph.startswith(IMAGE_TEXT):
            in_image = True
        elif not in_image:
            return False
    return found == len(expected)
