"""Archive files that duplicate a CMS file are hidden (T080), against DATABASE_URL.

Synthetic archive files are imported (T077) and processed by the worker (T079); CMS
files are put in the shared cache the way a download does (a `files` row and its
`extract` job). Every file here is generated.
"""

import hashlib
import importlib.util
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, insert, select, text

from giu_cms_mcp.archive.importer import run_import
from giu_cms_mcp.store.archive import (
    archive_entries,
    get_visible_archive_entry,
    is_hidden_duplicate,
)
from giu_cms_mcp.store.archive_search import search_archive_pages
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.migrate import MIGRATIONS_DIR
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.loop import job_handlers, run_one

LIMIT = 10 * 10**9

ARCHIVE_MAP = """\
CSEN 401 Exams:
  course: CSEN 401
  kind: exam
  semester: Spring 2025
"""

LECTURE = b"Lecture one: the gannetword algorithm\n\nSorting in linear time.\n"
# The same text with other spacing, line breaks and case, so other bytes.
LECTURE_RESPACED = (
    b"  LECTURE ONE:   the Gannetword\talgorithm Sorting\nIN linear time. "
)
OWN_NOTES = b"Lecture one: the gannetword algorithm, my own worked answers.\n"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "files")


def import_archive(
    engine: Engine, store: FileStore, root: Path, contents: dict[str, bytes]
) -> dict[str, int]:
    """Import `contents` (file name → bytes) into `CSEN 401 Exams/`, process them and
    return each file name's entry ID."""
    folder = root / "archive"
    for name, data in contents.items():
        path = folder / "CSEN 401 Exams" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (folder / "archive-map.yaml").write_text(ARCHIVE_MAP, encoding="utf-8")
    run_import(folder, engine=engine, store=store, max_bytes=LIMIT)
    run_all_jobs(engine, store)
    with engine.connect() as connection:
        rows = connection.execute(
            select(archive_entries.c.rel_path, archive_entries.c.id)
        )
        return {rel_path.split("/")[-1]: entry_id for rel_path, entry_id in rows}


def add_cms_file(engine: Engine, store: FileStore, name: str, data: bytes) -> int:
    """Put a CMS file in the shared cache, as a download does, with its extract job
    queued but not run."""
    sha256 = hashlib.sha256(data).hexdigest()
    path = f"originals/{sha256}.txt"
    store.write(path, data)
    with engine.begin() as connection:
        file_id: int = connection.execute(
            insert(files)
            .values(
                url=f"/Uploads/2617/70/1/{name}",
                ext="txt",
                size_bytes=len(data),
                sha256=sha256,
                original_path=path,
            )
            .returning(files.c.id)
        ).scalar_one()
        connection.execute(
            insert(jobs).values(kind="extract", file_id=file_id, payload={"path": path})
        )
    return file_id


def run_all_jobs(engine: Engine, store: FileStore) -> None:
    handlers = job_handlers(engine, store)
    while run_one(engine, "worker-a", handlers):
        pass


def found_entries(engine: Engine, query: str = "gannetword") -> set[int]:
    with engine.connect() as connection:
        return {match.entry_id for match in search_archive_pages(connection, query)}


def file_id_of(engine: Engine, entry_id: int) -> int:
    with engine.connect() as connection:
        file_id: int = connection.execute(
            select(archive_entries.c.file_id).where(archive_entries.c.id == entry_id)
        ).scalar_one()
    return file_id


def is_hidden(engine: Engine, entry_id: int) -> bool:
    with engine.connect() as connection:
        hidden = is_hidden_duplicate(connection, file_id_of(engine, entry_id))
        visible = get_visible_archive_entry(connection, entry_id)
    assert hidden == (visible is None)
    return hidden


def test_duplicates_of_cms_files_are_hidden_and_others_returned(
    engine: Engine, store: FileStore, tmp_path: Path
) -> None:
    add_cms_file(engine, store, "lecture-1.txt", LECTURE)
    entries = import_archive(
        engine,
        store,
        tmp_path,
        {
            "same bytes, other name.txt": LECTURE,
            "same text, other spacing.txt": LECTURE_RESPACED,
            "lecture-1.txt": OWN_NOTES,
        },
    )

    # The CMS file's name doesn't matter: only content or normalised text does.
    assert found_entries(engine) == {entries["lecture-1.txt"]}
    assert not is_hidden(engine, entries["lecture-1.txt"])
    assert is_hidden(engine, entries["same bytes, other name.txt"])
    assert is_hidden(engine, entries["same text, other spacing.txt"])


def test_a_cms_file_arriving_after_the_import_hides_the_archive_copy(
    engine: Engine, store: FileStore, tmp_path: Path
) -> None:
    entries = import_archive(
        engine,
        store,
        tmp_path,
        {"lecture.txt": LECTURE, "respaced.txt": LECTURE_RESPACED},
    )
    assert found_entries(engine) == set(entries.values())

    # Same bytes: hidden as soon as the CMS file is in the cache, before its text is.
    add_cms_file(engine, store, "lecture-1.txt", LECTURE)
    assert found_entries(engine) == {entries["respaced.txt"]}
    assert is_hidden(engine, entries["lecture.txt"])

    # Same normalised text: hidden once the CMS file's text is extracted.
    run_all_jobs(engine, store)
    assert found_entries(engine) == set()
    assert is_hidden(engine, entries["respaced.txt"])


def test_files_with_no_text_are_not_duplicates_by_text(
    engine: Engine, store: FileStore, tmp_path: Path
) -> None:
    add_cms_file(engine, store, "blank.txt", b"\n\n")
    run_all_jobs(engine, store)
    entries = import_archive(engine, store, tmp_path, {"blank.txt": b"  \t \n"})

    assert not is_hidden(engine, entries["blank.txt"])


def test_a_cms_file_is_never_a_hidden_duplicate(
    engine: Engine, store: FileStore, tmp_path: Path
) -> None:
    cms_id = add_cms_file(engine, store, "lecture-1.txt", LECTURE)
    run_all_jobs(engine, store)
    import_archive(engine, store, tmp_path, {"lecture.txt": LECTURE})

    with engine.connect() as connection:
        assert not is_hidden_duplicate(connection, cms_id)
        assert not is_hidden_duplicate(connection, 999_999)
        assert get_visible_archive_entry(connection, 999_999) is None


def test_migration_fills_the_same_fingerprint_as_the_worker(
    engine: Engine, store: FileStore
) -> None:
    file_id = add_cms_file(engine, store, "lecture-1.txt", LECTURE_RESPACED)
    run_all_jobs(engine, store)
    path = MIGRATIONS_DIR / "versions" / "0014_add_the_file_text_fingerprint.py"
    spec = importlib.util.spec_from_file_location("migration_0014", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    with engine.connect() as connection:
        stored, backfilled = connection.execute(
            text(
                f"SELECT text_sha256, ({migration.PAGE_TEXT_SHA256}) FROM files"
                " WHERE id = :id"
            ),
            {"id": file_id},
        ).one()
    normalised = " ".join(LECTURE.decode().split()).lower()
    assert stored == backfilled == hashlib.sha256(normalised.encode()).hexdigest()
