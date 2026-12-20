"""On-demand page images: `view_page` asks, the worker renders (D12).

`request_render` is called by the web process when a page has no image yet. It queues
one `render` job for that page, unless one is already queued or running, and never
contacts the CMS: the worker renders from the kept original. The payload is
`{"inner_path": "", "page_no": 3}`.
"""

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

from sqlalchemy import Engine, func, insert, select

from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import jobs

# File types whose pages the `render` job can draw: PDF pages (T037) and PPTX slides
# (T038). PNG and JPG pages already have their image from extraction (T035, T036).
RENDERABLE = frozenset({"pdf", "pptx"})

RenderStatus = Literal["ready", "queued", "failed", "not_found", "unsupported"]


@dataclass(frozen=True)
class RenderRequest:
    """`ready`: `image_path` holds the page image. `queued`: a `render` job for the
    page is queued or running; ask again later. `failed`: the page's last `render` job
    failed with `error` (safe to show) and is not retried. `not_found`: the file has
    no such page. `unsupported`: the page's file type has no page images."""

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
    """Make sure page `page_no` of `inner_path` (`""` for the file itself) gets an
    image, queueing at most one `render` job for it at a time."""
    target = {"inner_path": inner_path, "page_no": page_no}
    with engine.begin() as connection:
        # Concurrent requests for the same page wait here one at a time, so only
        # the first queues a job. Held until the transaction ends.
        key = f"render:{file_id}:{page_no}:{inner_path}"
        connection.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0)))
        )
        page = connection.execute(
            select(files.c.ext, file_pages.c.image_path)
            .join(files, files.c.id == file_pages.c.file_id)
            .where(
                file_pages.c.file_id == file_id,
                file_pages.c.inner_path == inner_path,
                file_pages.c.page_no == page_no,
            )
        ).one_or_none()
        if page is None:
            return RenderRequest("not_found")
        if page.image_path is not None:
            return RenderRequest("ready", image_path=page.image_path)
        if render_type(page.ext, inner_path) not in RENDERABLE:
            return RenderRequest("unsupported")
        last = connection.execute(
            select(jobs.c.status, jobs.c.error)
            .where(
                jobs.c.kind == "render",
                jobs.c.file_id == file_id,
                jobs.c.payload.contains(target),
            )
            .order_by(jobs.c.id.desc())
            .limit(1)
        ).one_or_none()
        if last is not None and last.status in ("queued", "running"):
            return RenderRequest("queued")
        if last is not None and last.status == "failed":
            return RenderRequest("failed", error=last.error)
        # No job yet, or a finished one whose image has since been replaced by a
        # new extraction.
        connection.execute(
            insert(jobs).values(kind="render", file_id=file_id, payload=target)
        )
    return RenderRequest("queued")
