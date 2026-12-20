"""The `ocr` job: text for the pages of a file that have no text layer (D07).

Queued once per file by the `extract` job with the pages to read. OCR runs in a child
process so that it can be stopped when it takes longer than the 5-minute limit for one
file (P04 R13); the limit covers all its pages, including those of PDFs inside a ZIP,
which are read from the kept ZIP by their `inner_path` (T036). The OCR'd text replaces
the page's empty text with `ocr = true`, and the file becomes `ready`. Any failure
marks the file `failed` with a message that is safe to store. The original stays on
the volume (D12).
"""

import multiprocessing
from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine, update

from giu_cms_mcp.extract import ExtractError
from giu_cms_mcp.extract.ocr import ocr_pdf_pages
from giu_cms_mcp.extract.zip import extension, is_zip, read_member
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import Job
from giu_cms_mcp.store.volume import FileStore, InvalidStorePath
from giu_cms_mcp.worker.errors import JobError, safe_error

OCR_TIMEOUT_SECONDS = 5 * 60
TIMEOUT_ERROR = "OCR took longer than the 5-minute limit for one file and was stopped."
NOT_PDF = "OCR is only supported for PDF files."

# The pages to OCR of one PDF: its `inner_path`, its bytes and its page numbers.
Document = tuple[str, bytes, list[int]]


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
        requests = pages_to_read(job.payload)
        for inner_path in requests:
            if inner_path:
                is_pdf = is_zip(file.ext) and extension(inner_path) == "pdf"
            else:
                is_pdf = file.ext.lower().lstrip(".") == "pdf"
            if not is_pdf:
                raise JobError(NOT_PDF)
        try:
            data = store.read(file.original_path)
        except (FileNotFoundError, InvalidStorePath):
            raise JobError(
                "The original file is missing from the file store."
            ) from None
        documents = [
            (inner_path, inner_file(data, inner_path), page_nos)
            for inner_path, page_nos in requests.items()
        ]
        try:
            texts = run_with_timeout(ocr_documents, (documents,), timeout)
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


def pages_to_read(payload: dict[str, Any]) -> dict[str, list[int]]:
    """The page numbers in an `ocr` job's payload (`{"pages": [{"inner_path": "",
    "page_no": 2}, ...]}`) by `inner_path`, in payload order."""
    requests: dict[str, list[int]] = {}
    for page in payload.get("pages", []):
        inner_path = str(page.get("inner_path", ""))
        requests.setdefault(inner_path, []).append(int(page["page_no"]))
    return requests


def inner_file(data: bytes, inner_path: str) -> bytes:
    """The file itself for `""`, otherwise the file at `inner_path` in the ZIP `data`."""
    if not inner_path:
        return data
    try:
        return read_member(data, inner_path)
    except ExtractError as exc:
        raise JobError(str(exc)) from None


def ocr_documents(documents: list[Document]) -> dict[tuple[str, int], str]:
    """The OCR'd text of each requested page, by `(inner_path, page_no)`. Runs in the
    child process."""
    return {
        (inner_path, page_no): text
        for inner_path, data, page_nos in documents
        for page_no, text in ocr_pdf_pages(data, page_nos).items()
    }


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


def save_ocr_text(
    engine: Engine, file_id: int, texts: dict[tuple[str, int], str]
) -> None:
    """Store each OCR'd page, keyed by `(inner_path, page_no)`, and mark the file
    `ready`, in one transaction."""
    with engine.begin() as connection:
        for (inner_path, page_no), text in texts.items():
            connection.execute(
                update(file_pages)
                .where(
                    file_pages.c.file_id == file_id,
                    file_pages.c.inner_path == inner_path,
                    file_pages.c.page_no == page_no,
                )
                .values(text=text, ocr=True)
            )
        connection.execute(
            update(files)
            .where(files.c.id == file_id)
            .values(status="ready", error=None)
        )
