"""The `extract` job: text per page from a kept original into `file_pages` (D07).

The original stays on the volume afterwards (D12). A PNG or JPG file is its own page
image, so its page's `image_path` is the original's path (T035). Pages with no text
layer are queued in one `ocr` job for the file (T031), and the file stays `processing`
until OCR is done; otherwise it becomes `ready`. Any failure marks the file `failed`
with a message that is safe to store.
"""

from collections.abc import Mapping

from sqlalchemy import Engine, delete, func, insert, update

from giu_cms_mcp.extract import ExtractError, Page, extract_file, is_image
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import Job, jobs
from giu_cms_mcp.store.volume import FileStore, InvalidStorePath
from giu_cms_mcp.worker.errors import JobError, safe_error


def handle_extract(engine: Engine, store: FileStore, job: Job) -> None:
    with engine.begin() as connection:
        file = connection.execute(
            update(files)
            .where(files.c.id == job.file_id)
            .values(status="processing", error=None)
            .returning(files.c.ext, files.c.original_path)
        ).one()
    try:
        try:
            data = store.read(file.original_path)
        except (FileNotFoundError, InvalidStorePath):
            raise JobError(
                "The original file is missing from the file store."
            ) from None
        try:
            pages = extract_file(file.ext, data)
        except ExtractError as exc:
            raise JobError(str(exc)) from None
        image_paths = {("", 1): file.original_path} if is_image(file.ext) else {}
        save_pages(engine, job.file_id, pages, image_paths)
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


def save_pages(
    engine: Engine,
    file_id: int,
    pages: list[Page],
    image_paths: Mapping[tuple[str, int], str] | None = None,
) -> None:
    """Replace the file's pages, queue OCR for pages with no text layer, and record
    the page count and status, in one transaction. `image_paths` gives the volume
    path of pages whose image already exists, keyed by `(inner_path, page_no)`."""
    image_paths = image_paths or {}
    ocr_pages = [
        {"inner_path": page.inner_path, "page_no": page.page_no}
        for page in pages
        if page.needs_ocr
    ]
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
                        "image_path": image_paths.get((page.inner_path, page.page_no)),
                    }
                    for page in pages
                ],
            )
        if ocr_pages:
            # One job per file, so the per-file OCR time budget covers all its pages.
            connection.execute(
                insert(jobs).values(
                    kind="ocr", file_id=file_id, payload={"pages": ocr_pages}
                )
            )
        connection.execute(
            update(files)
            .where(files.c.id == file_id)
            .values(
                status="processing" if ocr_pages else "ready",
                page_count=page_count(pages),
                error=None,
                extracted_at=func.now(),
            )
        )


def page_count(pages: list[Page]) -> int:
    """Pages of the file itself; pages of a ZIP's inner files don't count."""
    return sum(1 for page in pages if page.inner_path == "")
