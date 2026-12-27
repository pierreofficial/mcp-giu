"""Which files get their first images before their OCR (T149, D12).

The worker (`worker.visuals.FirstImages`) and the web process (`FileReader`) use the same
rule: the worker to choose the next file, the web process to know whether waiting a few
seconds for images is worth it. Pass `files` or an alias of it.
"""

from collections.abc import Collection
from datetime import timedelta

from sqlalchemy import ColumnElement, FromClause, and_, func, select

from giu_cms_mcp.store.files import file_pages
from giu_cms_mcp.store.jobs import JOB_PRIORITY, jobs

ACTIVE_JOB = ("queued", "running")
# As many as one part of `read_file` attaches or names.
FIRST_IMAGES = 8
# A file is new this long after a student's `read_file` or `outline` queued it.
NEW_FILE = timedelta(minutes=15)


def has_job(
    file: FromClause, kinds: Collection[str], statuses: Collection[str] = ACTIVE_JOB
) -> ColumnElement[bool]:
    return (
        select(jobs.c.id)
        .where(
            jobs.c.file_id == file.c.id,
            jobs.c.kind.in_(kinds),
            jobs.c.status.in_(statuses),
        )
        .exists()
    )


def needs_first_images(file: FromClause) -> ColumnElement[bool]:
    """A file that `FirstImages` draws next, or is drawing: a student opened it in the
    last minutes, its text is stored, and it has fewer than `FIRST_IMAGES` images."""
    asked_for = (
        select(jobs.c.id)
        .where(
            jobs.c.file_id == file.c.id,
            jobs.c.kind == "extract",
            jobs.c.priority == JOB_PRIORITY["extract"],
            jobs.c.run_after > func.now() - NEW_FILE,
        )
        .exists()
    )
    drawn = (
        select(func.count())
        .where(
            file_pages.c.file_id == file.c.id,
            file_pages.c.visual == "important",
            file_pages.c.image_path.is_not(None),
        )
        .scalar_subquery()
    )
    return and_(
        file.c.status.in_(("processing", "ready")),
        asked_for,
        # A running one ends right after it stored the text.
        ~has_job(file, ["extract"], ["queued"]),
        drawn < FIRST_IMAGES,
    )
