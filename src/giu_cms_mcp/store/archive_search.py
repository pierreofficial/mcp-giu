"""Full-text matches in the student archive's page text (T079, D13).

Archive files go through the same worker pipeline as CMS files (`worker.extract`,
`worker.ocr`), so their page text is in `file_pages` and indexed in
`file_pages.tsv` with `SEARCH_CONFIG`, like every other file. A match here is one
page of one archive entry whose file is `ready` and not a hidden duplicate of a CMS
file (`store.archive.cms_duplicate`, T080); identical copies are separate entries, so
each yields its own row.

This module is the base the archive tools build on: visibility, filters, paging and
snippets (T081) are added by them. It is kept out of
`store.archive` because `store.search` loads the CMS parsers, which the importer and
the worker must not load (D09).
"""

from dataclasses import dataclass

from sqlalchemy import Connection, Row, Select, func, select

from giu_cms_mcp.store.archive import ArchiveKind, archive_entries, cms_duplicate
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.search import search_query


@dataclass(frozen=True)
class ArchivePageMatch:
    entry_id: int
    file_id: int
    rel_path: str
    course_code: str | None
    kind: ArchiveKind
    semester: str | None
    sha256: str
    inner_path: str
    """The file's path inside a ZIP, or "" for the file itself."""
    page_no: int
    rank: float


def archive_page_matches(query: str) -> Select[tuple[object, ...]]:
    """Every page of a `ready` archive file matching `query` (web-search syntax, see
    `search_query`), with its entry: the columns of `ArchivePageMatch`, best match
    first. Files that duplicate a CMS file are left out (T080). Compose it (`.where`,
    `.limit`, ...) to filter or page the results."""
    tsquery = search_query(query)
    rank = func.ts_rank(file_pages.c.tsv, tsquery).label("rank")
    return (
        select(
            archive_entries.c.id.label("entry_id"),
            archive_entries.c.file_id,
            archive_entries.c.rel_path,
            archive_entries.c.course_code,
            archive_entries.c.kind,
            archive_entries.c.semester,
            archive_entries.c.sha256,
            file_pages.c.inner_path,
            file_pages.c.page_no,
            rank,
        )
        .select_from(
            archive_entries.join(files, files.c.id == archive_entries.c.file_id).join(
                file_pages, file_pages.c.file_id == files.c.id
            )
        )
        .where(
            files.c.source == "archive",
            files.c.status == "ready",
            ~cms_duplicate(files),
            file_pages.c.tsv.bool_op("@@")(tsquery),
        )
        .order_by(
            rank.desc(),
            archive_entries.c.id,
            file_pages.c.inner_path,
            file_pages.c.page_no,
        )
    )


def search_archive_pages(
    connection: Connection, query: str, *, limit: int = 50
) -> list[ArchivePageMatch]:
    """The best `limit` matches of `archive_page_matches`."""
    rows = connection.execute(archive_page_matches(query).limit(limit))
    return [_match(row) for row in rows]


def _match(row: Row[tuple[object, ...]]) -> ArchivePageMatch:
    mapping = row._mapping
    return ArchivePageMatch(
        entry_id=mapping["entry_id"],
        file_id=mapping["file_id"],
        rel_path=mapping["rel_path"],
        course_code=mapping["course_code"],
        kind=mapping["kind"],
        semester=mapping["semester"],
        sha256=mapping["sha256"],
        inner_path=mapping["inner_path"],
        page_no=mapping["page_no"],
        rank=mapping["rank"],
    )
