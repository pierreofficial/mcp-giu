"""The shared file cache tables (migration 0003) against the Postgres named by DATABASE_URL."""

from collections.abc import Iterator
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Engine, insert, inspect, select, text
from sqlalchemy.exc import IntegrityError

from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.migrate import alembic_config, upgrade_to_head

URL = "/Uploads/2617/70/1/fake-lecture-1.pdf"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine


def file_values(url: str = URL) -> dict[str, Any]:
    return {
        "url": url,
        "course_id": 2617,
        "season_id": 70,
        "week_id": 1,
        "ext": "pdf",
        "size_bytes": 9,
        "sha256": "0" * 64,
        "original_path": "originals/fake.pdf",
    }


def add_file(engine: Engine, url: str = URL) -> int:
    with engine.begin() as connection:
        file_id: int = connection.execute(
            insert(files).values(file_values(url)).returning(files.c.id)
        ).scalar_one()
    return file_id


def add_page(engine: Engine, file_id: int, page_no: int, inner_path: str = "") -> None:
    with engine.begin() as connection:
        connection.execute(
            insert(file_pages).values(
                file_id=file_id, inner_path=inner_path, page_no=page_no
            )
        )


def test_migration_creates_both_tables(engine: Engine) -> None:
    schema = inspect(engine)
    assert {c["name"] for c in schema.get_columns("files")} == {
        "id",
        "url",
        "course_id",
        "season_id",
        "week_id",
        "ext",
        "size_bytes",
        "sha256",
        "status",
        "page_count",
        "error",
        "original_path",
        "extracted_at",
        "source",
        "text_sha256",
        "extraction_version",
        "visual_attempts",
    }
    assert {c["name"] for c in schema.get_columns("file_pages")} == {
        "file_id",
        "inner_path",
        "page_no",
        "text",
        "ocr",
        "has_images",
        "has_formula",
        "image_path",
        "visual",
        "visual_queued",
        "tsv",
    }
    assert schema.get_pk_constraint("file_pages")["constrained_columns"] == [
        "file_id",
        "inner_path",
        "page_no",
    ]
    assert [
        (fk["name"], fk["referred_table"], fk["constrained_columns"])
        for fk in schema.get_foreign_keys("jobs")
    ] == [("jobs_file_id_fkey", "files", ["file_id"])]


def test_a_file_url_is_stored_only_once(engine: Engine) -> None:
    add_file(engine)
    with pytest.raises(IntegrityError, match="files_url_key"):
        add_file(engine)
    with engine.connect() as connection:
        assert connection.execute(select(files.c.url)).scalars().all() == [URL]


def test_new_file_defaults(engine: Engine) -> None:
    file_id = add_file(engine)
    add_page(engine, file_id, 1)
    with engine.connect() as connection:
        file = connection.execute(select(files)).one()
        page = connection.execute(select(file_pages)).one()
    assert (file.status, file.page_count, file.error, file.extracted_at) == (
        "queued",
        None,
        None,
        None,
    )
    assert (page.inner_path, page.text, page.ocr, page.has_images, page.image_path) == (
        "",
        "",
        False,
        False,
        None,
    )


def test_unknown_file_status_is_rejected(engine: Engine) -> None:
    with (
        pytest.raises(IntegrityError, match="files_status_check"),
        engine.begin() as connection,
    ):
        connection.execute(insert(files).values(**file_values(), status="done"))


def test_a_page_is_stored_once_per_file_inner_path_and_number(engine: Engine) -> None:
    file_id = add_file(engine)
    add_page(engine, file_id, 1)
    add_page(engine, file_id, 1, inner_path="slides/week1.pptx")
    add_page(engine, file_id, 2)
    with pytest.raises(IntegrityError, match="file_pages_pkey"):
        add_page(engine, file_id, 1)


def test_a_page_or_job_needs_an_existing_file(engine: Engine) -> None:
    with pytest.raises(IntegrityError, match="file_pages_file_id_fkey"):
        add_page(engine, 999, 1)
    with (
        pytest.raises(IntegrityError, match="jobs_file_id_fkey"),
        engine.begin() as connection,
    ):
        connection.execute(insert(jobs).values(kind="extract", file_id=999))


def test_deleting_a_file_deletes_its_pages(engine: Engine) -> None:
    file_id = add_file(engine)
    add_page(engine, file_id, 1)
    other = add_file(engine, "/Uploads/2617/70/1/fake-lecture-2.pdf")
    add_page(engine, other, 1)
    with engine.begin() as connection:
        connection.execute(files.delete().where(files.c.id == file_id))
        assert connection.execute(select(file_pages.c.file_id)).scalars().all() == [
            other
        ]


def test_downgrade_removes_the_tables_and_upgrade_restores_them(
    engine: Engine,
) -> None:
    config = alembic_config()
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0002")
        schema = inspect(engine)
        assert not schema.has_table("files")
        assert not schema.has_table("file_pages")
        assert schema.get_foreign_keys("jobs") == []
    finally:
        upgrade_to_head(engine)
    assert inspect(engine).has_table("files")
