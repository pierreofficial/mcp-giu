"""`--dry-run` and the deletion limits of `mcp-giu archive import`, against DATABASE_URL.

Every file here is generated: no real exam, quiz or thesis is used.
"""

import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, select, text

from giu_cms_mcp.archive import importer
from giu_cms_mcp.archive.importer import (
    MAX_DELETE_FILES_VARIABLE,
    MAX_DELETE_PERCENT_VARIABLE,
    run_import,
)
from giu_cms_mcp.config import Settings
from giu_cms_mcp.store.archive import archive_entries
from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.volume import FileStore

LIMIT = 10 * 10**9
ARCHIVE_MAP = "Exams:\n  course: CSEN 401\n  kind: exam\n  semester: Spring 2025\n"
# Ten synthetic exams: removing two is 20% (no confirmation), three is 30%.
EXAMS = {
    f"Exams/exam{n}.pdf": f"%PDF-1.4 synthetic exam {n}".encode() for n in range(10)
}


class Terminal(io.StringIO):
    """Standard input on a terminal, with the operator's answer."""

    def isatty(self) -> bool:
        return True


class Pipe(io.StringIO):
    """Standard input with no terminal, as in a script or `docker compose run -T`."""

    def isatty(self) -> bool:
        return False


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    yield migrated_engine


@pytest.fixture
def store_dir(tmp_path: Path) -> Path:
    return tmp_path / "files"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    root = tmp_path / "archive"
    root.mkdir()
    (root / "archive-map.yaml").write_text(ARCHIVE_MAP, encoding="utf-8")
    for rel_path, data in EXAMS.items():
        write(root, rel_path, data)
    return root


@pytest.fixture
def imported(folder: Path, engine: Engine, store_dir: Path) -> Path:
    """The folder after a first import of its ten exams."""
    run_import(folder, engine=engine, store=FileStore(store_dir), max_bytes=LIMIT)
    return folder


def write(root: Path, rel_path: str, data: bytes) -> None:
    path = root / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def remove(folder: Path, count: int) -> None:
    for n in range(count):
        (folder / f"Exams/exam{n}.pdf").unlink()


def snapshot(engine: Engine, store_dir: Path) -> tuple[object, ...]:
    """Every archive row and every file on the store."""
    with engine.connect() as connection:
        rows = tuple(
            tuple(connection.execute(select(table)).all())
            for table in (archive_entries, files, jobs, file_pages)
        )
    stored = sorted(
        (path.relative_to(store_dir).as_posix(), path.read_bytes())
        for path in store_dir.rglob("*")
        if path.is_file()
    )
    return (*rows, tuple(stored))


def entry_paths(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(select(archive_entries.c.rel_path)).scalars())


def run_main(
    folder: Path,
    engine: Engine,
    store_dir: Path,
    *,
    stdin: io.StringIO | None = None,
    env: dict[str, str] | None = None,
    dry_run: bool = False,
    yes: bool = False,
    max_delete_percent: str | None = None,
    max_delete_files: str | None = None,
) -> int:
    environ = {
        "DATABASE_URL": "postgresql://unused",
        "FILE_STORE_DIR": str(store_dir),
        **(env or {}),
    }

    def same_engine(settings: Settings) -> Engine:
        return engine

    return importer.main(
        str(folder),
        environ,
        engine_factory=same_engine,
        dry_run=dry_run,
        yes=yes,
        max_delete_percent=max_delete_percent,
        max_delete_files=max_delete_files,
        stdin=Pipe() if stdin is None else stdin,
    )


# --dry-run


def test_dry_run_changes_nothing_and_prints_the_plan(
    imported: Path,
    engine: Engine,
    store_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    remove(imported, 5)
    write(imported, "Exams/exam9.pdf", b"%PDF-1.4 synthetic exam 9, corrected")
    write(imported, "Exams/resit.pdf", b"%PDF-1.4 synthetic resit")
    (imported / "Exams/2025").mkdir()
    (imported / "Exams/exam8.pdf").rename(imported / "Exams/2025/exam8.pdf")
    before = snapshot(engine, store_dir)
    capsys.readouterr()

    # Over the limits, without --yes and with no terminal: a dry run still runs.
    assert run_main(imported, engine, store_dir, dry_run=True) == 0

    assert snapshot(engine, store_dir) == before
    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"Dry run of the archive import of {imported}: nothing was changed"
    assert "Would queue for processing: 2" in out
    assert (
        "New: 1 (1 to be queued for processing, 0 with content already stored)" in out
    )
    assert "  Exams/resit.pdf (exam, CSEN 401, Spring 2025)" in out
    assert (
        "Changed, old version would be removed: 1 "
        "(1 to be queued for processing, 0 with content already stored)"
    ) in out
    assert "  Exams/exam9.pdf (exam, CSEN 401, Spring 2025)" in out
    assert "Moved, would not be processed again: 1" in out
    assert (
        "  Exams/exam8.pdf -> Exams/2025/exam8.pdf (exam, CSEN 401, Spring 2025)" in out
    )
    assert "Unchanged, not processed again: 3" in out
    assert "Would be removed, no longer in the folder: 5" in out
    assert "  Exams/exam0.pdf" in out
    assert out[-1] == (
        "The import would delete 6 of 10 archive entries (60.0%): 5 no longer in "
        "the folder and 1 old versions of changed files."
    )


def test_dry_run_of_a_first_import_stores_nothing(
    folder: Path,
    engine: Engine,
    store_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write(folder, "Exams/copy of exam0.pdf", EXAMS["Exams/exam0.pdf"])

    assert run_main(folder, engine, store_dir, dry_run=True) == 0

    assert snapshot(engine, store_dir) == ((), (), (), (), ())
    assert not store_dir.exists()
    out = capsys.readouterr().out.splitlines()
    assert "Would queue for processing: 10" in out
    # Paths are imported in order: the copy comes first and queues the job.
    assert "  Exams/copy of exam0.pdf (exam, CSEN 401, Spring 2025)" in out
    assert (
        "  Exams/exam0.pdf (exam, CSEN 401, Spring 2025) [content already stored]"
    ) in out


# The deletion limits.


def test_below_the_limits_the_import_runs_without_asking(
    imported: Path,
    engine: Engine,
    store_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    remove(imported, 2)  # 20% is not more than 20%
    capsys.readouterr()

    # Had it asked, the "n" would have refused the import.
    assert run_main(imported, engine, store_dir, stdin=Terminal("n\n")) == 0

    assert "[y/N]" not in capsys.readouterr().err
    assert entry_paths(engine) == set(EXAMS) - {"Exams/exam0.pdf", "Exams/exam1.pdf"}


def test_over_the_percentage_without_a_terminal_is_refused(
    imported: Path,
    engine: Engine,
    store_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    remove(imported, 3)
    before = snapshot(engine, store_dir)
    capsys.readouterr()

    assert run_main(imported, engine, store_dir) == 1

    assert snapshot(engine, store_dir) == before
    captured = capsys.readouterr()
    assert "Would be removed, no longer in the folder: 3" in captured.out
    assert (
        "The import would delete 3 of 10 archive entries (30.0%): 3 no longer in "
        "the folder and 0 old versions of changed files."
    ) in captured.err
    assert "20% of the entries or 50 files" in captured.err
    assert "Nothing was changed" in captured.err
    assert "--yes" in captured.err


def test_over_the_file_count_without_a_terminal_is_refused(
    imported: Path,
    engine: Engine,
    store_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Two old versions of changed files count as deletions too.
    write(imported, "Exams/exam0.pdf", b"%PDF-1.4 synthetic exam 0, emptied")
    write(imported, "Exams/exam1.pdf", b"")
    (imported / "Exams/exam2.pdf").unlink()
    before = snapshot(engine, store_dir)
    env = {MAX_DELETE_PERCENT_VARIABLE: "100", MAX_DELETE_FILES_VARIABLE: "2"}

    assert run_main(imported, engine, store_dir, env=env) == 1

    assert snapshot(engine, store_dir) == before
    err = capsys.readouterr().err
    assert "would delete 3 of 10 archive entries" in err
    assert "2 old versions of changed files" in err
    assert "100% of the entries or 2 files" in err


def test_flags_override_the_variables(
    imported: Path, engine: Engine, store_dir: Path
) -> None:
    remove(imported, 3)
    env = {MAX_DELETE_PERCENT_VARIABLE: "10", MAX_DELETE_FILES_VARIABLE: "1"}

    assert (
        run_main(
            imported,
            engine,
            store_dir,
            env=env,
            max_delete_percent="50",
            max_delete_files="3",
        )
        == 0
    )

    assert len(entry_paths(engine)) == 7


def test_yes_imports_over_the_limits(
    imported: Path, engine: Engine, store_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    remove(imported, 10)  # an empty folder with its map: every entry goes

    assert run_main(imported, engine, store_dir, yes=True) == 0

    assert entry_paths(engine) == set()
    assert "Removed, no longer in the folder: 10" in capsys.readouterr().out


@pytest.mark.parametrize("answer", ["y\n", "YES\n"])
def test_on_a_terminal_yes_imports(
    imported: Path,
    engine: Engine,
    store_dir: Path,
    capsys: pytest.CaptureFixture[str],
    answer: str,
) -> None:
    remove(imported, 3)

    assert run_main(imported, engine, store_dir, stdin=Terminal(answer)) == 0

    assert len(entry_paths(engine)) == 7
    captured = capsys.readouterr()
    assert "would delete 3 of 10 archive entries" in captured.err
    assert "Delete them and import? [y/N]" in captured.err
    assert "Removed, no longer in the folder: 3" in captured.out


@pytest.mark.parametrize("answer", ["n\n", "\n", ""])
def test_on_a_terminal_anything_else_changes_nothing(
    imported: Path,
    engine: Engine,
    store_dir: Path,
    capsys: pytest.CaptureFixture[str],
    answer: str,
) -> None:
    remove(imported, 3)
    before = snapshot(engine, store_dir)

    assert run_main(imported, engine, store_dir, stdin=Terminal(answer)) == 1

    assert snapshot(engine, store_dir) == before
    assert "not confirmed. Nothing was changed." in capsys.readouterr().err
