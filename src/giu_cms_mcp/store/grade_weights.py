"""Pages of a course's files that look like its grade weights (T170, D19).

Read at question time from the shared text (`file_pages`): nothing is stored about
them. The rule only picks pages to show. What the weights are is for the AI to read on
the page, so a page picked by mistake costs a little text and no wrong number.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import ColumnElement, Engine, Text, and_, func, select
from sqlalchemy.dialects.postgresql import array

from giu_cms_mcp.store.files import PAGE_NOT_READ, file_pages, files

FIRST_PAGES = 30
"""Only this many first pages of a file are looked at."""
MIN_PERCENTAGES = 3
MAX_PAGES = 12
"""The most pages returned; `WeightPages.total` counts all of them."""


@dataclass(frozen=True)
class WeightPage:
    url: str
    ext: str
    inner_path: str
    page_no: int
    text: str
    ocr: bool


@dataclass(frozen=True)
class WeightPages:
    pages: Sequence[WeightPage] = ()
    total: int = 0
    not_read: frozenset[str] = frozenset()
    """The files with a page OCR didn't reach among their first pages (T144)."""


def find_weight_pages(
    engine: Engine, urls: Sequence[str], readable: ColumnElement[bool]
) -> WeightPages:
    """The pages among the first `FIRST_PAGES` of the files `urls` that name a midterm
    and a final and have `MIN_PERCENTAGES` percentages, in the order of `urls`.

    `readable` is the caller's file access condition on `files`
    (`UserContext.readable_files`): no row of another file is ever returned.
    """
    if not urls:
        return WeightPages()
    text = file_pages.c.text
    weights = and_(
        text.regexp_match("mid.?term", "i"),
        text.regexp_match("final", "i"),
        func.regexp_count(text, r"\d\s*%") >= MIN_PERCENTAGES,
    )
    not_read = text == PAGE_NOT_READ
    rows_of = (
        select(files.c.url, files.c.ext, *file_pages.c["inner_path", "page_no"])
        .join(file_pages, file_pages.c.file_id == files.c.id)
        .where(files.c.url.in_(urls), readable, file_pages.c.page_no <= FIRST_PAGES)
    )
    with engine.connect() as connection:
        found = connection.execute(
            rows_of.add_columns(
                text, file_pages.c.ocr, func.count().over().label("total")
            )
            .where(weights)
            .order_by(
                func.array_position(array(urls, type_=Text), files.c.url),
                file_pages.c.inner_path,
                file_pages.c.page_no,
            )
            .limit(MAX_PAGES)
        ).all()
        missed = connection.scalars(rows_of.where(not_read)).all()
    return WeightPages(
        [
            WeightPage(row.url, row.ext, row.inner_path, row.page_no, row.text, row.ocr)
            for row in found
        ],
        found[0].total if found else 0,
        frozenset(missed),
    )
