"""The `render` job: one page's image, rendered on demand from the kept original (D12).

Queued by `store.render.request_render` when `view_page` asks for a page with no image
yet; the payload names the page (`{"inner_path": "", "page_no": 3}`). Only that page is
rendered, from the original on the volume (a PDF inside a ZIP is read from the kept ZIP
by its `inner_path`), with no CMS request. The PNG is written to the volume and the
page's `image_path` is set. A page that already has an image is left as it is.

Rendering runs in a child process stopped after `RENDER_TIMEOUT_SECONDS`. A failure
fails the job only: the file's text stays readable, so `files.status` is not changed.
"""

import hashlib
from typing import Any

from sqlalchemy import Engine, select, update

from giu_cms_mcp.render.pdf_page import RenderError, render_pdf_page
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import Job
from giu_cms_mcp.store.render import RENDERABLE, render_type
from giu_cms_mcp.store.volume import FileStore, InvalidStorePath
from giu_cms_mcp.worker.errors import JobError
from giu_cms_mcp.worker.ocr import OcrTimeout, inner_file, run_with_timeout

RENDER_TIMEOUT_SECONDS = 60
TIMEOUT_ERROR = (
    "Rendering the page took longer than the 1-minute limit and was stopped."
)
NO_PAGE = "The page to render does not exist."
UNSUPPORTED = "Page images are not supported for this file type."


def handle_render(
    engine: Engine,
    store: FileStore,
    job: Job,
    timeout: float = RENDER_TIMEOUT_SECONDS,
) -> None:
    inner_path, page_no = render_target(job.payload)
    with engine.connect() as connection:
        page = connection.execute(
            select(files.c.ext, files.c.original_path, file_pages.c.image_path)
            .join(files, files.c.id == file_pages.c.file_id)
            .where(
                file_pages.c.file_id == job.file_id,
                file_pages.c.inner_path == inner_path,
                file_pages.c.page_no == page_no,
            )
        ).one_or_none()
    if page is None:
        raise JobError(NO_PAGE)
    if page.image_path is not None:
        return
    if render_type(page.ext, inner_path) not in RENDERABLE:
        raise JobError(UNSUPPORTED)
    try:
        data = store.read(page.original_path)
    except (FileNotFoundError, InvalidStorePath):
        raise JobError("The original file is missing from the file store.") from None
    pdf = inner_file(data, inner_path)
    try:
        png = run_with_timeout(render_pdf_page, (pdf, page_no), timeout)
    except OcrTimeout:
        raise JobError(TIMEOUT_ERROR) from None
    except RenderError as exc:
        raise JobError(str(exc)) from None
    path = page_image_path(job.file_id, inner_path, page_no)
    store.write(path, png)
    with engine.begin() as connection:
        connection.execute(
            update(file_pages)
            .where(
                file_pages.c.file_id == job.file_id,
                file_pages.c.inner_path == inner_path,
                file_pages.c.page_no == page_no,
                file_pages.c.image_path.is_(None),
            )
            .values(image_path=path)
        )


def render_target(payload: dict[str, Any]) -> tuple[str, int]:
    """The `(inner_path, page_no)` named by a `render` job's payload."""
    try:
        return str(payload.get("inner_path", "")), int(payload["page_no"])
    except (KeyError, TypeError, ValueError):
        raise JobError("The render job does not name a page.") from None


def page_image_path(file_id: int, inner_path: str, page_no: int) -> str:
    """The volume path of a rendered page. An inner file is named by a hash of its
    `inner_path`, which may hold characters the volume refuses."""
    if not inner_path:
        return f"pages/{file_id}/{page_no}.png"
    digest = hashlib.sha256(inner_path.encode()).hexdigest()[:16]
    return f"pages/{file_id}/{digest}-{page_no}.png"
