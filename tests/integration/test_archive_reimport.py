"""Re-importing the archive (T078) against DATABASE_URL: a synthetic folder, twice.

Every file here is generated: no real exam, quiz or thesis is used.
"""

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, insert, select, text

from giu_cms_mcp.archive import importer
from giu_cms_mcp.archive.importer import (
    OLD_VERSION_KEPT,
    FolderScan,
    ImportReport,
    SkippedFile,
    over_file_limit,
    run_import,
)
from giu_cms_mcp.store.archive import archive_entries
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.volume import FileStore

LIMIT = 10 * 10**9

ARCHIVE_MAP = """\
Exams:
  course: CSEN 401
  kind: exam
  semester: Spring 2025
Quizzes:
  course: CSEN 401
  kind: quiz
  semester: Fall 2024
"""

KEPT = b"%PDF-1.4 synthetic midterm"
OLD = b"%PDF-1.4 synthetic final exam"
NEW_VERSION = b"%PDF-1.4 synthetic final exam, corrected"
GONE = b"%PDF-1.4 synthetic makeup exam"
ADDED = b"synthetic quiz 2 questions"

FIRST = {
    "Exams/midterm.pdf": KEPT,
    "Exams/final.pdf": OLD,
    "Exams/makeup.pdf": GONE,
}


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


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "archive"
    root.mkdir()
    (root / "archive-map.yaml").write_text(ARCHIVE_MAP, encoding="utf-8")
    for rel_path, data in FIRST.items():
        write(root, rel_path, data)
    return root


def write(root: Path, rel_path: str, data: bytes) -> None:
    path = root / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run(folder: Path, engine: Engine, store: FileStore) -> ImportReport:
    return run_import(folder, engine=engine, store=store, max_bytes=LIMIT)


def entries(engine: Engine) -> dict[str, dict[str, object]]:
    with engine.connect() as connection:
        rows = connection.execute(select(archive_entries)).mappings()
        return {str(row["rel_path"]): dict(row) for row in rows}


def queued_shas(engine: Engine) -> list[str]:
    """The content of every queued `extract` job's file, in queue order."""
    with engine.connect() as connection:
        return list(
            connection.execute(
                select(files.c.sha256)
                .join(jobs, jobs.c.file_id == files.c.id)
                .order_by(jobs.c.id)
            ).scalars()
        )


def file_ids(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        rows = connection.execute(select(files.c.sha256, files.c.id)).all()
    return {str(row.sha256): int(row.id) for row in rows}


def add_page_image(engine: Engine, store: FileStore, data: bytes) -> str:
    """Give the file with content `data` a processed page with an image."""
    file_id = file_ids(engine)[sha(data)]
    image = f"pages/{file_id}/1.png"
    store.write(image, b"\x89PNG synthetic page")
    with engine.begin() as connection:
        connection.execute(
            insert(file_pages).values(
                file_id=file_id,
                inner_path="",
                page_no=1,
                text="synthetic page text",
                ocr=False,
                has_images=True,
                image_path=image,
            )
        )
    return image


def test_reimport_queues_jobs_only_for_changed_and_new_files(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    run(folder, engine, store)
    assert queued_shas(engine) == [sha(OLD), sha(GONE), sha(KEPT)]
    write(folder, "Exams/final.pdf", NEW_VERSION)
    write(folder, "Quizzes/quiz2.txt", ADDED)
    (folder / "Exams/makeup.pdf").unlink()

    report = run(folder, engine, store)

    # The removed and replaced files' jobs went with them; two new jobs only.
    assert queued_shas(engine) == [sha(KEPT), sha(ADDED), sha(NEW_VERSION)]
    assert [item.rel_path for item in report.new] == ["Quizzes/quiz2.txt"]
    assert [item.rel_path for item in report.changed] == ["Exams/final.pdf"]
    assert [item.rel_path for item in report.unchanged] == ["Exams/midterm.pdf"]
    assert [item.rel_path for item in report.removed] == ["Exams/makeup.pdf"]
    assert report.moved == ()
    assert report.queued == 2
    rows = entries(engine)
    assert set(rows) == {"Exams/midterm.pdf", "Exams/final.pdf", "Quizzes/quiz2.txt"}
    assert rows["Exams/final.pdf"]["sha256"] == sha(NEW_VERSION)
    assert (
        rows["Quizzes/quiz2.txt"]["kind"],
        rows["Quizzes/quiz2.txt"]["semester"],
    ) == (
        "quiz",
        "Fall 2024",
    )


def test_report_shows_new_changed_unchanged_and_removed_counts(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    run(folder, engine, store)
    write(folder, "Exams/final.pdf", NEW_VERSION)
    write(folder, "Quizzes/quiz2.txt", ADDED)
    (folder / "Exams/makeup.pdf").unlink()

    lines = run(folder, engine, store).lines()

    assert "Queued for processing: 2" in lines
    assert "New: 1 (1 queued for processing, 0 with content already stored)" in lines
    assert "  Quizzes/quiz2.txt (quiz, CSEN 401, Fall 2024)" in lines
    assert (
        "Changed, old version removed: 1 "
        "(1 queued for processing, 0 with content already stored)"
    ) in lines
    assert "  Exams/final.pdf (exam, CSEN 401, Spring 2025)" in lines
    assert "Moved, not processed again: 0" in lines
    assert "Unchanged, not processed again: 1" in lines
    assert "  Exams/midterm.pdf" in lines
    assert "Removed, no longer in the folder: 1" in lines
    assert "  Exams/makeup.pdf" in lines


def test_removed_and_replaced_files_lose_entry_text_images_and_original(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    # T075 Q2 for the file gone from the folder, and for the old version of the
    # changed file (T078 Q1).
    run(folder, engine, store)
    gone_image = add_page_image(engine, store, GONE)
    old_image = add_page_image(engine, store, OLD)
    kept_image = add_page_image(engine, store, KEPT)
    write(folder, "Exams/final.pdf", NEW_VERSION)
    (folder / "Exams/makeup.pdf").unlink()

    report = run(folder, engine, store)

    assert [(item.rel_path, item.file_deleted) for item in report.removed] == [
        ("Exams/makeup.pdf", True)
    ]
    assert [(item.rel_path, item.file_deleted) for item in report.replaced] == [
        ("Exams/final.pdf", True)
    ]
    assert report.failed_paths == ()
    assert set(file_ids(engine)) == {sha(KEPT), sha(NEW_VERSION)}
    with engine.connect() as connection:
        pages = connection.execute(select(file_pages.c.image_path)).scalars().all()
    assert pages == [kept_image]
    for gone in (gone_image, old_image, f"originals/{sha(GONE)}.pdf"):
        assert not store.path(gone).exists()
    assert not store.path(f"originals/{sha(OLD)}.pdf").exists()
    assert store.read(kept_image) == b"\x89PNG synthetic page"
    assert store.read(f"originals/{sha(KEPT)}.pdf") == KEPT
    assert store.read(f"originals/{sha(NEW_VERSION)}.pdf") == NEW_VERSION


def test_a_moved_file_keeps_its_entry_and_is_not_processed_again(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    run(folder, engine, store)
    before = entries(engine)["Exams/final.pdf"]
    files_before = file_ids(engine)
    jobs_before = queued_shas(engine)
    (folder / "Exams/final.pdf").unlink()
    write(folder, "Quizzes/2024/final.pdf", OLD)

    report = run(folder, engine, store)

    moved = entries(engine)["Quizzes/2024/final.pdf"]
    assert moved["id"] == before["id"]
    assert moved["file_id"] == before["file_id"]
    assert moved["imported_at"] == before["imported_at"]
    assert (moved["kind"], moved["semester"]) == ("quiz", "Fall 2024")
    assert "Exams/final.pdf" not in entries(engine)
    assert file_ids(engine) == files_before
    assert queued_shas(engine) == jobs_before
    assert [(m.old_path, m.rel_path) for m in report.moved] == [
        ("Exams/final.pdf", "Quizzes/2024/final.pdf")
    ]
    assert (report.new, report.changed, report.removed) == ((), (), ())
    lines = report.lines()
    assert "Moved, not processed again: 1" in lines
    assert (
        "  Exams/final.pdf -> Quizzes/2024/final.pdf (quiz, CSEN 401, Fall 2024)"
        in lines
    )
    assert store.read(f"originals/{sha(OLD)}.pdf") == OLD


def test_a_move_and_a_removal_together(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    run(folder, engine, store)
    final_id = entries(engine)["Exams/final.pdf"]["id"]
    (folder / "Exams/final.pdf").rename(folder / "Exams/2025-final.pdf")
    (folder / "Exams/makeup.pdf").unlink()

    report = run(folder, engine, store)

    assert [(m.old_path, m.rel_path) for m in report.moved] == [
        ("Exams/final.pdf", "Exams/2025-final.pdf")
    ]
    assert [item.rel_path for item in report.removed] == ["Exams/makeup.pdf"]
    assert entries(engine)["Exams/2025-final.pdf"]["id"] == final_id
    assert set(file_ids(engine)) == {sha(KEPT), sha(OLD)}
    assert report.queued == 0


def test_copies_move_one_by_one_and_keep_shared_content(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    write(folder, "Exams/copy of final.pdf", OLD)
    run(folder, engine, store)
    rows = entries(engine)
    (folder / "Exams/copy of final.pdf").unlink()
    write(folder, "Quizzes/final.pdf", OLD)

    report = run(folder, engine, store)

    # The original copy is unchanged; the gone copy's entry moves to the new path.
    assert [m.old_path for m in report.moved] == ["Exams/copy of final.pdf"]
    assert (
        entries(engine)["Quizzes/final.pdf"]["id"]
        == (rows["Exams/copy of final.pdf"]["id"])
    )
    assert "Exams/final.pdf" in [item.rel_path for item in report.unchanged]

    # A third copy with no gone entry to take is new, with its content already stored.
    write(folder, "Exams/third copy.pdf", OLD)
    report = run(folder, engine, store)
    assert [(item.rel_path, item.queued) for item in report.new] == [
        ("Exams/third copy.pdf", False)
    ]

    # Removing two of three copies keeps the content for the last one.
    (folder / "Exams/final.pdf").unlink()
    (folder / "Quizzes/final.pdf").unlink()
    report = run(folder, engine, store)
    assert [(item.rel_path, item.file_deleted) for item in report.removed] == [
        ("Exams/final.pdf", False),
        ("Quizzes/final.pdf", False),
    ]
    assert "  Exams/final.pdf [content kept: another path has it]" in report.lines()
    assert store.read(f"originals/{sha(OLD)}.pdf") == OLD
    assert sha(OLD) in file_ids(engine)


def test_old_version_kept_at_a_new_path_is_not_processed_again(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    # The owner replaced the final and kept the old one under another name: new
    # paths are imported before old versions are removed, so the old content stays.
    run(folder, engine, store)
    old_file = file_ids(engine)[sha(OLD)]
    write(folder, "Exams/final.pdf", NEW_VERSION)
    write(folder, "Exams/old/final.pdf", OLD)

    report = run(folder, engine, store)

    assert [(item.rel_path, item.queued) for item in report.new] == [
        ("Exams/old/final.pdf", False)
    ]
    assert [(item.rel_path, item.queued) for item in report.changed] == [
        ("Exams/final.pdf", True)
    ]
    assert [item.file_deleted for item in report.replaced] == [False]
    assert file_ids(engine)[sha(OLD)] == old_file
    assert queued_shas(engine)[-1] == sha(NEW_VERSION)
    assert report.queued == 1


def test_files_of_a_folder_dropped_from_the_map_are_kept_and_reported(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    write(folder, "Quizzes/quiz1.txt", ADDED)
    run(folder, engine, store)
    (folder / "archive-map.yaml").write_text(
        ARCHIVE_MAP.split("Quizzes:")[0], encoding="utf-8"
    )

    report = run(folder, engine, store)

    assert report.removed == ()
    assert report.kept_unmapped == ("Quizzes/quiz1.txt",)
    assert "Quizzes/quiz1.txt" in entries(engine)
    lines = report.lines()
    assert "Kept, folder no longer in archive-map.yaml: 1" in lines
    assert "  Quizzes/quiz1.txt" in lines


def test_unchanged_files_follow_a_changed_map_without_processing(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    run(folder, engine, store)
    jobs_before = queued_shas(engine)
    (folder / "archive-map.yaml").write_text(
        ARCHIVE_MAP.replace("Spring 2025", "Spring 2026"), encoding="utf-8"
    )

    report = run(folder, engine, store)

    assert all(item.labels_updated for item in report.unchanged)
    assert {row["semester"] for row in entries(engine).values()} == {"Spring 2026"}
    assert queued_shas(engine) == jobs_before
    assert (
        "  Exams/final.pdf [labels updated: exam, CSEN 401, Spring 2026]"
        in report.lines()
    )


def test_a_reimport_skips_files_over_the_per_file_limit_and_keeps_old_versions(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    # The per-file limit (MAX_DOWNLOAD_BYTES, owner 2026-12-20) applies on a
    # re-import too: nothing over it is hashed, copied or queued.
    file_limit = 1000
    run(folder, engine, store)
    before = entries(engine)["Exams/final.pdf"]
    jobs_before = queued_shas(engine)
    write(folder, "Exams/final.pdf", OLD.ljust(file_limit + 1, b"x"))
    write(folder, "Quizzes/scan.pdf", b"%PDF-1.4 synthetic scan".ljust(5000, b"y"))
    write(folder, "Quizzes/quiz2.txt", ADDED.ljust(file_limit, b"z"))

    report = run_import(
        folder, engine=engine, store=store, max_bytes=LIMIT, max_file_bytes=file_limit
    )

    replaced = over_file_limit("Exams/final.pdf", file_limit + 1, file_limit)
    assert set(report.skipped) == {
        SkippedFile(replaced.rel_path, f"{replaced.reason}; {OLD_VERSION_KEPT}"),
        over_file_limit("Quizzes/scan.pdf", 5000, file_limit),
    }
    assert [item.rel_path for item in report.new] == ["Quizzes/quiz2.txt"]
    assert (report.changed, report.removed, report.replaced) == ((), (), ())
    rows = entries(engine)
    assert rows["Exams/final.pdf"] == before
    assert "Quizzes/scan.pdf" not in rows
    assert queued_shas(engine) == [*jobs_before, sha(ADDED.ljust(file_limit, b"z"))]
    lines = report.lines()
    assert "Skipped: 2" in lines
    assert f"  Exams/final.pdf: {replaced.reason}; {OLD_VERSION_KEPT}" in lines


def test_files_in_an_unreadable_folder_are_not_removed(
    engine: Engine,
    store: FileStore,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write(folder, "Exams/2025/resit.pdf", ADDED)
    run(folder, engine, store)
    real_scan = importer.scan_folder

    def scan_without_2025(root: Path) -> FolderScan:
        scan = real_scan(root)
        return FolderScan(
            tuple(i for i in scan.accepted if not i.rel_path.startswith("Exams/2025/")),
            (*scan.skipped, SkippedFile("Exams/2025/", "can't be read (Denied)")),
            scan.total_bytes,
            scan.file_count,
        )

    monkeypatch.setattr(importer, "scan_folder", scan_without_2025)

    report = run(folder, engine, store)

    assert report.removed == ()
    assert "Exams/2025/resit.pdf" in entries(engine)


def test_a_failed_volume_deletion_is_shown_in_the_report(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    run(folder, engine, store)
    gone_file = file_ids(engine)[sha(GONE)]
    with engine.begin() as connection:
        connection.execute(
            insert(file_pages).values(
                file_id=gone_file,
                inner_path="",
                page_no=1,
                text="synthetic page text",
                ocr=False,
                has_images=True,
                image_path="../outside.png",
            )
        )
    (folder / "Exams/makeup.pdf").unlink()

    report = run(folder, engine, store)

    assert report.removed[0].failed_paths == ("../outside.png",)
    assert report.failed_paths == ("../outside.png",)
    lines = report.lines()
    assert "Could not be deleted from the file store: 1" in lines
    assert "  ../outside.png" in lines
    assert "Exams/makeup.pdf" not in entries(engine)
