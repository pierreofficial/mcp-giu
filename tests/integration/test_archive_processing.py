"""Archive processing through the shared worker pipeline (T079), against DATABASE_URL.

A synthetic folder holding one small file of each accepted type is imported (T077),
then the worker runs the queued jobs with the CMS file handlers (T030 to T036, T031,
T074). Every file here is generated: no real exam, quiz, thesis or CMS file is used.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import pytest
from generated_files import (
    FakePage,
    FakeSheet,
    FakeSlide,
    code_cell,
    make_docx,
    make_ipynb,
    make_pdf,
    make_pptx,
    make_xlsx,
    make_zip,
    text_image_file,
)
from sqlalchemy import Engine, select, text

from giu_cms_mcp.archive.importer import ACCEPTED_TYPES, run_import
from giu_cms_mcp.extract import EXTRACTORS
from giu_cms_mcp.store.archive import archive_entries
from giu_cms_mcp.store.archive_search import (
    ArchivePageMatch,
    archive_page_matches,
    search_archive_pages,
)
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.worker.loop import job_handlers, run_one
from giu_cms_mcp.worker.ocr import handle_ocr

LIMIT = 10 * 10**9

ARCHIVE_MAP = """\
CSEN 401 Exams:
  course: CSEN 401
  kind: exam
  semester: Spring 2025
CSEN 401 Lecture Notes:
  course: CSEN 401
  kind: notes
Bachelor Thesis:
  kind: thesis
  semester: Spring 2024
"""


@dataclass(frozen=True)
class Sample:
    """A synthetic archive file and the word only its text holds."""

    rel_path: str
    data: bytes
    word: str
    inner_path: str = ""
    ocr: bool = False


SCANNED_EXAM = make_pdf(
    [FakePage("Typed cover page"), FakePage("Fake scanned exam question", scanned=True)]
)

# Image text is read by OCR, so it is plain English words (T074, English only).
SAMPLES = (
    Sample("CSEN 401 Exams/final.pdf", make_pdf([FakePage("Final kestrelpdf")]), "kestrelpdf"),
    Sample("CSEN 401 Exams/scanned.pdf", SCANNED_EXAM, "scanned", ocr=True),
    Sample(
        "CSEN 401 Lecture Notes/lecture1.pptx",
        make_pptx([FakeSlide(title="Lecture one", texts=["Slides ibexpptx"])]),
        "ibexpptx",
    ),
    Sample("Bachelor Thesis/thesis.docx", make_docx(["Thesis okapidocx"]), "okapidocx"),
    Sample(
        "CSEN 401 Exams/marks.xlsx",
        make_xlsx([FakeSheet("Marks", [["Student", "Mark"], ["tapirxlsx", 9]])]),
        "tapirxlsx",
    ),
    Sample("CSEN 401 Lecture Notes/notes.txt", b"Notes lemurtxt", "lemurtxt"),
    Sample("CSEN 401 Lecture Notes/notes.text", b"Notes dingotext", "dingotext"),
    Sample(
        "CSEN 401 Lecture Notes/lab2.ipynb",
        make_ipynb([code_cell("caracalipynb = 1")]),
        "caracalipynb",
    ),
    Sample("CSEN 401 Lecture Notes/summary.md", b"# Summary\n\nmarmotmd", "marmotmd"),
    Sample("CSEN 401 Exams/grades.csv", b"name,mark\nquokkacsv,7\n", "quokkacsv"),
    Sample("CSEN 401 Lecture Notes/demo.py", b"print('narwhalpy')\n", "narwhalpy"),
    Sample(
        "CSEN 401 Lecture Notes/board.png",
        text_image_file("Quarterly lab marks", "png"),
        "quarterly",
        ocr=True,
    ),
    Sample(
        "CSEN 401 Exams/board.jpg",
        text_image_file("Midterm grade table", "jpg"),
        "midterm",
        ocr=True,
    ),
    Sample(
        "CSEN 401 Lecture Notes/lab1.zip",
        make_zip([("lab1/main.c", b"/* wombatzip */\nint main(void) { return 0; }\n")]),
        "wombatzip",
        inner_path="lab1/main.c",
    ),
)  # fmt: skip
COPY = Sample("CSEN 401 Exams/2025/copy of final.pdf", SAMPLES[0].data, "kestrelpdf")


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


def make_folder(root: Path, samples: tuple[Sample, ...]) -> Path:
    for sample in samples:
        path = root / sample.rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(sample.data)
    (root / "archive-map.yaml").write_text(ARCHIVE_MAP, encoding="utf-8")
    return root


def run_all_jobs(engine: Engine, store: FileStore) -> None:
    handlers = job_handlers(engine, store)
    while run_one(engine, "worker-a", handlers):
        pass


def search(engine: Engine, query: str) -> list[ArchivePageMatch]:
    with engine.connect() as connection:
        return search_archive_pages(connection, query)


def entry_ids(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        rows = connection.execute(
            select(archive_entries.c.rel_path, archive_entries.c.id)
        )
        return {rel_path: entry_id for rel_path, entry_id in rows}


def test_every_accepted_type_has_an_existing_extractor() -> None:
    assert ACCEPTED_TYPES <= EXTRACTORS.keys()


def test_every_accepted_type_is_read_and_searchable(
    engine: Engine, store: FileStore, tmp_path: Path, no_cms: list[str]
) -> None:
    folder = make_folder(tmp_path / "archive", (*SAMPLES, COPY))
    run_import(folder, engine=engine, store=store, max_bytes=LIMIT)
    # Nothing is searchable before the worker has read the files.
    assert search(engine, SAMPLES[0].word) == []

    run_all_jobs(engine, store)

    with engine.connect() as connection:
        statuses = connection.execute(select(jobs.c.kind, jobs.c.status, jobs.c.error))
        assert {(kind, status, error) for kind, status, error in statuses} == {
            ("extract", "done", None),
            ("ocr", "done", None),
        }
        archive_files = connection.execute(
            select(files.c.source, files.c.status, files.c.error)
        ).all()
        assert set(archive_files) == {("archive", "ready", None)}
        assert len(archive_files) == len(SAMPLES)
    ids = entry_ids(engine)
    for sample in SAMPLES:
        matches = search(engine, sample.word)
        found = {(m.rel_path, m.inner_path) for m in matches}
        expected = {(sample.rel_path, sample.inner_path)}
        if sample.word == COPY.word:
            expected.add((COPY.rel_path, ""))
        assert found == expected, sample.rel_path
        match = next(m for m in matches if m.rel_path == sample.rel_path)
        assert match.entry_id == ids[sample.rel_path]
        with engine.connect() as connection:
            page = connection.execute(
                select(file_pages.c.ocr, file_pages.c.has_images).where(
                    file_pages.c.file_id == match.file_id,
                    file_pages.c.inner_path == match.inner_path,
                    file_pages.c.page_no == match.page_no,
                )
            ).one()
        # A scanned page is OCR'd page by page (`ocr`); an image file is one image
        # page whose OCR text is added to it (`has_images`).
        assert (page.ocr or page.has_images) == sample.ocr, sample.rel_path
    assert no_cms == []


def test_matches_carry_the_entry_mapping_and_best_page_first(
    engine: Engine, store: FileStore, tmp_path: Path
) -> None:
    pdf = make_pdf(
        [
            FakePage("Introduction to gazelles"),
            FakePage("Gazelles gazelles gazelles run fast"),
        ]
    )
    folder = make_folder(
        tmp_path / "archive", (Sample("Bachelor Thesis/t.pdf", pdf, ""),)
    )
    run_import(folder, engine=engine, store=store, max_bytes=LIMIT)
    run_all_jobs(engine, store)

    matches = search(engine, "gazelles")

    assert [(m.page_no, m.kind, m.course_code, m.semester) for m in matches] == [
        (2, "thesis", None, "Spring 2024"),
        (1, "thesis", None, "Spring 2024"),
    ]
    assert matches[0].rank > matches[1].rank
    # The query composes: callers add their own filters and paging.
    with engine.connect() as connection:
        rows = connection.execute(
            archive_page_matches("gazelles").where(file_pages.c.page_no == 1)
        ).all()
    assert [row.page_no for row in rows] == [1]
    assert search(engine, "gazelles -fast")[0].page_no == 1


def test_archive_ocr_past_the_time_limit_is_stopped(
    engine: Engine, store: FileStore, tmp_path: Path, no_cms: list[str]
) -> None:
    sample = SAMPLES[1]
    folder = make_folder(tmp_path / "archive", (sample,))
    run_import(folder, engine=engine, store=store, max_bytes=LIMIT)
    assert run_one(engine, "worker-a", job_handlers(engine, store))
    # Far less than the time needed to start the OCR child process.
    handlers = {"ocr": partial(handle_ocr, engine, store, timeout=0.01)}

    assert run_one(engine, "worker-a", handlers)

    with engine.connect() as connection:
        file = connection.execute(select(files.c.status, files.c.error)).one()
    assert tuple(file) == ("ready", None)
    assert search(engine, sample.word) == []
    assert no_cms == []
