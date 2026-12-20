"""Admin import of the owner's student archive folder (T077, D13).

The operator runs `mcp-giu archive import <folder>` inside the server container,
against a copy of the folder on the volume (docs/engineering/operations.md#student-
archive-import). There is no MCP tool, page or endpoint for it, so a student
connection can't reach it (P09 R10, T077 Q1).

The import reads the folder, the database and the file store only. It makes no CMS
request and doesn't read the CMS credentials (D09): nothing here imports the CMS
client, and the settings hold `DATABASE_URL` and the size limit only.

Steps, in `run_import`:

1. Read `archive-map.yaml` (T076); a missing or invalid map aborts the import.
2. Walk the folder (`scan_folder`). Files of types not read by P04 are skipped
   (T077 Q2), as are links and special files.
3. Refuse the whole folder if it holds more than the limit (T077 Q3).
4. Split the accepted files by the map; unmapped files are skipped.
5. Import each mapped file (`import_file`): store its bytes once by content, record
   its entry and queue one `extract` job per new content (T075 Q1). Lecture notes and
   course material are imported like any other kind (T077 Q4).

File contents are not scanned for personal data; the owner removes it before the
import (T077 Q5, P08).

Re-import (T078) plugs in between steps 4 and 5: classify each mapped file against
`list_archive_entries` (unchanged, moved, changed, new) and the entries whose path is
no longer in the folder (removed), then call `import_file` for new and changed files
only. For now a path already imported with other content is skipped and reported.
"""

import contextlib
import hashlib
import math
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from sqlalchemy import Engine, select

from giu_cms_mcp.archive.mapping import (
    ARCHIVE_MAP_FILENAME,
    ArchiveMapError,
    FolderMapping,
    MappingResult,
    load_archive_map,
    semester_label,
)
from giu_cms_mcp.config import ConfigError, Secret, Settings
from giu_cms_mcp.store.archive import (
    ArchiveEntryChanged,
    archive_key,
    find_archive_entry_by_path,
    get_or_create_archive_file,
    upsert_archive_entry,
)
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import queue_job
from giu_cms_mcp.store.volume import FileStore

MAX_SIZE_VARIABLE = "GIU_ARCHIVE_MAX_GB"
DEFAULT_MAX_GB = 10.0
GB = 10**9

# The types CMS file reading handles (P04 R2, T035), by lowercase extension.
DOCUMENT_TYPES = frozenset({"pdf", "pptx", "docx", "xlsx"})
TEXT_TYPES = frozenset({"txt", "md", "csv"})
CODE_TYPES = frozenset(
    {
        "asm", "c", "cc", "cpp", "cs", "css", "go", "h", "hpp", "html", "java",
        "js", "json", "kt", "m", "php", "py", "r", "rb", "rs", "s", "sh", "sql",
        "sv", "ts", "v", "vhd", "vhdl", "xml", "yaml", "yml",
    }
)  # fmt: skip
IMAGE_TYPES = frozenset({"png", "jpg", "jpeg"})
ZIP_TYPES = frozenset({"zip"})
ACCEPTED_TYPES = DOCUMENT_TYPES | TEXT_TYPES | CODE_TYPES | IMAGE_TYPES | ZIP_TYPES

# Archive originals share the CMS layout on the volume (T075 Q1).
ORIGINALS_FOLDER = "originals"
EXTRACT_JOB = "extract"

UNSUPPORTED_TYPE = "unsupported file type"
SYMLINK = "symbolic link, not followed"
NOT_A_FILE = "not a regular file"
BAD_NAME = "file name is not valid UTF-8"
CONTENT_CHANGED = (
    "already imported at this path with other content; not replaced "
    "(re-importing changed files is not supported yet)"
)
CHANGED_DURING_IMPORT = "the file changed while it was being imported"

_CHUNK_SIZE = 1024 * 1024


class ImportRefused(Exception):
    """The folder can't be imported; nothing was stored. The message says why."""


@dataclass(frozen=True)
class ImportSettings:
    """What the import reads from the environment: no CMS credentials (D09)."""

    database_url: Secret[str]
    max_bytes: int


@dataclass(frozen=True)
class ScannedFile:
    """An accepted file: `rel_path` uses `/` and is relative to the folder."""

    rel_path: str
    path: Path
    ext: str
    size_bytes: int


@dataclass(frozen=True)
class SkippedFile:
    rel_path: str
    reason: str


@dataclass(frozen=True)
class FolderScan:
    """The folder's files. `total_bytes` and `file_count` cover every regular file."""

    accepted: tuple[ScannedFile, ...]
    skipped: tuple[SkippedFile, ...]
    total_bytes: int
    file_count: int


@dataclass(frozen=True)
class ImportedFile:
    """A file with an archive entry after the import.

    `queued` is true when its content was new, so an `extract` job was queued; false
    when the same content was already stored (another path or an earlier import).
    `unchanged` is true when this path was already imported with this content.
    """

    rel_path: str
    mapping: FolderMapping
    sha256: str
    file_id: int
    entry_id: int
    queued: bool
    unchanged: bool


type FileResult = ImportedFile | SkippedFile


@dataclass(frozen=True)
class ImportReport:
    folder: Path
    total_bytes: int
    file_count: int
    max_bytes: int
    imported: tuple[ImportedFile, ...]
    unchanged: tuple[ImportedFile, ...]
    skipped: tuple[SkippedFile, ...]
    mapping: MappingResult

    @property
    def queued(self) -> int:
        return sum(1 for item in self.imported if item.queued)

    def lines(self) -> list[str]:
        """The report printed by the CLI: counts, then one line per path."""
        lines = [
            f"Archive import of {self.folder}",
            (
                f"Folder size: {format_size(self.total_bytes)} in "
                f"{self.file_count} files (limit {format_size(self.max_bytes)})"
            ),
            (
                f"Imported: {len(self.imported)} "
                f"({self.queued} queued for processing, "
                f"{len(self.imported) - self.queued} with content already stored)"
            ),
        ]
        for item in self.imported:
            note = "" if item.queued else " [content already stored]"
            lines.append(f"  {item.rel_path} ({describe(item.mapping)}){note}")
        lines.append(f"Already imported, unchanged: {len(self.unchanged)}")
        lines += [f"  {item.rel_path}" for item in self.unchanged]
        lines.append(f"Skipped: {len(self.skipped)}")
        lines += [f"  {item.rel_path}: {item.reason}" for item in self.skipped]
        return lines + self.mapping.report_lines()


def load_import_settings(environ: Mapping[str, str] | None = None) -> ImportSettings:
    """`DATABASE_URL` and the size limit `GIU_ARCHIVE_MAX_GB` (decimal GB, default 10).

    The CMS credentials are never read. Raises `ConfigError` naming the variable.
    """
    env = os.environ if environ is None else environ
    if not env.get("DATABASE_URL"):
        raise ConfigError(
            "Missing required environment variables: DATABASE_URL. "
            "See docs/engineering/dev-setup.md#environment-variables."
        )
    raw = env.get(MAX_SIZE_VARIABLE)
    max_gb = DEFAULT_MAX_GB
    if raw:
        try:
            max_gb = float(raw)
        except ValueError:
            max_gb = math.nan
        if not (math.isfinite(max_gb) and max_gb > 0):
            raise ConfigError(
                f"{MAX_SIZE_VARIABLE} must be a positive number of gigabytes."
            )
    return ImportSettings(
        database_url=Secret(env["DATABASE_URL"]), max_bytes=int(max_gb * GB)
    )


def scan_folder(folder: Path) -> FolderScan:
    """Walk `folder` in name order and sort its files into accepted and skipped.

    Links are never followed. The mapping file at the root is neither. Raises
    `OSError` if `folder` itself can't be listed.
    """
    accepted: list[ScannedFile] = []
    skipped: list[SkippedFile] = []
    total_bytes = 0
    file_count = 0

    def visit(directory: Path, prefix: str) -> None:
        nonlocal total_bytes, file_count
        with os.scandir(directory) as iterator:
            children = sorted(iterator, key=lambda child: child.name)
        for child in children:
            rel_path = prefix + child.name
            shown = printable(rel_path)
            try:
                if child.is_symlink():
                    skipped.append(SkippedFile(shown, SYMLINK))
                elif child.is_dir(follow_symlinks=False):
                    try:
                        visit(Path(child.path), rel_path + "/")
                    except OSError as error:
                        skipped.append(SkippedFile(shown + "/", unreadable(error)))
                elif not child.is_file(follow_symlinks=False):
                    skipped.append(SkippedFile(shown, NOT_A_FILE))
                else:
                    size = child.stat(follow_symlinks=False).st_size
                    total_bytes += size
                    file_count += 1
                    if rel_path == ARCHIVE_MAP_FILENAME:
                        continue
                    ext = PurePosixPath(child.name).suffix.lower().removeprefix(".")
                    if shown != rel_path:
                        skipped.append(SkippedFile(shown, BAD_NAME))
                    elif ext not in ACCEPTED_TYPES:
                        skipped.append(SkippedFile(rel_path, UNSUPPORTED_TYPE))
                    else:
                        accepted.append(
                            ScannedFile(rel_path, Path(child.path), ext, size)
                        )
            except OSError as error:
                skipped.append(SkippedFile(shown, unreadable(error)))

    visit(folder, "")
    return FolderScan(tuple(accepted), tuple(skipped), total_bytes, file_count)


def check_size(scan: FolderScan, max_bytes: int) -> None:
    """Raise `ImportRefused`, with the folder's total size, if it is over the limit."""
    if scan.total_bytes > max_bytes:
        raise ImportRefused(
            f"The folder holds {format_size(scan.total_bytes)} in "
            f"{scan.file_count} files, over the import limit of "
            f"{format_size(max_bytes)} ({MAX_SIZE_VARIABLE}). Nothing was imported."
        )


def run_import(
    folder: Path, *, engine: Engine, store: FileStore, max_bytes: int
) -> ImportReport:
    """Import the archive `folder` (see the module docstring for the steps).

    Raises `ImportRefused` (not a folder, over the limit) or `ArchiveMapError`
    before anything is stored. Running it again is safe: files already imported
    with the same content are reported as unchanged and queue nothing.
    """
    if not folder.is_dir():
        raise ImportRefused(f"{folder} is not a folder.")
    archive_map = load_archive_map(folder)
    scan = scan_folder(folder)
    check_size(scan, max_bytes)
    accepted = {item.rel_path: item for item in scan.accepted}
    mapping = archive_map.map_paths(accepted)

    imported: list[ImportedFile] = []
    unchanged: list[ImportedFile] = []
    skipped = list(scan.skipped)
    for mapped in mapping.mapped:
        result = import_file(engine, store, accepted[mapped.rel_path], mapped.mapping)
        if isinstance(result, SkippedFile):
            skipped.append(result)
        elif result.unchanged:
            unchanged.append(result)
        else:
            imported.append(result)
    return ImportReport(
        folder=folder,
        total_bytes=scan.total_bytes,
        file_count=scan.file_count,
        max_bytes=max_bytes,
        imported=tuple(imported),
        unchanged=tuple(unchanged),
        skipped=tuple(skipped),
        mapping=mapping,
    )


def import_file(
    engine: Engine, store: FileStore, scanned: ScannedFile, mapping: FolderMapping
) -> FileResult:
    """Store one file and record its archive entry.

    The bytes go to `originals/<sha256>.<ext>` unless that content is already
    stored. The `files` row, the entry and the `extract` job (only for new content)
    are written in one transaction. If it fails, bytes written here are removed.
    """
    rel_path = scanned.rel_path
    try:
        digest, size_bytes = sha256_of(scanned.path)
    except OSError as error:
        return SkippedFile(rel_path, unreadable(error))

    with engine.connect() as connection:
        existing = find_archive_entry_by_path(connection, rel_path)
        stored = connection.execute(
            select(files.c.id).where(files.c.url == archive_key(digest))
        ).scalar_one_or_none()
    if existing is not None and existing.sha256 != digest:
        return SkippedFile(rel_path, CONTENT_CHANGED)

    original = f"{ORIGINALS_FOLDER}/{digest}.{scanned.ext}"
    wrote = False
    if stored is None and not store.path(original).exists():
        try:
            copied = copy_to_store(store, scanned.path, original)
        except OSError as error:
            return SkippedFile(rel_path, unreadable(error))
        wrote = True
        if copied != digest:
            store.delete(original)
            return SkippedFile(rel_path, CHANGED_DURING_IMPORT)

    try:
        with engine.begin() as connection:
            file_id, created = get_or_create_archive_file(
                connection,
                sha256=digest,
                ext=scanned.ext,
                size_bytes=size_bytes,
                original_path=original,
            )
            entry = upsert_archive_entry(
                connection,
                rel_path=rel_path,
                sha256=digest,
                kind=mapping.kind,
                course_code=mapping.course_code,
                semester=mapping.semester,
            )
            if created:
                queue_job(
                    connection,
                    kind=EXTRACT_JOB,
                    file_id=file_id,
                    payload={"path": original},
                )
    except ArchiveEntryChanged:
        if wrote:
            _discard_unused(engine, store, original)
        return SkippedFile(rel_path, CONTENT_CHANGED)
    except BaseException:
        if wrote:
            _discard_unused(engine, store, original)
        raise
    return ImportedFile(
        rel_path=rel_path,
        mapping=mapping,
        sha256=digest,
        file_id=file_id,
        entry_id=entry.id,
        queued=created,
        unchanged=existing is not None,
    )


def sha256_of(path: Path) -> tuple[str, int]:
    """The SHA-256 hex digest and size of the file at `path`, read in chunks."""
    with path.open("rb") as source:
        reader = _HashingReader(source)
        while reader.read(_CHUNK_SIZE):
            pass
    return reader.hexdigest(), reader.size


def copy_to_store(store: FileStore, path: Path, relative: str) -> str:
    """Copy the file at `path` to `relative` in the store; return the copy's SHA-256."""
    with path.open("rb") as source:
        reader = _HashingReader(source)
        store.write_stream(relative, reader)
    return reader.hexdigest()


def describe(mapping: FolderMapping) -> str:
    course = mapping.course_code or "no course"
    return f"{mapping.kind}, {course}, {semester_label(mapping.semester)}"


def format_size(size_bytes: int) -> str:
    return f"{size_bytes / GB:.2f} GB ({size_bytes} bytes)"


def printable(rel_path: str) -> str:
    """`rel_path` with bytes that aren't UTF-8 (surrogate escapes) shown as `\\x..`."""
    try:
        raw = rel_path.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return rel_path.encode("utf-8", "backslashreplace").decode("utf-8")
    return raw.decode("utf-8", "backslashreplace")


def unreadable(error: OSError) -> str:
    return f"can't be read ({error.strerror or type(error).__name__})"


def main(
    folder: str,
    environ: Mapping[str, str] | None = None,
    *,
    engine_factory: Callable[[Settings], Engine] = create_engine,
) -> int:
    """`mcp-giu archive import <folder>`: print the report; 1 if the import was refused."""
    try:
        settings = load_import_settings(environ)
        engine = engine_factory(Settings(database_url=settings.database_url))
    except ConfigError as error:
        print(f"mcp-giu archive import: {error}", file=sys.stderr)
        return 1
    store = FileStore.from_environ(environ)
    try:
        report = run_import(
            Path(folder), engine=engine, store=store, max_bytes=settings.max_bytes
        )
    except (ArchiveMapError, ImportRefused) as error:
        print(f"mcp-giu archive import: {error}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print("\n".join(report.lines()))
    return 0


class _HashingReader:
    """Reads from `source` and keeps the SHA-256 and size of what was read."""

    def __init__(self, source: BinaryIO) -> None:
        self._source = source
        self._hash = hashlib.sha256()
        self.size = 0

    def read(self, size: int = -1, /) -> bytes:
        chunk = self._source.read(size)
        self._hash.update(chunk)
        self.size += len(chunk)
        return chunk

    def hexdigest(self) -> str:
        return self._hash.hexdigest()


def _discard_unused(engine: Engine, store: FileStore, original: str) -> None:
    # Best effort, inside error handling: keep the bytes if any row points to them
    # (a CMS file with the same content), and never hide the original error.
    with contextlib.suppress(Exception):
        with engine.connect() as connection:
            used = connection.execute(
                select(files.c.id).where(files.c.original_path == original).limit(1)
            ).scalar_one_or_none()
        if used is None:
            store.delete(original)
