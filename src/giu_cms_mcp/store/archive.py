"""The student archive table `archive_entries` and its store helpers (D13, T075).

Archive files reuse the shared file cache (`files`, `file_pages`, `jobs`) with
`files.source = 'archive'` and the key `archive:<sha256>` in `files.url`, so
extraction, OCR, rendering and search work unchanged. `archive_entries` holds one row
per file in the owner's folder: its path, course code, kind and semester. Several
entries can point to the same file when the folder holds identical copies.

Archive rows are shared content: no `user_id`, never linked to a student.

An archive file that duplicates a CMS file in the shared cache is hidden from every
student (T080, P09 R9): `cms_duplicate` is the check, made at query time so a CMS copy
that arrives after the import hides the archive file at once. Archive search
(`store.archive_search`) and archive reading apply it.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import (
    BigInteger,
    Column,
    ColumnElement,
    Connection,
    DateTime,
    Engine,
    ForeignKey,
    FromClause,
    MetaData,
    Row,
    Table,
    Text,
    delete,
    exists,
    func,
    or_,
    select,
    union,
    update,
)
from sqlalchemy.dialects.postgresql import insert

from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.volume import FileStore, InvalidStorePath

ArchiveKind = Literal[
    "exam", "quiz", "notes", "course_material", "thesis", "internship"
]
ARCHIVE_KINDS: tuple[ArchiveKind, ...] = get_args(ArchiveKind)
# These kinds have no course; every other kind has one (T076 Q1, Q3).
COURSELESS_KINDS: frozenset[ArchiveKind] = frozenset({"thesis", "internship"})

ARCHIVE_KEY_PREFIX = "archive:"
_SHA256 = re.compile(r"[0-9a-f]{64}")

metadata = MetaData()

# Mirrors migration 0008; Core only, no ORM.
archive_entries = Table(
    "archive_entries",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("file_id", BigInteger, ForeignKey(files.c.id), nullable=False),
    Column("rel_path", Text, nullable=False, unique=True),
    Column("sha256", Text, nullable=False),
    Column("course_code", Text),
    Column("kind", Text, nullable=False),
    Column("semester", Text),
    Column("imported_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


class ArchiveEntryChanged(ValueError):
    """The path already has an entry with other content.

    A changed file is a removal of the old version (`remove_archive_entry`, T075 Q2)
    followed by a new entry (T078 Q1), never an in-place update.
    """


@dataclass(frozen=True)
class ArchiveEntry:
    id: int
    file_id: int
    rel_path: str
    sha256: str
    course_code: str | None
    kind: ArchiveKind
    semester: str | None
    imported_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ArchiveRemoval:
    """What `remove_archive_entry` removed.

    `file_deleted` is false when another entry still points to the same file, which
    then keeps its text, images and original. `deleted_paths` are the volume files
    that were deleted; `failed_paths` could not be deleted (the database rows are
    gone either way, so they are only orphaned bytes).
    """

    entry_id: int
    file_id: int
    file_deleted: bool
    deleted_paths: tuple[str, ...]
    failed_paths: tuple[str, ...]


def archive_key(sha256: str) -> str:
    """The `files.url` key of the archive file with this content: `archive:<sha256>`.

    `sha256` is the lowercase hex digest; anything else raises `ValueError`.
    """
    _check_sha256(sha256)
    return ARCHIVE_KEY_PREFIX + sha256


def get_or_create_archive_file(
    connection: Connection,
    *,
    sha256: str,
    ext: str,
    size_bytes: int,
    original_path: str,
) -> tuple[int, bool]:
    """The `files` row for archive content `sha256`, created if missing.

    Returns `(file_id, created)`. A new row is `queued`; the caller queues its
    `extract` job only when `created` is true, so identical content is processed
    once. The original must already be at `original_path` on the volume.
    """
    key = archive_key(sha256)
    file_id = connection.execute(
        insert(files)
        .values(
            url=key,
            source="archive",
            ext=ext,
            size_bytes=size_bytes,
            sha256=sha256,
            original_path=original_path,
        )
        .on_conflict_do_nothing(constraint="files_url_key")
        .returning(files.c.id)
    ).scalar_one_or_none()
    if file_id is not None:
        return file_id, True
    existing: int = connection.execute(
        select(files.c.id).where(files.c.url == key)
    ).scalar_one()
    return existing, False


def upsert_archive_entry(
    connection: Connection,
    *,
    rel_path: str,
    sha256: str,
    kind: ArchiveKind,
    course_code: str | None,
    semester: str | None,
) -> ArchiveEntry:
    """Create the entry for `rel_path`, or update its course, kind and semester.

    The entry points to the archive file with content `sha256`, which must exist
    (`get_or_create_archive_file`); otherwise `LookupError`. An update keeps the
    entry's `id` and `imported_at` and sets `updated_at`. If `rel_path` already has
    an entry with other content, nothing changes and `ArchiveEntryChanged` is raised.
    """
    _check_mapping(kind, course_code)
    file_id = connection.execute(
        select(files.c.id).where(files.c.url == archive_key(sha256))
    ).scalar_one_or_none()
    if file_id is None:
        raise LookupError("No archive file has this content; store it first.")
    statement = insert(archive_entries).values(
        file_id=file_id,
        rel_path=rel_path,
        sha256=sha256,
        course_code=course_code,
        kind=kind,
        semester=semester,
    )
    row = connection.execute(
        statement.on_conflict_do_update(
            constraint="archive_entries_rel_path_key",
            set_={
                "course_code": statement.excluded.course_code,
                "kind": statement.excluded.kind,
                "semester": statement.excluded.semester,
                "updated_at": func.now(),
            },
            where=archive_entries.c.sha256 == statement.excluded.sha256,
        ).returning(*archive_entries.c)
    ).one_or_none()
    if row is None:
        raise ArchiveEntryChanged(
            "This path already has an archive entry with other content."
        )
    return _entry(row)


def update_archive_entry(
    connection: Connection,
    entry_id: int,
    *,
    rel_path: str,
    kind: ArchiveKind,
    course_code: str | None,
    semester: str | None,
) -> ArchiveEntry | None:
    """Change an entry's path and mapping, keeping its file, `id` and `imported_at`.

    For a file that moved with unchanged content (T078 Q1). Returns `None` if there
    is no such entry. A path that already has another entry raises `IntegrityError`
    (`archive_entries_rel_path_key`).
    """
    _check_mapping(kind, course_code)
    row = connection.execute(
        update(archive_entries)
        .where(archive_entries.c.id == entry_id)
        .values(
            rel_path=rel_path,
            kind=kind,
            course_code=course_code,
            semester=semester,
            updated_at=func.now(),
        )
        .returning(*archive_entries.c)
    ).one_or_none()
    return None if row is None else _entry(row)


def get_archive_entry(connection: Connection, entry_id: int) -> ArchiveEntry | None:
    row = connection.execute(
        select(archive_entries).where(archive_entries.c.id == entry_id)
    ).one_or_none()
    return None if row is None else _entry(row)


def get_visible_archive_entry(
    connection: Connection, entry_id: int
) -> ArchiveEntry | None:
    """The entry, or `None` if there is none or its file is a hidden duplicate of a
    CMS file (`cms_duplicate`). For reading an archive file by its `archiveId`."""
    row = connection.execute(
        select(archive_entries)
        .join(files, files.c.id == archive_entries.c.file_id)
        .where(archive_entries.c.id == entry_id, ~cms_duplicate(files))
    ).one_or_none()
    return None if row is None else _entry(row)


def cms_duplicate(archive_file: FromClause = files) -> ColumnElement[bool]:
    """True for an archive `files` row that duplicates a CMS file in the shared cache,
    which hides it from every student (T080 Q1, Q2).

    A duplicate is a CMS file with the same `sha256` (in any status: its bytes are in
    the cache), or a `ready` CMS file with the same normalised text (`text_sha256`, see
    `store.files.page_text_sha256`). File names don't count. Pass the `files` table or
    alias the query selects archive files from; use `~cms_duplicate(...)` to keep only
    visible files.
    """
    cms = files.alias("cms_files")
    same_content = exists().where(
        cms.c.source == "cms", cms.c.sha256 == archive_file.c.sha256
    )
    same_text = exists().where(
        cms.c.source == "cms",
        cms.c.text_sha256.is_not(None),
        cms.c.text_sha256 == archive_file.c.text_sha256,
    )
    return or_(same_content, same_text)


def is_hidden_duplicate(connection: Connection, file_id: int) -> bool:
    """Whether archive file `file_id` is hidden as a duplicate of a CMS file
    (`cms_duplicate`). False for a CMS file or an unknown ID."""
    return bool(
        connection.execute(
            select(cms_duplicate(files)).where(
                files.c.id == file_id, files.c.source == "archive"
            )
        ).scalar_one_or_none()
    )


def find_archive_entry_by_path(
    connection: Connection, rel_path: str
) -> ArchiveEntry | None:
    row = connection.execute(
        select(archive_entries).where(archive_entries.c.rel_path == rel_path)
    ).one_or_none()
    return None if row is None else _entry(row)


def find_archive_entries_by_sha256(
    connection: Connection, sha256: str
) -> list[ArchiveEntry]:
    """Every entry with content `sha256` (identical copies), oldest first."""
    _check_sha256(sha256)
    rows = connection.execute(
        select(archive_entries)
        .where(archive_entries.c.sha256 == sha256)
        .order_by(archive_entries.c.id)
    ).all()
    return [_entry(row) for row in rows]


def list_archive_entries(connection: Connection) -> list[ArchiveEntry]:
    """Every archive entry, by path (for finding files gone from the folder)."""
    rows = connection.execute(
        select(archive_entries).order_by(archive_entries.c.rel_path)
    ).all()
    return [_entry(row) for row in rows]


def remove_archive_entry(
    engine: Engine, store: FileStore, entry_id: int
) -> ArchiveRemoval | None:
    """Remove an archive file that left the folder (T075 Q2).

    Deletes the entry and, unless another entry still points to the same file, the
    file's jobs, `files` row and page text (`file_pages` cascade). After the commit,
    deletes its page images and kept original from the volume, except paths that a
    remaining `files` or `file_pages` row still uses (a CMS file with the same content
    shares `originals/<sha256>.<ext>`). Returns `None` if there is no such entry.
    """
    with engine.begin() as connection:
        file_id = connection.execute(
            delete(archive_entries)
            .where(archive_entries.c.id == entry_id)
            .returning(archive_entries.c.file_id)
        ).scalar_one_or_none()
        if file_id is None:
            return None
        # Locking the file row orders this against a concurrent removal of another
        # entry for the same file and against a new entry pointing to it.
        original_path: str = connection.execute(
            select(files.c.original_path).where(files.c.id == file_id).with_for_update()
        ).scalar_one()
        if connection.execute(
            select(exists().where(archive_entries.c.file_id == file_id))
        ).scalar_one():
            return ArchiveRemoval(entry_id, file_id, False, (), ())
        image_paths = connection.execute(
            select(file_pages.c.image_path).where(
                file_pages.c.file_id == file_id, file_pages.c.image_path.is_not(None)
            )
        ).scalars()
        candidates = {original_path, *image_paths}
        connection.execute(delete(jobs).where(jobs.c.file_id == file_id))
        connection.execute(delete(files).where(files.c.id == file_id))
        still_used = set(
            connection.execute(
                union(
                    select(files.c.original_path).where(
                        files.c.original_path.in_(candidates)
                    ),
                    select(file_pages.c.image_path).where(
                        file_pages.c.image_path.in_(candidates)
                    ),
                )
            ).scalars()
        )
    deleted: list[str] = []
    failed: list[str] = []
    for path in sorted(candidates - still_used):
        try:
            if store.delete(path):
                deleted.append(path)
        except (OSError, InvalidStorePath):
            failed.append(path)
    return ArchiveRemoval(entry_id, file_id, True, tuple(deleted), tuple(failed))


def _check_sha256(sha256: str) -> None:
    if not _SHA256.fullmatch(sha256):
        raise ValueError("Not a lowercase hex SHA-256 digest.")


def _check_mapping(kind: str, course_code: str | None) -> None:
    if kind not in ARCHIVE_KINDS:
        raise ValueError("Unknown archive kind.")
    if (kind in COURSELESS_KINDS) != (course_code is None):
        raise ValueError("Thesis and internship entries have no course; others do.")


def _entry(row: Row[tuple[object, ...]]) -> ArchiveEntry:
    mapping = row._mapping
    return ArchiveEntry(
        id=mapping["id"],
        file_id=mapping["file_id"],
        rel_path=mapping["rel_path"],
        sha256=mapping["sha256"],
        course_code=mapping["course_code"],
        kind=mapping["kind"],
        semester=mapping["semester"],
        imported_at=mapping["imported_at"],
        updated_at=mapping["updated_at"],
    )
