"""On-demand page images: `view_page` asks, the worker renders (D12).

`request_renders` is called by the web process when pages have no image yet. It queues
one `render` job for each page, unless one is already queued or running, and never
contacts the CMS: the worker renders from the kept original, and draws the waiting pages
of one document together (T149). The payload is `{"inner_path": "", "page_no": 3}`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import PurePosixPath
from typing import Literal

from sqlalchemy import Connection, Engine, and_, func, or_, select

from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.first_images import ACTIVE_JOB
from giu_cms_mcp.store.jobs import jobs, queue_job

# File types whose pages the `render` job can draw: PDF pages (T037) and PPTX slides
# (T038). PNG and JPG pages already have their image from extraction (T035, T036).
RENDERABLE = frozenset({"pdf", "pptx"})

CONVERT_LATER = (
    "Converting its deck was interrupted. Ask for it again in about 10 minutes."
)
"""The error of a job whose deck may convert at another time (T149)."""
CONVERT_LATER_AFTER = timedelta(minutes=10)
"""How long after its claim such a job is followed by a new one."""

RenderStatus = Literal["ready", "queued", "failed", "not_found", "unsupported"]


@dataclass(frozen=True)
class RenderRequest:
    """`ready`: `image_path` holds the page image. `queued`: a `render` job for the
    page is queued or running; ask again later. `failed`: the page's last `render` job
    failed with `error` (safe to show) and is not retried, except for `CONVERT_LATER`.
    `not_found`: the file has no such page. `unsupported`: the page's file type has no
    page images."""

    status: RenderStatus
    image_path: str | None = None
    error: str | None = None


def render_type(ext: str, inner_path: str) -> str:
    """The type of the file the page belongs to: the inner file's for a page inside a
    ZIP, otherwise the file's own."""
    file_type = ext.lower().lstrip(".")
    if not inner_path:
        return file_type
    if file_type != "zip":
        return ""
    return PurePosixPath(inner_path).suffix.lower().lstrip(".")


def request_render(
    engine: Engine, file_id: int, inner_path: str, page_no: int
) -> RenderRequest:
    """`request_renders` for one page."""
    return request_renders(engine, file_id, inner_path, [page_no])[page_no]


def request_renders(
    engine: Engine, file_id: int, inner_path: str, page_nos: Sequence[int]
) -> dict[int, RenderRequest]:
    """Make sure pages `page_nos` of `inner_path` (`""` for the file itself) get an
    image, queueing at most one `render` job for a page at a time."""
    with engine.begin() as connection:
        found = _requests(connection, file_id, inner_path, page_nos)
        new = sorted(page_no for page_no, request in found.items() if request is None)
        # Concurrent requests for the same page wait here one at a time, so only the
        # first queues a job. In page order, so two requests can't block each other.
        # Held until the transaction ends.
        for page_no in new:
            key = f"render:{file_id}:{page_no}:{inner_path}"
            connection.execute(
                select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0)))
            )
        if new:
            found |= _requests(connection, file_id, inner_path, new)
        requests = {}
        for page_no, request in found.items():
            if request is None:
                payload = {"inner_path": inner_path, "page_no": page_no}
                queue_job(connection, kind="render", file_id=file_id, payload=payload)
                request = RenderRequest("queued")
            requests[page_no] = request
    return requests


def _requests(
    connection: Connection, file_id: int, inner_path: str, page_nos: Sequence[int]
) -> dict[int, RenderRequest | None]:
    """Where each page is now; `None` for a page that needs a `render` job."""
    pages = {
        row.page_no: row
        for row in connection.execute(
            select(file_pages.c.page_no, files.c.ext, file_pages.c.image_path)
            .join(files, files.c.id == file_pages.c.file_id)
            .where(
                file_pages.c.file_id == file_id,
                file_pages.c.inner_path == inner_path,
                file_pages.c.page_no.in_(page_nos),
            )
        )
    }
    undrawn = [page_no for page_no, page in pages.items() if page.image_path is None]
    last = {}
    if undrawn:
        rows = connection.execute(
            select(
                jobs.c.status,
                jobs.c.error,
                jobs.c.payload,
                and_(
                    jobs.c.error == CONVERT_LATER,
                    jobs.c.locked_at < func.now() - CONVERT_LATER_AFTER,
                ).label("again"),
            )
            .where(
                jobs.c.kind == "render",
                jobs.c.file_id == file_id,
                or_(
                    *(
                        jobs.c.payload.contains(
                            {"inner_path": inner_path, "page_no": page_no}
                        )
                        for page_no in undrawn
                    )
                ),
            )
            .order_by(jobs.c.id)
        )
        last = {row.payload["page_no"]: row for row in rows}
    found: dict[int, RenderRequest | None] = {}
    for page_no in page_nos:
        page, job = pages.get(page_no), last.get(page_no)
        if page is None:
            found[page_no] = RenderRequest("not_found")
        elif page.image_path is not None:
            found[page_no] = RenderRequest("ready", image_path=page.image_path)
        elif render_type(page.ext, inner_path) not in RENDERABLE:
            found[page_no] = RenderRequest("unsupported")
        elif job is not None and job.status in ACTIVE_JOB:
            found[page_no] = RenderRequest("queued")
        elif job is not None and job.status == "failed" and not job.again:
            found[page_no] = RenderRequest("failed", error=job.error)
        else:
            # No job yet, a finished one whose image has since been replaced by a new
            # extraction, or one whose deck may convert now.
            found[page_no] = None
    return found
