"""The archive import (T077) against DATABASE_URL, with a synthetic folder.

Every file here is generated: no real exam, quiz or thesis is used.
"""

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest
import requests.adapters
from sqlalchemy import Engine, select, text

import giu_cms_mcp.cms.client
from giu_cms_mcp.__main__ import main as cli
from giu_cms_mcp.archive.importer import (
    CONTENT_CHANGED,
    MAX_SIZE_VARIABLE,
    UNSUPPORTED_TYPE,
    ImportRefused,
    SkippedFile,
    run_import,
)
from giu_cms_mcp.store.archive import archive_entries, archive_key
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.volume import FileStore

LIMIT = 10 * 10**9

ARCHIVE_MAP = """\
CSEN 401 Exams:
  course: CSEN 401
  kind: exam
  semester: Spring 2025
CSEN 401 Quizzes:
  course: CSEN 401
  kind: quiz
CSEN 401 Lecture Notes:
  course: CSEN 401
  kind: notes
  semester: Spring 2025
CSEN 401 Course Material:
  course: CSEN 401
  kind: course_material
  semester: Spring 2025
Bachelor Thesis:
  kind: thesis
  semester: Spring 2024
"""

FINAL = b"%PDF-1.4 synthetic final exam"
QUIZ = b"synthetic quiz 1 questions"
NOTES = b"PK synthetic lecture 1 slides"
LAB = b"PK synthetic lab starter code"
THESIS = b"PK synthetic thesis document"

# rel_path: (bytes, kind, course, semester)
ACCEPTED = {
    "CSEN 401 Exams/final.pdf": (FINAL, "exam", "CSEN 401", "Spring 2025"),
    "CSEN 401 Exams/2025/copy of final.pdf": (FINAL, "exam", "CSEN 401", "Spring 2025"),
    "CSEN 401 Quizzes/quiz1.txt": (QUIZ, "quiz", "CSEN 401", None),
    "CSEN 401 Lecture Notes/lecture1.pptx": (NOTES, "notes", "CSEN 401", "Spring 2025"),
    "CSEN 401 Course Material/lab1.zip": (
        LAB, "course_material", "CSEN 401", "Spring 2025",
    ),
    "Bachelor Thesis/thesis.docx": (THESIS, "thesis", None, "Spring 2024"),
}  # fmt: skip
UNSUPPORTED = {
    "CSEN 401 Exams/recording.mp4": b"synthetic video",
    "CSEN 401 Quizzes/setup.exe": b"MZ synthetic",
}
UNMAPPED = {
    "Unsorted/old exam.pdf": b"%PDF-1.4 synthetic unmapped",
    "loose.pdf": b"%PDF-1.4 synthetic loose file",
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
    contents = {rel: data for rel, (data, *_) in ACCEPTED.items()}
    for rel_path, data in {**contents, **UNSUPPORTED, **UNMAPPED}.items():
        path = root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (root / "archive-map.yaml").write_text(ARCHIVE_MAP, encoding="utf-8")
    return root


@pytest.fixture
def no_cms(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any CMS client use or any HTTP request fail the test."""

    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("the import contacted the CMS")

    client = giu_cms_mcp.cms.client.CmsClient
    for name in ("__init__", "from_password", "get", "login"):
        monkeypatch.setattr(client, name, fail)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", fail)
    monkeypatch.setattr(giu_cms_mcp.cms.client.AllowListAdapter, "send", fail)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def table(engine: Engine, name: str) -> list[dict[str, object]]:
    with engine.connect() as connection:
        rows = connection.execute(text(f"SELECT * FROM {name} ORDER BY id")).mappings()
        return [dict(row) for row in rows]


def test_import_stores_each_file_once_with_its_mapping_and_one_job(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    report = run_import(folder, engine=engine, store=store, max_bytes=LIMIT)

    entries = {row["rel_path"]: row for row in table(engine, "archive_entries")}
    assert set(entries) == set(ACCEPTED)
    for rel_path, (data, kind, course, semester) in ACCEPTED.items():
        entry = entries[rel_path]
        assert (entry["sha256"], entry["kind"]) == (sha(data), kind)
        assert (entry["course_code"], entry["semester"]) == (course, semester)

    # Five distinct contents: the copy of the final shares the final's file.
    contents = {data for data, *_ in ACCEPTED.values()}
    stored = table(engine, "files")
    assert len(stored) == len(contents) == 5
    for row in stored:
        assert row["source"] == "archive"
        assert row["url"] == archive_key(str(row["sha256"]))
        assert row["status"] == "queued"
        original = f"originals/{row['sha256']}.{row['ext']}"
        assert row["original_path"] == original
        assert store.read(original) in contents
    final_id = next(row["id"] for row in stored if row["sha256"] == sha(FINAL))
    assert entries["CSEN 401 Exams/final.pdf"]["file_id"] == final_id
    assert entries["CSEN 401 Exams/2025/copy of final.pdf"]["file_id"] == final_id

    queued = table(engine, "jobs")
    assert sorted(int(str(job["file_id"])) for job in queued) == [
        row["id"] for row in stored
    ]
    for job in queued:
        assert job["kind"] == "extract"
        assert job["status"] == "queued"
        file_row = next(row for row in stored if row["id"] == job["file_id"])
        assert job["payload"] == {"path": file_row["original_path"]}

    assert len(report.imported) == 6
    assert report.queued == 5
    assert report.unchanged == ()


def test_unsupported_types_are_skipped_and_listed_in_the_report(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    report = run_import(folder, engine=engine, store=store, max_bytes=LIMIT)

    assert set(report.skipped) == {
        SkippedFile(rel_path, UNSUPPORTED_TYPE) for rel_path in UNSUPPORTED
    }
    with engine.connect() as connection:
        paths = set(connection.execute(select(archive_entries.c.rel_path)).scalars())
    assert not paths & set(UNSUPPORTED)
    lines = report.lines()
    assert f"Skipped: {len(UNSUPPORTED)}" in lines
    for rel_path in UNSUPPORTED:
        assert f"  {rel_path}: {UNSUPPORTED_TYPE}" in lines


def test_report_lists_imported_and_unmapped_files_with_counts(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    lines = run_import(folder, engine=engine, store=store, max_bytes=LIMIT).lines()

    assert "Imported: 6 (5 queued for processing, 1 with content already stored)" in (
        lines
    )
    # Paths are imported in sorted order, so the copy in `2025/` comes first.
    assert "  CSEN 401 Exams/2025/copy of final.pdf (exam, CSEN 401, Spring 2025)" in (
        lines
    )
    assert "  CSEN 401 Quizzes/quiz1.txt (quiz, CSEN 401, semester unknown)" in lines
    assert "  Bachelor Thesis/thesis.docx (thesis, no course, Spring 2024)" in lines
    assert (
        "  CSEN 401 Exams/final.pdf (exam, CSEN 401, Spring 2025)"
        " [content already stored]"
    ) in lines
    assert any(
        line.startswith("Unmapped files") and line.endswith(": 2") for line in lines
    )
    for rel_path in UNMAPPED:
        assert f"  {rel_path}" in lines
    with engine.connect() as connection:
        paths = set(connection.execute(select(archive_entries.c.rel_path)).scalars())
    assert not paths & set(UNMAPPED)


def test_notes_and_course_material_are_imported_like_other_kinds(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    # Q4: copies of CMS material are imported; T080 hides CMS duplicates later.
    run_import(folder, engine=engine, store=store, max_bytes=LIMIT)

    with engine.connect() as connection:
        rows = connection.execute(
            select(archive_entries.c.kind, jobs.c.kind.label("job"))
            .join(jobs, jobs.c.file_id == archive_entries.c.file_id)
            .where(archive_entries.c.kind.in_(["notes", "course_material"]))
            .order_by(archive_entries.c.kind)
        ).all()
    assert [tuple(row) for row in rows] == [
        ("course_material", "extract"),
        ("notes", "extract"),
    ]


def test_folder_over_the_limit_is_refused_and_nothing_is_stored(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    with pytest.raises(ImportRefused, match=r"over the import limit") as excinfo:
        run_import(folder, engine=engine, store=store, max_bytes=100)

    total = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
    assert f"({total} bytes)" in str(excinfo.value)
    assert table(engine, "files") == []
    assert table(engine, "archive_entries") == []
    assert table(engine, "jobs") == []
    assert not store.root.exists()


def test_running_again_queues_nothing_and_reports_unchanged(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    run_import(folder, engine=engine, store=store, max_bytes=LIMIT)
    before = (table(engine, "files"), table(engine, "jobs"))

    report = run_import(folder, engine=engine, store=store, max_bytes=LIMIT)

    assert (table(engine, "files"), table(engine, "jobs")) == before
    assert report.imported == ()
    assert {item.rel_path for item in report.unchanged} == set(ACCEPTED)


def test_changed_content_at_an_imported_path_is_skipped_and_not_stored(
    engine: Engine, store: FileStore, folder: Path
) -> None:
    run_import(folder, engine=engine, store=store, max_bytes=LIMIT)
    changed = b"%PDF-1.4 synthetic final exam, corrected"
    (folder / "CSEN 401 Exams/final.pdf").write_bytes(changed)

    report = run_import(folder, engine=engine, store=store, max_bytes=LIMIT)

    assert SkippedFile("CSEN 401 Exams/final.pdf", CONTENT_CHANGED) in report.skipped
    with engine.connect() as connection:
        entry_sha = connection.execute(
            select(archive_entries.c.sha256).where(
                archive_entries.c.rel_path == "CSEN 401 Exams/final.pdf"
            )
        ).scalar_one()
        assert entry_sha == sha(FINAL)
        assert (
            connection.execute(
                select(files.c.id).where(files.c.sha256 == sha(changed))
            ).all()
            == []
        )
    assert not store.path(f"originals/{sha(changed)}.pdf").exists()


def test_cli_import_makes_no_cms_request(
    engine: Engine,
    folder: Path,
    tmp_path: Path,
    no_cms: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("FILE_STORE_DIR", str(tmp_path / "files"))
    monkeypatch.setenv("GIU_USERNAME", "fake-student")
    monkeypatch.setenv("GIU_PASSWORD", "fake-cms-password")
    monkeypatch.delenv(MAX_SIZE_VARIABLE, raising=False)

    assert cli(["archive", "import", str(folder)]) == 0

    out = capsys.readouterr().out
    assert f"Archive import of {folder}" in out
    assert "Imported: 6" in out
    assert "fake-cms-password" not in out
    assert len(table(engine, "archive_entries")) == len(ACCEPTED)
    assert len(table(engine, "jobs")) == 5
