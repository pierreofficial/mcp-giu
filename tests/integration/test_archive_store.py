"""The student archive (migration 0008, `store.archive`) against DATABASE_URL."""

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, insert, inspect, select, text
from sqlalchemy.exc import IntegrityError

from giu_cms_mcp.store.archive import (
    ArchiveEntryChanged,
    archive_entries,
    archive_key,
    find_archive_entries_by_sha256,
    find_archive_entry_by_path,
    get_archive_entry,
    get_or_create_archive_file,
    list_archive_entries,
    remove_archive_entry,
    update_archive_entry,
    upsert_archive_entry,
)
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.migrate import alembic_config, upgrade_to_head
from giu_cms_mcp.store.volume import FileStore

EXAM = b"%PDF-fake past exam"
QUIZ = b"%PDF-fake past quiz"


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


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def import_file(
    engine: Engine,
    store: FileStore,
    data: bytes,
    rel_path: str,
    *,
    pages: int = 2,
    kind: str = "exam",
    course_code: str | None = "CSEN 401",
    semester: str | None = "Spring 2025",
) -> int:
    """Store like T077 will: original, `files` row, entry, pages with images."""
    digest = sha(data)
    original = f"originals/{digest}.pdf"
    store.write(original, data)
    with engine.begin() as connection:
        file_id, created = get_or_create_archive_file(
            connection,
            sha256=digest,
            ext="pdf",
            size_bytes=len(data),
            original_path=original,
        )
        entry = upsert_archive_entry(
            connection,
            rel_path=rel_path,
            sha256=digest,
            kind=kind,  # type: ignore[arg-type]
            course_code=course_code,
            semester=semester,
        )
        if created:
            connection.execute(insert(jobs).values(kind="extract", file_id=file_id))
            for page_no in range(1, pages + 1):
                image = f"pages/{file_id}/{page_no}.png"
                store.write(image, b"png")
                connection.execute(
                    insert(file_pages).values(
                        file_id=file_id,
                        inner_path="",
                        page_no=page_no,
                        text=f"fake exam page {page_no}",
                        image_path=image,
                    )
                )
    return entry.id


def test_migration_adds_source_and_the_archive_table(engine: Engine) -> None:
    schema = inspect(engine)
    source = {c["name"]: c for c in schema.get_columns("files")}["source"]
    assert not source["nullable"]
    assert {c["name"] for c in schema.get_columns("archive_entries")} == {
        "id",
        "file_id",
        "rel_path",
        "sha256",
        "course_code",
        "kind",
        "semester",
        "imported_at",
        "updated_at",
    }
    # Shared content: no per-user column.
    assert "user_id" not in {c["name"] for c in schema.get_columns("archive_entries")}
    assert [
        (fk["name"], fk["referred_table"], fk["constrained_columns"])
        for fk in schema.get_foreign_keys("archive_entries")
    ] == [("archive_entries_file_id_fkey", "files", ["file_id"])]
    assert {u["name"] for u in schema.get_unique_constraints("archive_entries")} == {
        "archive_entries_rel_path_key"
    }
    assert {i["name"] for i in schema.get_indexes("archive_entries")} >= {
        "archive_entries_sha256_idx",
        "archive_entries_file_id_idx",
    }


def test_downgrade_removes_the_archive_and_upgrade_restores_it(
    engine: Engine, store: FileStore
) -> None:
    import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    with engine.begin() as connection:
        connection.execute(
            insert(files).values(
                url="/Uploads/2617/70/1/fake-lecture-1.pdf",
                ext="pdf",
                size_bytes=9,
                sha256="0" * 64,
                original_path="originals/fake.pdf",
            )
        )
    config = alembic_config()
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0007")
        schema = inspect(engine)
        assert not schema.has_table("archive_entries")
        assert "source" not in {c["name"] for c in schema.get_columns("files")}
        with engine.connect() as connection:
            # CMS rows stay; archive rows, their pages and jobs go.
            assert connection.execute(
                text("SELECT url FROM files")
            ).scalars().all() == ["/Uploads/2617/70/1/fake-lecture-1.pdf"]
            assert connection.execute(text("SELECT count(*) FROM jobs")).scalar() == 0
            assert (
                connection.execute(text("SELECT count(*) FROM file_pages")).scalar()
                == 0
            )
    finally:
        upgrade_to_head(engine)
    schema = inspect(engine)
    assert schema.has_table("archive_entries")
    with engine.connect() as connection:
        assert connection.execute(select(files.c.source)).scalars().all() == ["cms"]


def test_a_cms_insert_without_source_is_a_cms_file(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            insert(files).values(
                url="/Uploads/2617/70/1/fake-lecture-1.pdf",
                ext="pdf",
                size_bytes=9,
                sha256="0" * 64,
                original_path="originals/fake.pdf",
            )
        )
        assert connection.execute(select(files.c.source)).scalar_one() == "cms"


@pytest.mark.parametrize(
    ("url", "source", "constraint"),
    [
        ("archive:" + "0" * 64, "cms", "files_source_url_check"),
        ("/Uploads/2617/70/1/a.pdf", "archive", "files_source_url_check"),
        ("/Uploads/2617/70/1/a.pdf", "student", "files_source_check"),
    ],
)
def test_source_and_key_must_agree(
    engine: Engine, url: str, source: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
        connection.execute(
            insert(files).values(
                url=url,
                source=source,
                ext="pdf",
                size_bytes=9,
                sha256="0" * 64,
                original_path="originals/fake.pdf",
            )
        )


def test_an_archive_file_is_stored_with_its_mapping_and_linked_to_its_pages(
    engine: Engine, store: FileStore
) -> None:
    entry_id = import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    with engine.connect() as connection:
        entry = get_archive_entry(connection, entry_id)
        assert entry is not None
        assert (
            entry.rel_path,
            entry.course_code,
            entry.kind,
            entry.semester,
            entry.sha256,
        ) == (
            "CSEN401/exams/final-2025.pdf",
            "CSEN 401",
            "exam",
            "Spring 2025",
            sha(EXAM),
        )
        assert entry.imported_at == entry.updated_at
        file = connection.execute(
            select(files).where(files.c.id == entry.file_id)
        ).one()
        assert (file.url, file.source, file.status, file.sha256) == (
            archive_key(sha(EXAM)),
            "archive",
            "queued",
            sha(EXAM),
        )
        # Page text is reached from the entry through the shared tables.
        texts = connection.execute(
            select(file_pages.c.text)
            .join(archive_entries, archive_entries.c.file_id == file_pages.c.file_id)
            .where(archive_entries.c.id == entry_id)
            .order_by(file_pages.c.page_no)
        ).scalars()
        assert list(texts) == ["fake exam page 1", "fake exam page 2"]
        assert find_archive_entry_by_path(connection, entry.rel_path) == entry
        assert find_archive_entries_by_sha256(connection, sha(EXAM)) == [entry]
        assert list_archive_entries(connection) == [entry]
        assert find_archive_entry_by_path(connection, "missing.pdf") is None


def test_thesis_and_internship_entries_have_no_course(
    engine: Engine, store: FileStore
) -> None:
    entry_id = import_file(
        engine, store, EXAM, "thesis/fake-thesis.pdf", kind="thesis", course_code=None
    )
    with engine.connect() as connection:
        entry = get_archive_entry(connection, entry_id)
    assert entry is not None
    assert (entry.kind, entry.course_code) == ("thesis", None)


@pytest.mark.parametrize(
    ("kind", "course_code"),
    [("thesis", "CSEN 401"), ("exam", None), ("homework", "CSEN 401")],
)
def test_the_store_refuses_an_invalid_mapping(
    engine: Engine, store: FileStore, kind: str, course_code: str | None
) -> None:
    with pytest.raises(ValueError):
        import_file(engine, store, EXAM, "a.pdf", kind=kind, course_code=course_code)


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"kind": "homework"}, "archive_entries_kind_check"),
        ({"kind": "thesis"}, "archive_entries_course_check"),
        ({"course_code": None}, "archive_entries_course_check"),
        ({"rel_path": "/abs/a.pdf"}, "archive_entries_rel_path_check"),
        ({"sha256": "ABC"}, "archive_entries_sha256_check"),
    ],
)
def test_the_database_refuses_an_invalid_entry(
    engine: Engine, store: FileStore, values: dict[str, str | None], constraint: str
) -> None:
    import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    row = {
        "file_id": 1,
        "rel_path": "CSEN401/exams/copy.pdf",
        "sha256": sha(EXAM),
        "course_code": "CSEN 401",
        "kind": "exam",
    } | values
    with pytest.raises(IntegrityError, match=constraint), engine.begin() as connection:
        connection.execute(insert(archive_entries).values(row))


def test_identical_content_is_one_file_with_two_entries(
    engine: Engine, store: FileStore
) -> None:
    first = import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    second = import_file(engine, store, EXAM, "CSEN401/old/final-2025-copy.pdf")
    with engine.connect() as connection:
        assert connection.execute(select(files.c.id)).scalars().all() == [1]
        assert [
            e.id for e in find_archive_entries_by_sha256(connection, sha(EXAM))
        ] == [
            first,
            second,
        ]
        assert connection.execute(select(jobs.c.file_id)).scalars().all() == [1]


def test_upsert_updates_the_mapping_and_keeps_id_and_imported_at(
    engine: Engine, store: FileStore
) -> None:
    entry_id = import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE archive_entries SET updated_at = now() - interval '1 day'")
        )
    with engine.begin() as connection:
        before = get_archive_entry(connection, entry_id)
        after = upsert_archive_entry(
            connection,
            rel_path="CSEN401/exams/final-2025.pdf",
            sha256=sha(EXAM),
            kind="exam",
            course_code="CSEN 402",
            semester=None,
        )
    assert before is not None
    assert (after.id, after.imported_at, after.file_id) == (
        before.id,
        before.imported_at,
        before.file_id,
    )
    assert (after.course_code, after.semester) == ("CSEN 402", None)
    assert after.updated_at > before.updated_at


def test_upsert_refuses_other_content_at_the_same_path(
    engine: Engine, store: FileStore
) -> None:
    import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    with engine.begin() as connection:
        get_or_create_archive_file(
            connection,
            sha256=sha(QUIZ),
            ext="pdf",
            size_bytes=len(QUIZ),
            original_path=f"originals/{sha(QUIZ)}.pdf",
        )
    with pytest.raises(ArchiveEntryChanged), engine.begin() as connection:
        upsert_archive_entry(
            connection,
            rel_path="CSEN401/exams/final-2025.pdf",
            sha256=sha(QUIZ),
            kind="exam",
            course_code="CSEN 401",
            semester="Spring 2025",
        )
    with engine.connect() as connection:
        entry = find_archive_entry_by_path(connection, "CSEN401/exams/final-2025.pdf")
    assert entry is not None and entry.sha256 == sha(EXAM)


def test_upsert_needs_the_file_first(engine: Engine) -> None:
    with pytest.raises(LookupError), engine.begin() as connection:
        upsert_archive_entry(
            connection,
            rel_path="a.pdf",
            sha256=sha(EXAM),
            kind="exam",
            course_code="CSEN 401",
            semester=None,
        )


def test_a_moved_file_keeps_its_entry_and_file(
    engine: Engine, store: FileStore
) -> None:
    entry_id = import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    with engine.begin() as connection:
        moved = update_archive_entry(
            connection,
            entry_id,
            rel_path="CSEN401/finals/final-2025.pdf",
            kind="exam",
            course_code="CSEN 401",
            semester="Spring 2025",
        )
        assert (
            update_archive_entry(
                connection,
                999,
                rel_path="x.pdf",
                kind="notes",
                course_code="CSEN 401",
                semester=None,
            )
            is None
        )
    assert moved is not None
    assert (moved.id, moved.file_id, moved.rel_path) == (
        entry_id,
        1,
        "CSEN401/finals/final-2025.pdf",
    )


def test_removing_an_archive_file_deletes_entry_text_images_and_original(
    engine: Engine, store: FileStore
) -> None:
    removed = import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    kept = import_file(engine, store, QUIZ, "CSEN401/quizzes/quiz-1.pdf", pages=1)

    result = remove_archive_entry(engine, store, removed)

    assert result is not None
    assert (result.entry_id, result.file_id, result.file_deleted) == (removed, 1, True)
    assert result.deleted_paths == (
        f"originals/{sha(EXAM)}.pdf",
        "pages/1/1.png",
        "pages/1/2.png",
    )
    assert result.failed_paths == ()
    for path in result.deleted_paths:
        assert not store.path(path).exists()
    with engine.connect() as connection:
        assert [e.id for e in list_archive_entries(connection)] == [kept]
        assert connection.execute(select(files.c.id)).scalars().all() == [2]
        assert connection.execute(select(file_pages.c.file_id)).scalars().all() == [2]
        assert connection.execute(select(jobs.c.file_id)).scalars().all() == [2]
    # The other archive file is untouched.
    assert store.read(f"originals/{sha(QUIZ)}.pdf") == QUIZ
    assert store.read("pages/2/1.png") == b"png"
    assert remove_archive_entry(engine, store, removed) is None


def test_removing_one_copy_keeps_the_file_for_the_other(
    engine: Engine, store: FileStore
) -> None:
    first = import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    second = import_file(engine, store, EXAM, "CSEN401/old/final-2025-copy.pdf")

    result = remove_archive_entry(engine, store, first)

    assert result is not None
    assert (result.file_deleted, result.deleted_paths) == (False, ())
    assert store.read(f"originals/{sha(EXAM)}.pdf") == EXAM
    with engine.connect() as connection:
        assert [e.id for e in list_archive_entries(connection)] == [second]
        assert len(connection.execute(select(file_pages)).all()) == 2

    last = remove_archive_entry(engine, store, second)
    assert last is not None and last.file_deleted
    assert not store.path(f"originals/{sha(EXAM)}.pdf").exists()


def test_removal_keeps_an_original_shared_with_a_cms_file(
    engine: Engine, store: FileStore
) -> None:
    entry_id = import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    original = f"originals/{sha(EXAM)}.pdf"
    with engine.begin() as connection:
        connection.execute(
            insert(files).values(
                url="/Uploads/2617/70/1/fake-final.pdf",
                ext="pdf",
                size_bytes=len(EXAM),
                sha256=sha(EXAM),
                original_path=original,
            )
        )

    result = remove_archive_entry(engine, store, entry_id)

    assert result is not None and result.file_deleted
    assert result.deleted_paths == ("pages/1/1.png", "pages/1/2.png")
    assert store.read(original) == EXAM
    with engine.connect() as connection:
        assert connection.execute(select(files.c.source)).scalars().all() == ["cms"]


def test_removal_tolerates_missing_and_undeletable_volume_files(
    engine: Engine, store: FileStore
) -> None:
    entry_id = import_file(engine, store, EXAM, "CSEN401/exams/final-2025.pdf")
    store.delete("pages/1/1.png")
    with engine.begin() as connection:
        connection.execute(
            file_pages.update()
            .where(file_pages.c.page_no == 2)
            .values(image_path="../outside.png")
        )

    result = remove_archive_entry(engine, store, entry_id)

    assert result is not None
    assert result.deleted_paths == (f"originals/{sha(EXAM)}.pdf",)
    assert result.failed_paths == ("../outside.png",)
    with engine.connect() as connection:
        assert connection.execute(select(files)).all() == []
