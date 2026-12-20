"""The shared volume module, on a temporary folder."""

import os
from pathlib import Path

import pytest

from giu_cms_mcp.store.volume import (
    DEFAULT_FILE_STORE_DIR,
    FileStore,
    InvalidStorePath,
)


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "files")


def test_write_then_read_creates_the_folders(store: FileStore) -> None:
    written = store.write("originals/abc123.pdf", b"%PDF-fake")

    assert written == store.root.resolve() / "originals" / "abc123.pdf"
    assert store.read("originals/abc123.pdf") == b"%PDF-fake"
    assert store.path("originals/abc123.pdf").read_bytes() == b"%PDF-fake"


def test_write_replaces_a_file_and_leaves_no_temporary_file(store: FileStore) -> None:
    store.write("pages/1/page-1.png", b"old")
    store.write("pages/1/page-1.png", b"new")

    assert store.read("pages/1/page-1.png") == b"new"
    assert os.listdir(store.path("pages/1")) == ["page-1.png"]


def test_failed_write_keeps_the_old_file_and_removes_the_temporary_one(
    store: FileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.write("originals/a.pdf", b"old")

    def fail(src: str, dst: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        store.write("originals/a.pdf", b"new")
    assert store.read("originals/a.pdf") == b"old"
    assert os.listdir(store.path("originals")) == ["a.pdf"]


def test_create_streams_to_a_temporary_file_renamed_on_commit(
    store: FileStore,
) -> None:
    with store.create("originals") as pending:
        pending.file.write(b"part 1, ")
        pending.file.write(b"part 2")
        (temporary,) = os.listdir(store.path("originals"))
        assert temporary.startswith(".tmp-")
        pending.commit("originals/a.pdf")

    assert pending.committed
    assert store.read("originals/a.pdf") == b"part 1, part 2"
    assert os.listdir(store.path("originals")) == ["a.pdf"]


@pytest.mark.parametrize("raising", [False, True])
def test_create_leaves_nothing_on_error_or_without_commit(
    store: FileStore, raising: bool
) -> None:
    if raising:
        with pytest.raises(RuntimeError), store.create("originals") as pending:
            pending.file.write(b"partial")
            raise RuntimeError("download stopped")
    else:
        with store.create("originals") as pending:
            pending.file.write(b"partial")

    assert os.listdir(store.path("originals")) == []


def test_create_commits_only_into_its_own_folder(store: FileStore) -> None:
    with pytest.raises(InvalidStorePath), store.create("originals") as pending:
        pending.commit("pages/1/page-1.png")

    assert os.listdir(store.path("originals")) == []


def test_reading_a_missing_file_fails(store: FileStore) -> None:
    with pytest.raises(FileNotFoundError):
        store.read("originals/missing.pdf")


def test_delete_removes_a_file_and_reports_whether_it_existed(
    store: FileStore,
) -> None:
    store.write("pages/1/1.png", b"png")

    assert store.delete("pages/1/1.png") is True
    assert not store.path("pages/1/1.png").exists()
    assert store.delete("pages/1/1.png") is False


def test_delete_refuses_folders_and_paths_outside_the_root(
    store: FileStore, tmp_path: Path
) -> None:
    store.write("pages/1/1.png", b"png")
    (tmp_path / "outside.png").write_bytes(b"keep")

    with pytest.raises(IsADirectoryError):
        store.delete("pages/1")
    with pytest.raises(InvalidStorePath):
        store.delete("../outside.png")
    assert store.read("pages/1/1.png") == b"png"
    assert (tmp_path / "outside.png").read_bytes() == b"keep"


@pytest.mark.parametrize(
    "relative",
    [
        "",
        "/etc/passwd",
        "../outside.pdf",
        "originals/../../outside.pdf",
        "originals/./a.pdf",
        "originals//a.pdf",
        "originals/",
        ".hidden",
        "originals/.tmp-123",
        "originals\\..\\outside.pdf",
        "C:/outside.pdf",
        "originals/a\x00.pdf",
        "originals/a b.pdf",
    ],
)
def test_paths_outside_the_allowed_shape_are_refused(
    store: FileStore, relative: str
) -> None:
    with pytest.raises(InvalidStorePath) as excinfo:
        store.write(relative, b"x")
    # The message never quotes the path.
    assert str(excinfo.value) == "Invalid file store path."
    with pytest.raises(InvalidStorePath):
        store.read(relative)
    assert not store.root.exists()


def test_a_symlink_out_of_the_root_is_refused(store: FileStore, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    store.root.mkdir()
    try:
        (store.root / "originals").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available here")

    with pytest.raises(InvalidStorePath, match="leaves the store root"):
        store.write("originals/a.pdf", b"x")
    assert list(outside.iterdir()) == []


def test_root_comes_from_file_store_dir(tmp_path: Path) -> None:
    assert FileStore.from_environ({"FILE_STORE_DIR": str(tmp_path)}).root == tmp_path


@pytest.mark.parametrize("environ", [{}, {"FILE_STORE_DIR": ""}])
def test_root_defaults_to_the_compose_mount(environ: dict[str, str]) -> None:
    assert FileStore.from_environ(environ).root == DEFAULT_FILE_STORE_DIR
