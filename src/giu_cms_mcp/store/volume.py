"""The shared volume: original downloads and rendered page images (D05, D12).

The web process writes originals here and the worker reads them and writes page
images; both mount the same volume at `FILE_STORE_DIR`. Rows in `files` and
`file_pages` and job payloads hold paths relative to that root, never absolute ones.
"""

import contextlib
import os
import re
import tempfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

DEFAULT_FILE_STORE_DIR = Path("/data/files")

# Paths are made by our code (for example `originals/<sha256>.pdf`), so each part is
# limited to a safe set. A leading dot is refused: no `..`, hidden or temporary files.
_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class InvalidStorePath(ValueError):
    """A relative path that could leave the store root or is not one of ours."""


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
        target = self.path(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, target)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary)
            raise
        return target

    def read(self, relative: str) -> bytes:
        return self.path(relative).read_bytes()
