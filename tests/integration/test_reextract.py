"""Stored files read again after the text extraction changed (T144), against the
Postgres named by DATABASE_URL.

A file read by an older version is made by extracting it, then giving its rows the
text and hints that version stored."""

import hashlib
import zipfile
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from generated_files import (
    FakePage,
    FakeSheet,
    FakeSlide,
    code_cell,
    make_ipynb,
    make_pdf,
    make_pptx,
    make_xlsx,
    make_zip,
    text_image_file,
)
from sqlalchemy import Engine, func, insert, select, text, update

from giu_cms_mcp.extract import EXTRACTION_VERSION
from giu_cms_mcp.store.archive import is_hidden_duplicate
from giu_cms_mcp.store.files import PAGE_NOT_READ, file_pages, files
from giu_cms_mcp.store.jobs import (
    BACKGROUND_PRIORITY,
    jobs,
    queue_job,
    reclaim_stale_jobs,
)
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.loop import job_handlers, run_one
from giu_cms_mcp.worker.reextract import RECHECK_SECONDS, Reextraction

PICTURE_TEXT = "Quarterly lab marks"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path)


def queue_file(
    engine: Engine, store: FileStore, data: bytes, ext: str, source: str = "cms"
) -> int:
    sha256 = hashlib.sha256(data).hexdigest()
    path = f"originals/{sha256}.{ext}"
    store.write(path, data)
    with engine.begin() as connection:
        file_id: int = connection.execute(
            insert(files)
            .values(
                url=(
                    f"archive:{sha256}"
                    if source == "archive"
                    else f"/Uploads/2617/70/1/{sha256[:8]}.{ext}"
                ),
                ext=ext,
                size_bytes=len(data),
                sha256=sha256,
                original_path=path,
                source=source,
            )
            .returning(files.c.id)
        ).scalar_one()
        queue_job(connection, kind="extract", file_id=file_id, payload={"path": path})
    return file_id


def run_all_jobs(engine: Engine, store: FileStore) -> None:
    handlers = job_handlers(engine, store)
    while run_one(engine, "worker-a", handlers):
        pass


def stored_before(
    engine: Engine,
    store: FileStore,
    data: bytes,
    ext: str,
    old_pages: dict[int, dict[str, Any]] | None = None,
    source: str = "cms",
) -> int:
    """A `ready` file read by the version before, which stored `old_pages` (column
    values by page number) instead of today's."""
    file_id = queue_file(engine, store, data, ext, source)
    run_all_jobs(engine, store)
    with engine.begin() as connection:
        for page_no, values in (old_pages or {}).items():
            connection.execute(
                update(file_pages)
                .where(file_pages.c.file_id == file_id, file_pages.c.page_no == page_no)
                .values(**values)
            )
        connection.execute(
            update(files)
            .where(files.c.id == file_id)
            .values(extraction_version=0, text_sha256="old", error=None)
        )
        connection.execute(text("DELETE FROM jobs"))
    return file_id


def failed_before(engine: Engine, store: FileStore, data: bytes, ext: str) -> int:
    file_id = queue_file(engine, store, data, ext)
    with engine.begin() as connection:
        connection.execute(
            update(files)
            .where(files.c.id == file_id)
            .values(status="failed", error="unsupported file type")
        )
        connection.execute(text("DELETE FROM jobs"))
    return file_id


def file_row(engine: Engine, file_id: int) -> Any:
    with engine.connect() as connection:
        return connection.execute(select(files).where(files.c.id == file_id)).one()


def page_texts(engine: Engine, file_id: int) -> list[str]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                select(file_pages.c.text)
                .where(file_pages.c.file_id == file_id)
                .order_by(file_pages.c.inner_path, file_pages.c.page_no)
            ).scalars()
        )


def job_rows(engine: Engine) -> list[tuple[Any, ...]]:
    with engine.connect() as connection:
        return [
            tuple(row)
            for row in connection.execute(
                select(jobs.c.kind, jobs.c.status, jobs.c.priority).order_by(jobs.c.id)
            )
        ]


def found_by_search(engine: Engine, words: str) -> list[int]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                select(file_pages.c.page_no)
                .where(file_pages.c.tsv.op("@@")(func.plainto_tsquery("simple", words)))
                .order_by(file_pages.c.page_no)
            ).scalars()
        )


def test_a_new_file_is_stored_with_the_current_version(
    engine: Engine, store: FileStore
) -> None:
    file_id = queue_file(engine, store, make_pdf([FakePage("Fake lecture")]), "pdf")
    run_all_jobs(engine, store)

    assert file_row(engine, file_id).extraction_version == EXTRACTION_VERSION
    assert Reextraction(engine, store).run_next() is False


def test_a_ready_file_gets_its_missing_text_and_stays_readable(
    engine: Engine, store: FileStore
) -> None:
    deck = make_pptx([FakeSlide("Fake intro"), FakeSlide("Routing", ["gannetword"])])
    file_id = stored_before(
        engine,
        store,
        deck,
        "pptx",
        {1: {"image_path": "rendered/1.png"}, 2: {"text": "Routing"}},
    )
    assert found_by_search(engine, "gannetword") == []

    assert Reextraction(engine, store).run_next() is True

    file = file_row(engine, file_id)
    assert (file.status, file.extraction_version) == ("ready", EXTRACTION_VERSION)
    assert "gannetword" in page_texts(engine, file_id)[1]
    assert found_by_search(engine, "gannetword") == [2]
    with engine.connect() as connection:
        image_paths = connection.execute(
            select(file_pages.c.image_path).order_by(file_pages.c.page_no)
        ).scalars()
        assert list(image_paths) == ["rendered/1.png", None]
    assert job_rows(engine) == []


def test_a_stored_table_becomes_a_table_and_its_words_are_still_found(
    engine: Engine, store: FileStore
) -> None:
    rows = [["Drug", "Dose"], ["Fakolol", "5 mg"], ["Mockicin", "250 mg"]]
    loose = "Drug\nDose\nFakolol\n5 mg\nMockicin\n250 mg"
    data = make_pdf([FakePage("Fake intro"), FakePage(table=rows)])
    file_id = stored_before(engine, store, data, "pdf", {2: {"text": loose}})

    assert Reextraction(engine, store).run_next() is True

    assert page_texts(engine, file_id) == [
        "Fake intro",
        "| Drug | Dose |\n| --- | --- |\n| Fakolol | 5 mg |\n| Mockicin | 250 mg |",
    ]
    assert found_by_search(engine, "Fakolol 5 mg") == [2]
    assert file_row(engine, file_id).status == "ready"
    assert job_rows(engine) == []


def test_the_fingerprint_follows_the_new_text_so_duplicates_are_hidden(
    engine: Engine, store: FileStore
) -> None:
    cms_deck = make_pptx([FakeSlide("Routing", ["gannetword"])])
    cms_id = stored_before(engine, store, cms_deck, "pptx", {1: {"text": "Routing"}})
    # The same text in other bytes.
    archive_deck = make_pptx([FakeSlide("Routing", ["gannetword"], image=True)])
    archive_id = queue_file(engine, store, archive_deck, "pptx", source="archive")
    run_all_jobs(engine, store)
    with engine.connect() as connection:
        assert is_hidden_duplicate(connection, archive_id) is False

    Reextraction(engine, store).run_next()

    assert (
        file_row(engine, cms_id).text_sha256 == file_row(engine, archive_id).text_sha256
    )
    with engine.connect() as connection:
        assert is_hidden_duplicate(connection, archive_id) is True


def test_ocr_is_not_repeated_for_pages_whose_text_did_not_change(
    engine: Engine, store: FileStore
) -> None:
    scans = make_pdf(
        [
            FakePage("Typed page"),
            FakePage("Fake scanned question", scanned=True),
            FakePage("Fake chart", picture=PICTURE_TEXT),
        ]
    )
    pdf_id = stored_before(engine, store, scans, "pdf")
    photo_id = stored_before(
        engine,
        store,
        make_zip([("photo.png", text_image_file(PICTURE_TEXT, "png"))]),
        "zip",
    )
    before = page_texts(engine, pdf_id), page_texts(engine, photo_id)
    assert PICTURE_TEXT in before[0][2]
    assert PICTURE_TEXT in before[1][1]
    read_at = file_row(engine, pdf_id).extracted_at

    reextraction = Reextraction(engine, store)
    assert [reextraction.run_next() for _ in range(3)] == [True, True, False]

    assert (page_texts(engine, pdf_id), page_texts(engine, photo_id)) == before
    assert job_rows(engine) == []
    assert file_row(engine, pdf_id).extracted_at == read_at


def test_a_changed_page_with_a_large_image_is_readable_while_its_ocr_waits(
    engine: Engine, store: FileStore
) -> None:
    deck = make_pptx(
        [FakeSlide("Routing", ["gannetword"], picture=PICTURE_TEXT), FakeSlide("End")]
    )
    file_id = stored_before(engine, store, deck, "pptx", {1: {"text": "Routing"}})

    Reextraction(engine, store).run_next()

    assert job_rows(engine) == [("ocr", "queued", BACKGROUND_PRIORITY)]
    assert "gannetword" in page_texts(engine, file_id)[0]
    file = file_row(engine, file_id)
    assert (file.status, file.text_sha256) == ("ready", None)
    with engine.connect() as connection:
        pending = connection.execute(select(jobs.c.payload)).scalar_one()
    assert pending["images"] == [{"inner_path": "", "page_no": 1, "count": 1}]

    # A new file goes first.
    new_id = queue_file(engine, store, make_pdf([FakePage("New file")]), "pdf")
    assert run_one(engine, "worker-a", job_handlers(engine, store))
    assert file_row(engine, new_id).status == "ready"
    assert file_row(engine, file_id).text_sha256 is None

    run_all_jobs(engine, store)
    assert PICTURE_TEXT in page_texts(engine, file_id)[0]
    file = file_row(engine, file_id)
    assert file.status == "ready"
    assert len(file.text_sha256) == 64


def test_a_picture_the_old_version_missed_is_read(
    engine: Engine, store: FileStore
) -> None:
    deck = make_pptx([FakeSlide("Routing", picture=PICTURE_TEXT)])
    file_id = stored_before(
        engine, store, deck, "pptx", {1: {"text": "Routing", "has_images": False}}
    )

    Reextraction(engine, store).run_next()
    run_all_jobs(engine, store)

    assert PICTURE_TEXT in page_texts(engine, file_id)[0]


@pytest.mark.parametrize("ending", ["failed", "abandoned", "timed out", "done"])
def test_image_text_is_kept_until_new_ocr_replaces_it(
    engine: Engine,
    store: FileStore,
    tmp_path: Path,
    ending: str,
) -> None:
    deck = make_pptx([FakeSlide("Routing", ["gannetword"], picture=PICTURE_TEXT)])
    old = "Routing\n\n[Image text, slide 1]\nOld image text"
    file_id = stored_before(engine, store, deck, "pptx", {1: {"text": old}})
    Reextraction(engine, store).run_next()
    kept = "Routing\n\ngannetword\n\n[Image text, slide 1]\nOld image text"
    assert page_texts(engine, file_id)[0].split() == kept.split()

    if ending == "failed":
        (tmp_path / file_row(engine, file_id).original_path).unlink()
    elif ending == "timed out":
        with engine.begin() as connection:
            connection.execute(
                update(jobs).values(
                    payload=jobs.c.payload.op("||")(
                        func.jsonb_build_object("ocr_seconds_left", 0)
                    )
                )
            )
    if ending == "abandoned":
        with engine.begin() as connection:
            connection.execute(
                update(jobs).values(
                    status="running",
                    attempts=3,
                    heartbeat_at=func.now() - timedelta(hours=1),
                )
            )
        assert len(reclaim_stale_jobs(engine, 60, 3).failed) == 1
    else:
        run_all_jobs(engine, store)

    (page,) = page_texts(engine, file_id)
    if ending == "done":
        assert page.split() == kept.replace("Old image text", PICTURE_TEXT).split()
    else:
        assert page.split() == kept.split()
    file = file_row(engine, file_id)
    assert file.status == "ready"
    assert len(file.text_sha256) == 64


def test_failed_files_are_queued_behind_new_ones(
    engine: Engine, store: FileStore
) -> None:
    notebook = make_ipynb([code_cell("gannetword = 1")])
    scan = make_pdf([FakePage("Fake scanned question", scanned=True)])
    notebook_id = failed_before(engine, store, notebook, "ipynb")
    scan_id = failed_before(engine, store, scan, "pdf")

    reextraction = Reextraction(engine, store)
    assert [reextraction.run_next() for _ in range(3)] == [True, True, False]
    assert job_rows(engine) == [("extract", "queued", BACKGROUND_PRIORITY)] * 2
    assert run_one(engine, "worker-a", job_handlers(engine, store))
    assert ("ocr", "queued", BACKGROUND_PRIORITY) in job_rows(engine)

    run_all_jobs(engine, store)
    assert "gannetword" in page_texts(engine, notebook_id)[0]
    assert page_texts(engine, scan_id) == ["Fake scanned question"]
    for file_id in (notebook_id, scan_id):
        file = file_row(engine, file_id)
        assert (file.status, file.error) == ("ready", None)


def test_a_file_that_cannot_be_read_again_keeps_its_text_and_is_not_retried(
    engine: Engine, store: FileStore
) -> None:
    file_id = stored_before(
        engine, store, make_pdf([FakePage("Fake lecture")]), "pdf", {1: {"text": "Old"}}
    )
    store.write(file_row(engine, file_id).original_path, b"damaged")

    reextraction = Reextraction(engine, store)
    assert [reextraction.run_next() for _ in range(2)] == [True, False]

    assert file_row(engine, file_id).status == "ready"
    assert page_texts(engine, file_id) == ["Old"]


def test_pages_that_no_longer_exist_are_removed_and_new_ones_added(
    engine: Engine, store: FileStore
) -> None:
    data = make_zip(
        [("lab.ipynb", make_ipynb([code_cell("gannetword = 1")])), ("a.txt", b"Notes")],
        zipfile.ZIP_STORED,
    )
    file_id = stored_before(engine, store, data, "zip")
    now = page_texts(engine, file_id)
    with engine.begin() as connection:
        connection.execute(
            update(file_pages)
            .where(file_pages.c.inner_path == "lab.ipynb")
            .values(inner_path="gone.txt")
        )

    Reextraction(engine, store).run_next()

    assert page_texts(engine, file_id) == now


def test_unchanged_types_and_busy_files_are_left_alone(
    engine: Engine, store: FileStore
) -> None:
    stored_before(engine, store, make_xlsx([FakeSheet("Marks", [["Ali", 9]])]), "xlsx")
    busy_id = stored_before(engine, store, make_pdf([FakePage("Fake lecture")]), "pdf")
    with engine.begin() as connection:
        queue_job(connection, kind="ocr", file_id=busy_id, payload={})
    now = [0.0]
    reextraction = Reextraction(engine, store, clock=lambda: now[0])
    assert reextraction.run_next() is False

    # The next look, once the file is free, waits for the interval.
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM jobs"))
    assert reextraction.run_next() is False
    now[0] = RECHECK_SECONDS
    assert reextraction.run_next() is True
    assert file_row(engine, busy_id).extraction_version == EXTRACTION_VERSION


def test_pages_ocr_did_not_reach_stay_named(engine: Engine, store: FileStore) -> None:
    scan = make_pdf([FakePage("Fake scanned question", scanned=True)])
    file_id = stored_before(
        engine, store, scan, "pdf", {1: {"text": PAGE_NOT_READ, "ocr": False}}
    )

    Reextraction(engine, store).run_next()

    assert page_texts(engine, file_id) == [PAGE_NOT_READ]
    assert job_rows(engine) == []


def test_hints_are_updated_when_the_text_did_not_change(
    engine: Engine, store: FileStore
) -> None:
    file_id = stored_before(
        engine,
        store,
        make_pdf([FakePage("Fake lecture", image=True)]),
        "pdf",
        {1: {"has_images": False, "has_formula": True}},
    )

    Reextraction(engine, store).run_next()

    with engine.connect() as connection:
        hints = connection.execute(
            select(file_pages.c.has_images, file_pages.c.has_formula)
        ).one()
    assert tuple(hints) == (True, False)
    assert page_texts(engine, file_id) == ["Fake lecture"]
