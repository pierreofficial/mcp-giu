"""Synthetic student archive rows for tests of `search_archive` (T081).

`add_archive_file` writes what the importer (T077) and the worker (T079) leave
for one archive file: a `ready` `files` row with `source = 'archive'`, its
`file_pages` and its `archive_entries` row. Every text here is made up.
"""

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import Engine, insert

from giu_cms_mcp.store.archive import ArchiveKind, archive_entries
from giu_cms_mcp.store.files import file_pages, files

T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)


def add_archive_file(
    engine: Engine,
    rel_path: str,
    pages: Sequence[str],
    *,
    course_code: str | None = "CSEN 401",
    kind: ArchiveKind = "exam",
    semester: str | None = "Spring 2025",
    inner_path: str = "",
) -> int:
    """Add one processed archive file whose pages (1, 2, ...) have the texts
    `pages`; return its `archive_entries` id (the `archiveId`)."""
    sha256 = hashlib.sha256(rel_path.encode()).hexdigest()
    with engine.begin() as connection:
        file_id: int = connection.execute(
            insert(files)
            .values(
                url=f"archive:{sha256}",
                ext=rel_path.rsplit(".", 1)[-1],
                size_bytes=100,
                sha256=sha256,
                status="ready",
                page_count=len(pages),
                original_path=f"originals/{sha256}",
                source="archive",
            )
            .returning(files.c.id)
        ).scalar_one()
        for page_no, page_text in enumerate(pages, start=1):
            connection.execute(
                insert(file_pages).values(
                    file_id=file_id,
                    inner_path=inner_path,
                    page_no=page_no,
                    text=page_text,
                    ocr=False,
                    has_images=False,
                )
            )
        entry_id: int = connection.execute(
            insert(archive_entries)
            .values(
                file_id=file_id,
                rel_path=rel_path,
                sha256=sha256,
                course_code=course_code,
                kind=kind,
                semester=semester,
                imported_at=T0,
                updated_at=T0,
            )
            .returning(archive_entries.c.id)
        ).scalar_one()
    return entry_id
