"""Full-text matches in the student archive's page text (T079, D13).

Archive files go through the same worker pipeline as CMS files (`worker.extract`,
`worker.ocr`), so their page text is in `file_pages` and indexed in
`file_pages.tsv` with `SEARCH_CONFIG`, like every other file. A match here is one
page of one archive entry whose file is `ready` and not a hidden duplicate of a CMS
file (`store.archive.cms_duplicate`, T080); identical copies are separate entries, so
each yields its own row.

`ArchiveSearch` is what the `search_archive` tool (T081) queries: it adds the
visibility rule (an `ArchiveScope`, T081 Q1), the `kind` filter, paging and
`ts_headline` snippets to `archive_page_matches`. It is kept out of `store.archive`
because `store.search` loads the CMS parsers, which the importer and the worker must
not load (D09).
"""

import unicodedata
from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import (
    ColumnElement,
    Connection,
    Engine,
    Row,
    Select,
    false,
    func,
    or_,
    select,
    tuple_,
)

from giu_cms_mcp.store.archive import (
    COURSELESS_KINDS,
    ArchiveKind,
    archive_entries,
    cms_duplicate,
)
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.search import HITS_PER_PAGE, headline, search_query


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


def course_code_key(code: str) -> str:
    """`code` as compared between the CMS and the archive mapping: only letters and
    digits count, case-insensitive (`CSEN401`, `csen 401` and `CSEN-401` are the
    same course), as in `resolve_course` (T019)."""
    folded = unicodedata.normalize("NFKC", code).casefold()
    return "".join(c for c in folded if c.isalnum())


@dataclass(frozen=True)
class ArchiveScope:
    """What one student may find in the archive (T081 Q1): the entries of the
    courses with these codes (compared with `course_code_key`) and, if
    `courseless`, the thesis and internship entries."""

    course_codes: frozenset[str]
    courseless: bool = True

    @property
    def empty(self) -> bool:
        return not self.courseless and not any(
            course_code_key(c) for c in self.course_codes
        )

    def allows(self, kind: ArchiveKind, course_code: str | None) -> bool:
        """Whether an entry of this `kind` and mapped `course_code` is in the scope:
        the rule `ArchiveSearch` applies, for reading one entry (T082)."""
        if kind in COURSELESS_KINDS:
            return self.courseless
        if course_code is None:
            return False
        wanted = {course_code_key(c) for c in self.course_codes} - {""}
        return course_code_key(course_code) in wanted


@dataclass(frozen=True)
class ArchiveHit:
    """One matching page of an archive entry."""

    entry_id: int
    """The `archive_entries` id: the `archiveId` the reading tools take (T082)."""
    rel_path: str
    course_code: str | None
    kind: ArchiveKind
    semester: str | None
    inner_path: str
    """The file's path inside a ZIP, or "" for the file itself."""
    page_no: int
    snippet: str
    """`ts_headline` text, each match between `HIT_START` and `HIT_END`."""


@dataclass(frozen=True)
class ArchiveResults:
    hits: list[ArchiveHit]
    """One page of hits, best first."""
    total: int
    """How many hits match in all."""


class ArchiveSearch:
    """Searches the shared student archive (T081). The archive is the same for
    every student; what each one may find is the `ArchiveScope` they pass."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def search(
        self,
        query: str,
        scope: ArchiveScope,
        *,
        kind: ArchiveKind | None = None,
        offset: int = 0,
        limit: int = HITS_PER_PAGE,
    ) -> ArchiveResults:
        """The hits for `query` in `scope`, best first: `limit` of them from
        `offset`, with the total. With `kind`, only entries of that kind. Ties are
        broken by entry, then page, so the pages of a result don't overlap."""
        if scope.empty:
            return ArchiveResults(hits=[], total=0)
        with self._engine.connect() as connection:
            visible = _visible(connection, scope)
            matches = archive_page_matches(query).where(visible)
            if kind is not None:
                matches = matches.where(archive_entries.c.kind == kind)
            rows = connection.execute(
                matches.add_columns(func.count().over().label("total"))
                .offset(offset)
                .limit(limit)
            ).all()
            if rows:
                total = int(rows[0].total)
            else:
                total = connection.execute(
                    select(func.count()).select_from(matches.subquery())
                ).scalar_one()
            snippets = _snippets(
                connection,
                query,
                [(r.file_id, r.inner_path, r.page_no) for r in rows],
            )
        hits = [
            ArchiveHit(
                entry_id=r.entry_id,
                rel_path=r.rel_path,
                course_code=r.course_code,
                kind=r.kind,
                semester=r.semester,
                inner_path=r.inner_path,
                page_no=r.page_no,
                snippet=snippets.get((r.file_id, r.inner_path, r.page_no), ""),
            )
            for r in rows
        ]
        return ArchiveResults(hits=hits, total=total)

    def __repr__(self) -> str:
        return "ArchiveSearch()"


def _visible(connection: Connection, scope: ArchiveScope) -> ColumnElement[bool]:
    """The `archive_entries` rows `scope` allows. Course codes are matched with
    `course_code_key` against the codes the mapping actually uses."""
    wanted = {course_code_key(c) for c in scope.course_codes} - {""}
    codes: list[str] = []
    if wanted:
        stored = connection.execute(
            select(archive_entries.c.course_code)
            .where(archive_entries.c.course_code.is_not(None))
            .distinct()
        ).scalars()
        codes = [c for c in stored if course_code_key(c) in wanted]
    allowed: list[ColumnElement[bool]] = []
    if codes:
        allowed.append(archive_entries.c.course_code.in_(codes))
    if scope.courseless:
        allowed.append(archive_entries.c.kind.in_(sorted(COURSELESS_KINDS)))
    return or_(*allowed) if allowed else false()


def _snippets(
    connection: Connection,
    query: str,
    pages: Collection[tuple[int, str, int]],
) -> dict[tuple[int, str, int], str]:
    if not pages:
        return {}
    tsquery = search_query(query)
    rows = connection.execute(
        select(
            file_pages.c.file_id,
            file_pages.c.inner_path,
            file_pages.c.page_no,
            headline(file_pages.c.text, tsquery).label("snippet"),
        ).where(
            tuple_(
                file_pages.c.file_id, file_pages.c.inner_path, file_pages.c.page_no
            ).in_(list(pages))
        )
    ).all()
    return {(r.file_id, r.inner_path, r.page_no): r.snippet for r in rows}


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
