"""The shared volume: original downloads and rendered page images (D05, D12).

The web process writes originals here and the worker reads them and writes page
images; both mount the same volume at `FILE_STORE_DIR`. Rows in `files` and
`file_pages` and job payloads hold paths relative to that root, never absolute ones.
"""

import contextlib
import io
import os
import re
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Protocol

DEFAULT_FILE_STORE_DIR = Path("/data/files")
_CHUNK_SIZE = 1024 * 1024

# Paths are made by our code (for example `originals/<sha256>.pdf`), so each part is
# limited to a safe set. A leading dot is refused: no `..`, hidden or temporary files.
_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class InvalidStorePath(ValueError):
    """A relative path that could leave the store root or is not one of ours."""


class Readable(Protocol):
    """A binary source such as an open file: `read(size)` returns `b""` at the end."""

    def read(self, size: int = -1, /) -> bytes: ...


class FileStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    @classmethod
    def from_environ(cls, environ: Mapping[str, str] | None = None) -> "FileStore":
        """The store at `FILE_STORE_DIR` (default `/data/files`, the compose mount)."""
        env = os.environ if environ is None else environ
        root = env.get("FILE_STORE_DIR")
        return cls(Path(root) if root else DEFAULT_FILE_STORE_DIR)

    def path(self, relative: str) -> Path:
        """The absolute path of `relative` (`a/b.pdf`) inside the root.

        Raises `InvalidStorePath` for an empty or absolute path, a `..`, `.`, hidden
        or oddly named part, or a path that a symlink leads out of the root. The
        message doesn't quote the path.
        """
        parts = relative.split("/")
        if not all(_PART.fullmatch(part) for part in parts):
            raise InvalidStorePath("Invalid file store path.")
        root = self.root.resolve()
        target = root.joinpath(*PurePosixPath(*parts).parts)
        if not target.resolve().is_relative_to(root):
            raise InvalidStorePath("File store path leaves the store root.")
        return target

    def write(self, relative: str, data: bytes) -> Path:
        """Write `data` to `relative`, creating folders; an existing file is replaced.

        The bytes go to a temporary file in the same folder that is then renamed, so
        a reader never sees a partly written file. Returns the absolute path.
        """
        return self.write_stream(relative, io.BytesIO(data))

    def write_stream(self, relative: str, source: Readable) -> Path:
        """Like `write`, with the bytes read from `source` in chunks until it ends.

        Large files (archive imports) are copied without being held in memory.
        """
        target = self.path(relative)
        with self._create_in(target.parent) as pending:
            while chunk := source.read(_CHUNK_SIZE):
                pending.file.write(chunk)
            return pending.commit(relative)

    @contextlib.contextmanager
    def create(self, folder: str) -> Iterator["PendingFile"]:
        """A temporary file in `folder` to stream bytes into, then `commit` by name.

        For data whose name isn't known until it is written (`originals/<sha256>`).
        The file is renamed into place only by `commit`; if the block ends without
        it, or raises, the temporary file is deleted, so nothing partial is left.
        """
        with self._create_in(self.path(folder)) as pending:
            yield pending

    @contextlib.contextmanager
    def _create_in(self, directory: Path) -> Iterator["PendingFile"]:
        directory.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=directory, prefix=".tmp-")
        pending = PendingFile(self, os.fdopen(fd, "wb"), Path(temporary))
        try:
            yield pending
        finally:
            pending.file.close()
            if not pending.committed:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(temporary)

    def read(self, relative: str) -> bytes:
        return self.path(relative).read_bytes()

    def delete(self, relative: str) -> bool:
        """Delete the file at `relative`. Returns whether it existed.

        The path is checked like `path()`, so nothing outside the root can be
        deleted. A folder is never deleted (`IsADirectoryError` or `PermissionError`).
        """
        target = self.path(relative)
        if target.is_dir():
            raise IsADirectoryError("File store path is a folder.")
        try:
            target.unlink()
        except FileNotFoundError:
            return False
        return True


class PendingFile:
    """A temporary file being written in the store; see `FileStore.create`."""

    def __init__(self, store: FileStore, file: BinaryIO, temporary: Path) -> None:
        self.file = file
        self.committed = False
        self._store = store
        self._temporary = temporary

    def commit(self, relative: str) -> Path:
        """Flush the bytes to disk and rename the file to `relative`, replacing any
        file there. `relative` must be in the folder the file was created in.
        Returns the absolute path."""
        target = self._store.path(relative)
        if target.parent != self._temporary.parent:
            raise InvalidStorePath("File store path is outside the file's folder.")
        self.file.flush()
        os.fsync(self.file.fileno())
        self.file.close()
        os.replace(self._temporary, target)
        self.committed = True
        return target
