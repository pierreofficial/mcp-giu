"""The `extract` job: text per page from a kept original into `file_pages` (D07).

The original stays on the volume afterwards (D12). A PNG or JPG file is its own page
image, so its page's `image_path` is the original's path (T035). A ZIP's own pages hold
its listing, and each inner file's pages are stored under its `inner_path`; an inner PNG
or JPG is written to the volume once (`inner/<sha256>.<ext>`) as its page image (T036).
Pages with no text layer (T031) and pages with large embedded images (T074), including
the page of a PNG or JPG file, which is one large image, are queued as `ocr` jobs of at
most `OCR_BATCH_SIZE` pages or images each (T101), and the file stays `processing`
until its last batch is done; otherwise it becomes `ready`. Any failure marks the file
`failed` with a message that is safe to store. Files read by an older version of the
extraction are read again by `worker.reextract` (T144).
"""

import hashlib
from collections.abc import Mapping
from typing import Any

from sqlalchemy import Engine, delete, func, insert, update

from giu_cms_mcp.extract import (
    EXTRACTION_VERSION,
    ExtractError,
    Page,
    extract_file,
    is_image,
)
from giu_cms_mcp.extract.zip import extension, is_zip, read_zip
from giu_cms_mcp.store.files import file_pages, files, page_text_sha256
from giu_cms_mcp.store.jobs import Job, jobs, queue_job
from giu_cms_mcp.store.volume import FileStore, InvalidStorePath
from giu_cms_mcp.worker.errors import JobError, safe_error
from giu_cms_mcp.worker.ocr import OCR_TIMEOUT_SECONDS

# Pages or images per `ocr` job, so that a new `extract` job never waits for more than
# one small batch (T101 Q1).
OCR_BATCH_SIZE = 5
SUPERSEDED_ERROR = "Superseded by a new extraction of the file."


def handle_extract(engine: Engine, store: FileStore, job: Job) -> None:
    with engine.begin() as connection:
        file = connection.execute(
            update(files)
            .where(files.c.id == job.file_id)
            .values(
                status="processing",
                error=None,
                text_sha256=None,
                extraction_version=EXTRACTION_VERSION,
            )
            .returning(files.c.ext, files.c.original_path)
        ).one()
    try:
        pages, image_paths = read_original(store, file.ext, file.original_path)
        save_pages(
            engine, job.file_id, pages, image_paths, job.payload.get("ocr_priority")
        )
    # The file must not stay `processing` whatever went wrong; the job loop records
    # the job's own failure.
    except Exception as exc:
        with engine.begin() as connection:
            connection.execute(
                update(files)
                .where(files.c.id == job.file_id)
                .values(status="failed", error=safe_error(exc))
            )
        raise


def read_original(
    store: FileStore, ext: str, original_path: str
) -> tuple[list[Page], dict[tuple[str, int], str]]:
    """The pages of a kept original, and the volume path of each page that is an image
    itself, by `(inner_path, page_no)`."""
    try:
        data = store.read(original_path)
    except (FileNotFoundError, InvalidStorePath):
        raise JobError("The original file is missing from the file store.") from None
    image_paths: dict[tuple[str, int], str] = {}
    try:
        if is_zip(ext):
            contents = read_zip(data)
            pages = contents.pages
            for inner_path, content in contents.images.items():
                image_paths[(inner_path, 1)] = write_inner_image(
                    store, inner_path, content
                )
        else:
            pages = extract_file(ext, data)
            if is_image(ext):
                image_paths[("", 1)] = original_path
    except ExtractError as exc:
        raise JobError(str(exc)) from None
    return pages, image_paths


def write_inner_image(store: FileStore, inner_path: str, content: bytes) -> str:
    """Store a PNG or JPG from inside a ZIP by its content, so the same image is kept
    once, and return its volume path."""
    path = f"inner/{hashlib.sha256(content).hexdigest()}.{extension(inner_path)}"
    store.write(path, content)
    return path


def save_pages(
    engine: Engine,
    file_id: int,
    pages: list[Page],
    image_paths: Mapping[tuple[str, int], str] | None = None,
    ocr_priority: int | None = None,
) -> None:
    """Replace the file's pages, queue OCR batches for pages with no text layer or
    with large images, and record the page count and status, in one transaction.
    `image_paths` gives the volume path of pages whose image already exists, keyed by
    `(inner_path, page_no)`."""
    image_paths = image_paths or {}
    batches = ocr_batches(pages)
    with engine.begin() as connection:
        connection.execute(delete(file_pages).where(file_pages.c.file_id == file_id))
        if pages:
            connection.execute(
                insert(file_pages),
                [
                    {
                        "file_id": file_id,
                        "inner_path": page.inner_path,
                        "page_no": page.page_no,
                        "text": page.text,
                        "ocr": False,
                        "has_images": page.has_images,
                        "has_formula": page.has_formula,
                        "image_path": image_paths.get((page.inner_path, page.page_no)),
                    }
                    for page in pages
                ],
            )
        # Batches of an earlier extraction would read pages that no longer exist.
        connection.execute(
            update(jobs)
            .where(
                jobs.c.file_id == file_id,
                jobs.c.kind == "ocr",
                jobs.c.status == "queued",
            )
            .values(status="failed", error=SUPERSEDED_ERROR)
        )
        for batch in batches:
            queue_job(
                connection,
                kind="ocr",
                file_id=file_id,
                payload=batch,
                priority=ocr_priority,
            )
        connection.execute(
            update(files)
            .where(files.c.id == file_id)
            .values(
                status="processing" if batches else "ready",
                # The duplicate check (T080) uses the text of `ready` files only.
                text_sha256=None if batches else page_text_sha256(file_id),
                page_count=page_count(pages),
                error=None,
                extracted_at=func.now(),
                visual_attempts=0,
            )
        )


def ocr_batches(pages: list[Page]) -> list[dict[str, Any]]:
    """The payloads of the `ocr` jobs for `pages`: pages with no text layer first, then
    large images, each in page order, at most `OCR_BATCH_SIZE` items per job.

    A page's images stay in one job, as one `images` entry with their `count`, so its
    text is built as when one job read the whole file; a page with more images than
    `OCR_BATCH_SIZE` gets a job of its own. Each job starts with the file's whole OCR
    time limit in `ocr_seconds_left`; the `ocr` job takes the time each batch used off
    the batches still queued (T101 Q2).
    """
    items: list[tuple[str, dict[str, Any], int]] = [
        ("pages", {"inner_path": page.inner_path, "page_no": page.page_no}, 1)
        for page in pages
        if page.needs_ocr
    ]
    items += [
        (
            "images",
            {
                "inner_path": page.inner_path,
                "page_no": page.page_no,
                "count": page.large_images,
            },
            page.large_images,
        )
        for page in pages
        if page.large_images
    ]
    batches: list[dict[str, Any]] = []
    size = 0
    for key, item, weight in items:
        if not batches or size + weight > OCR_BATCH_SIZE:
            batches.append({"ocr_seconds_left": OCR_TIMEOUT_SECONDS})
            size = 0
        batches[-1].setdefault(key, []).append(item)
        size += weight
    return batches


def page_count(pages: list[Page]) -> int:
    """Pages of the file itself; pages of a ZIP's inner files don't count."""
    return sum(1 for page in pages if page.inner_path == "")
