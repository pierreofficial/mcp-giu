"""The `ocr` job: text for the pages of a file that have no text layer (D07).

Queued once per file by the `extract` job with the pages to read. OCR runs in a child
process so that it can be stopped when it takes longer than the 5-minute limit for one
file (P04 R13). The OCR'd text replaces the page's empty text with `ocr = true`, and the
file becomes `ready`. Any failure marks the file `failed` with a message that is safe to
store. The original stays on the volume (D12).
"""

import multiprocessing
from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine, update

from giu_cms_mcp.extract.ocr import ocr_pdf_pages
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import Job
from giu_cms_mcp.store.volume import FileStore, InvalidStorePath
from giu_cms_mcp.worker.errors import JobError, safe_error

OCR_TIMEOUT_SECONDS = 5 * 60
TIMEOUT_ERROR = "OCR took longer than the 5-minute limit for one file and was stopped."


class OcrTimeout(Exception):
    pass


def handle_ocr(
    engine: Engine,
    store: FileStore,
    job: Job,
    timeout: float = OCR_TIMEOUT_SECONDS,
) -> None:
    with engine.begin() as connection:
        file = connection.execute(
            update(files)
            .where(files.c.id == job.file_id)
            .values(status="processing", error=None)
            .returning(files.c.ext, files.c.original_path)
        ).one()
    try:
        page_nos = pages_to_read(job.payload)
        if file.ext.lower() != "pdf":
            raise JobError("OCR is only supported for PDF files.")
        try:
            data = store.read(file.original_path)
        except (FileNotFoundError, InvalidStorePath):
            raise JobError(
                "The original file is missing from the file store."
            ) from None
        try:
            texts = run_with_timeout(ocr_pdf_pages, (data, page_nos), timeout)
        except OcrTimeout:
            raise JobError(TIMEOUT_ERROR) from None
        save_ocr_text(engine, job.file_id, texts)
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


def pages_to_read(payload: dict[str, Any]) -> list[int]:
    """The page numbers in an `ocr` job's payload (`{"pages": [{"inner_path": "",
    "page_no": 2}, ...]}`)."""
    page_nos = []
    for page in payload.get("pages", []):
        # ZIP inner files (T036) are not OCR'd yet.
        if page.get("inner_path", "") != "":
            raise JobError("OCR of files inside a ZIP is not supported yet.")
        page_nos.append(int(page["page_no"]))
    return page_nos


def run_with_timeout[T](
    function: Callable[..., T], args: tuple[Any, ...], timeout: float
) -> T:
    """`function(*args)` in a fresh child process, which is killed after `timeout`
    seconds (`OcrTimeout`). Exceptions in the child are raised here."""
    # `spawn`, not `fork`: the child must not inherit the database connections.
    with multiprocessing.get_context("spawn").Pool(1) as pool:
        result = pool.apply_async(function, args)
        try:
            value: T = result.get(timeout)
        except multiprocessing.TimeoutError:
            raise OcrTimeout from None
    # Leaving the `with` block terminates the child, finished or not.
    return value


def save_ocr_text(engine: Engine, file_id: int, texts: dict[int, str]) -> None:
    """Store each OCR'd page and mark the file `ready`, in one transaction."""
    with engine.begin() as connection:
        for page_no, text in texts.items():
            connection.execute(
                update(file_pages)
                .where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.inner_path == "",
                    file_pages.c.page_no == page_no,
                )
                .values(text=text, ocr=True)
            )
        connection.execute(
            update(files)
            .where(files.c.id == file_id)
            .values(status="ready", error=None)
        )
