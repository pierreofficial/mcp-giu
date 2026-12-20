"""Admin import of the owner's student archive folder (T077, D13).

The operator runs `mcp-giu archive import <folder>` inside the server container,
against a copy of the folder on the volume (docs/engineering/operations.md#student-
archive-import). There is no MCP tool, page or endpoint for it, so a student
connection can't reach it (P09 R10, T077 Q1).

The import reads the folder, the database and the file store only. It makes no CMS
request and doesn't read the CMS credentials (D09): nothing here imports the CMS
client, and the settings hold `DATABASE_URL` and the size limits only.

Steps, in `run_import`:

1. Read `archive-map.yaml` (T076); a missing or invalid map aborts the import.
2. Walk the folder (`scan_folder`). Files of types not read by P04 are skipped
   (T077 Q2), as are links and special files.
3. Refuse the whole folder if it holds more than the limit (T077 Q3).
4. Split the accepted files by the map; unmapped files are skipped. A mapped file
   over the per-file limit (`MAX_DOWNLOAD_BYTES`, 100 MB like a CMS download, P04
   R13; owner, 2026-12-20) is skipped with the reason before it is hashed, copied
   or queued. Its path still counts as in the folder, so on a re-import an entry
   already at that path is kept, not removed or replaced.
5. Hash each mapped file and compare it with the archive entries (T078 Q1,
   `plan_reimport`): unchanged, moved, changed or new; entries whose path is no
   longer in the folder are removed.
6. Apply the plan, in this order so that content still in the folder is never
   deleted and processed again:
   - moved: the entry gets its new path and mapping; nothing is processed;
   - unchanged: nothing is processed; the entry's labels follow the map;
   - new: `import_file` stores the bytes once by content, records the entry and
     queues one `extract` job per new content (T075 Q1). Lecture notes and course
     material are imported like any other kind (T077 Q4);
   - changed: the old version is removed (`remove_archive_entry`, T075 Q2), then the
     file is imported as new;
   - removed: `remove_archive_entry` deletes the entry, and its page text, page
     images and original unless another entry still has the same content.

File contents are not scanned for personal data; the owner removes it before the
import (T077 Q5, P08).

Only a path that is gone from the folder is removed. An imported file whose folder is
no longer in the map, or that can't be read, keeps its entry and is reported, so a
mistake in the map or a read error never deletes content.

Steps 1 to 5 are `prepare_import`, which only reads; step 6 is `apply_import`. The
CLI (`main`) runs them separately so that:

- `--dry-run` prints the plan and stops: nothing is stored, removed or queued;
- a plan that deletes many entries (`PlannedImport.deletions`: the removed entries and
  the old versions of changed files) needs confirmation (`DeletionLimits`): more than
  20% of the existing entries or more than 50 files by default. On a terminal the
  operator answers y/N; otherwise the import is refused unless `--yes` is given.
  A refused or declined import changes nothing, so an empty or partial copy of the
  folder can't silently delete the archive.
"""

import contextlib
import hashlib
import math
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO, TextIO

from sqlalchemy import Connection, Engine, select

from giu_cms_mcp.archive.mapping import (
    ARCHIVE_MAP_FILENAME,
    ArchiveMapError,
    FolderMapping,
    MappedFile,
    MappingResult,
    load_archive_map,
    semester_label,
)
from giu_cms_mcp.config import (
    DEFAULT_MAX_DOWNLOAD_BYTES,
    MAX_DOWNLOAD_BYTES_VARIABLE,
    ConfigError,
    Secret,
    Settings,
    load_max_download_bytes,
)
from giu_cms_mcp.store.archive import (
    ArchiveEntry,
    ArchiveEntryChanged,
    ArchiveRemoval,
    archive_key,
    find_archive_entry_by_path,
    get_or_create_archive_file,
    list_archive_entries,
    remove_archive_entry,
    update_archive_entry,
    upsert_archive_entry,
)
from giu_cms_mcp.store.db import create_engine
from giu_cms_mcp.store.files import files
from giu_cms_mcp.store.jobs import queue_job
from giu_cms_mcp.store.volume import FileStore

MAX_SIZE_VARIABLE = "GIU_ARCHIVE_MAX_GB"
DEFAULT_MAX_GB = 10.0
GB = 10**9

MAX_DELETE_PERCENT_VARIABLE = "GIU_ARCHIVE_MAX_DELETE_PERCENT"
MAX_DELETE_FILES_VARIABLE = "GIU_ARCHIVE_MAX_DELETE_FILES"
MAX_DELETE_PERCENT_FLAG = "--max-delete-percent"
MAX_DELETE_FILES_FLAG = "--max-delete-files"
DEFAULT_MAX_DELETE_PERCENT = 20.0
DEFAULT_MAX_DELETE_FILES = 50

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
PATH_TAKEN = (
    "another version was recorded at this path during the import; run the import again"
)
CHANGED_DURING_IMPORT = "the file changed while it was being imported"
OLD_VERSION_REMOVED = "the version imported before was removed"
OLD_VERSION_KEPT = "the version imported before is kept"

_CHUNK_SIZE = 1024 * 1024


class ImportRefused(Exception):
    """The folder can't be imported; nothing was stored. The message says why."""


@dataclass(frozen=True)
class DeletionLimits:
    """How many entries an import may delete without confirmation.

    Confirmation is needed when the deletions are more than `max_percent` percent of
    the existing entries, or more than `max_files` entries.
    """

    max_percent: float = DEFAULT_MAX_DELETE_PERCENT
    max_files: int = DEFAULT_MAX_DELETE_FILES


@dataclass(frozen=True)
class ImportSettings:
    """What the import reads from the environment: no CMS credentials (D09)."""

    database_url: Secret[str]
    max_bytes: int
    max_file_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES
    deletion_limits: DeletionLimits = DeletionLimits()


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
class UnchangedFile:
    """A path already imported with this content: nothing is processed.

    `labels_updated` is true when the map gave its folder another course, kind or
    semester, which the entry now has.
    """

    rel_path: str
    mapping: FolderMapping
    entry_id: int
    labels_updated: bool


@dataclass(frozen=True)
class MovedFile:
    """Content already imported at `old_path`, now at `rel_path` (T078 Q1).

    The entry keeps its `id`, file and processed pages; only its path and mapping
    changed, and nothing is processed again.
    """

    rel_path: str
    old_path: str
    mapping: FolderMapping
    entry_id: int


@dataclass(frozen=True)
class RemovedFile:
    """An entry removed by the import (T075 Q2).

    `file_deleted` is false when another entry still has the same content, which
    then keeps its text, images and original. `failed_paths` are volume files that
    could not be deleted (orphaned bytes; the rows are gone).
    """

    rel_path: str
    entry_id: int
    file_deleted: bool
    failed_paths: tuple[str, ...]


@dataclass(frozen=True)
class HashedFile:
    """A mapped file and the SHA-256 and size of its content."""

    scanned: ScannedFile
    mapping: FolderMapping
    sha256: str
    size_bytes: int

    @property
    def rel_path(self) -> str:
        return self.scanned.rel_path


@dataclass(frozen=True)
class ReimportPlan:
    """How each mapped file and each existing entry is handled (T078 Q1, T075 Q2).

    - `unchanged`: the path has an entry with this content;
    - `moved`: the path has no entry, and an entry with this content lost its path;
      the oldest such entry is moved here;
    - `new`: the path has no entry and no gone entry has this content;
    - `changed`: the path has an entry with other content, which is removed;
    - `removed`: entries whose path is gone from the folder and weren't moved;
    - `kept_unmapped`: entries whose path is still in the folder, but in a folder the
      map no longer has. They are kept as they are and listed in the report.
    """

    unchanged: tuple[tuple[HashedFile, ArchiveEntry], ...]
    moved: tuple[tuple[HashedFile, ArchiveEntry], ...]
    new: tuple[HashedFile, ...]
    changed: tuple[tuple[HashedFile, ArchiveEntry], ...]
    removed: tuple[ArchiveEntry, ...]
    kept_unmapped: tuple[ArchiveEntry, ...]


@dataclass(frozen=True)
class ImportReport:
    """What an import or re-import did, by path.

    `new` and `changed` were imported (`changed` after removing the old version,
    listed in `replaced`); `moved` and `unchanged` were not processed again;
    `removed` left the folder. `kept_unmapped` are imported paths still in the
    folder whose folder is no longer in the map: they keep their entry.
    """

    folder: Path
    total_bytes: int
    file_count: int
    max_bytes: int
    new: tuple[ImportedFile, ...]
    changed: tuple[ImportedFile, ...]
    moved: tuple[MovedFile, ...]
    unchanged: tuple[UnchangedFile, ...]
    removed: tuple[RemovedFile, ...]
    replaced: tuple[RemovedFile, ...]
    kept_unmapped: tuple[str, ...]
    skipped: tuple[SkippedFile, ...]
    mapping: MappingResult

    @property
    def imported(self) -> tuple[ImportedFile, ...]:
        """The files stored by this run: new and changed."""
        return self.new + self.changed

    @property
    def queued(self) -> int:
        """How many `extract` jobs this run queued."""
        return sum(1 for item in self.imported if item.queued)

    @property
    def failed_paths(self) -> tuple[str, ...]:
        """Volume files of removed entries that could not be deleted."""
        return tuple(
            path
            for removal in self.removed + self.replaced
            for path in removal.failed_paths
        )

    def lines(self) -> list[str]:
        """The report printed by the CLI: counts, then one line per path."""
        lines = [
            f"Archive import of {self.folder}",
            (
                f"Folder size: {format_size(self.total_bytes)} in "
                f"{self.file_count} files (limit {format_size(self.max_bytes)})"
            ),
            f"Queued for processing: {self.queued}",
        ]
        lines += _imported_lines("New", _rows(self.new))
        lines += _imported_lines("Changed, old version removed", _rows(self.changed))
        lines.append(f"Moved, not processed again: {len(self.moved)}")
        lines += [
            f"  {item.old_path} -> {item.rel_path} ({describe(item.mapping)})"
            for item in self.moved
        ]
        lines.append(f"Unchanged, not processed again: {len(self.unchanged)}")
        for unchanged in self.unchanged:
            note = (
                f" [labels updated: {describe(unchanged.mapping)}]"
                if unchanged.labels_updated
                else ""
            )
            lines.append(f"  {unchanged.rel_path}{note}")
        lines.append(f"Removed, no longer in the folder: {len(self.removed)}")
        for removed in self.removed:
            note = (
                "" if removed.file_deleted else " [content kept: another path has it]"
            )
            lines.append(f"  {removed.rel_path}{note}")
        if self.kept_unmapped:
            lines.append(
                f"Kept, folder no longer in {ARCHIVE_MAP_FILENAME}: "
                f"{len(self.kept_unmapped)}"
            )
            lines += [f"  {path}" for path in self.kept_unmapped]
        if self.failed_paths:
            lines.append(
                f"Could not be deleted from the file store: {len(self.failed_paths)}"
            )
            lines += [f"  {path}" for path in self.failed_paths]
        lines.append(f"Skipped: {len(self.skipped)}")
        lines += [f"  {item.rel_path}: {item.reason}" for item in self.skipped]
        return lines + self.mapping.report_lines()


@dataclass(frozen=True)
class PlannedImport:
    """What an import of `folder` would do, worked out by `prepare_import`.

    Nothing was stored, removed or queued to make it. `existing` is the number of
    archive entries before the import; `stored` holds the contents of new and changed
    files that already have a `files` row, so they would queue no job.
    """

    folder: Path
    total_bytes: int
    file_count: int
    max_bytes: int
    plan: ReimportPlan
    skipped: tuple[SkippedFile, ...]
    mapping: MappingResult
    existing: int
    stored: frozenset[str]

    @property
    def deletions(self) -> int:
        """Entries the import would delete: removed, and old versions of changed files.

        Both lose their page text, page images and original (T075 Q2), so a folder
        copy with damaged or emptied files counts as much as a missing one.
        """
        return len(self.plan.removed) + len(self.plan.changed)

    def over_limits(self, limits: DeletionLimits) -> bool:
        """True when the deletions are over either limit and need confirmation."""
        if self.deletions == 0:
            return False
        return (
            self.deletions > limits.max_files
            or self.deletions * 100 > limits.max_percent * self.existing
        )

    def deletion_summary(self) -> str:
        percent = 100 * self.deletions / self.existing if self.existing else 0.0
        return (
            f"The import would delete {self.deletions} of {self.existing} archive "
            f"entries ({percent:.1f}%): {len(self.plan.removed)} no longer in the "
            f"folder and {len(self.plan.changed)} old versions of changed files."
        )

    def queued_paths(self) -> dict[str, bool]:
        """For each new and changed path, whether importing it would queue a job.

        The first path with content that isn't stored yet queues one; the others with
        the same content find it stored, as `apply_import` does (new, then changed).
        """
        seen = set(self.stored)
        queued: dict[str, bool] = {}
        items = [*self.plan.new, *(item for item, _ in self.plan.changed)]
        for item in items:
            queued[item.rel_path] = item.sha256 not in seen
            seen.add(item.sha256)
        return queued

    def lines(self) -> list[str]:
        """The dry-run report: what `apply_import` would do, by path."""
        queued = self.queued_paths()
        plan = self.plan
        lines = [
            f"Dry run of the archive import of {self.folder}: nothing was changed",
            (
                f"Folder size: {format_size(self.total_bytes)} in "
                f"{self.file_count} files (limit {format_size(self.max_bytes)})"
            ),
            f"Would queue for processing: {sum(queued.values())}",
        ]
        label = "to be queued for processing"
        lines += _imported_lines(
            "New",
            [(item.rel_path, item.mapping, queued[item.rel_path]) for item in plan.new],
            label,
        )
        lines += _imported_lines(
            "Changed, old version would be removed",
            [
                (item.rel_path, item.mapping, queued[item.rel_path])
                for item, _ in plan.changed
            ],
            label,
        )
        lines.append(f"Moved, would not be processed again: {len(plan.moved)}")
        lines += [
            f"  {entry.rel_path} -> {item.rel_path} ({describe(item.mapping)})"
            for item, entry in plan.moved
        ]
        lines.append(f"Unchanged, not processed again: {len(plan.unchanged)}")
        for item, entry in plan.unchanged:
            note = (
                f" [labels would be updated: {describe(item.mapping)}]"
                if _labels(entry) != _labels_of(item.mapping)
                else ""
            )
            lines.append(f"  {item.rel_path}{note}")
        lines.append(f"Would be removed, no longer in the folder: {len(plan.removed)}")
        lines += [f"  {entry.rel_path}" for entry in plan.removed]
        if plan.kept_unmapped:
            lines.append(
                f"Kept, folder no longer in {ARCHIVE_MAP_FILENAME}: "
                f"{len(plan.kept_unmapped)}"
            )
            lines += [f"  {entry.rel_path}" for entry in plan.kept_unmapped]
        lines.append(f"Skipped: {len(self.skipped)}")
        lines += [f"  {item.rel_path}: {item.reason}" for item in self.skipped]
        lines += self.mapping.report_lines()
        return [*lines, self.deletion_summary()]


def _rows(items: Sequence[ImportedFile]) -> list[tuple[str, FolderMapping, bool]]:
    return [(item.rel_path, item.mapping, item.queued) for item in items]


def _imported_lines(
    title: str,
    items: Sequence[tuple[str, FolderMapping, bool]],
    queued_label: str = "queued for processing",
) -> list[str]:
    queued = sum(1 for _, _, is_queued in items if is_queued)
    lines = [
        (
            f"{title}: {len(items)} ({queued} {queued_label}, "
            f"{len(items) - queued} with content already stored)"
        )
    ]
    for rel_path, mapping, is_queued in items:
        note = "" if is_queued else " [content already stored]"
        lines.append(f"  {rel_path} ({describe(mapping)}){note}")
    return lines


def load_import_settings(environ: Mapping[str, str] | None = None) -> ImportSettings:
    """`DATABASE_URL`, the size limits and the deletion limits.

    The folder size limit is `GIU_ARCHIVE_MAX_GB` (decimal GB, default 10); the
    per-file limit is `MAX_DOWNLOAD_BYTES`, shared with CMS downloads (default
    100 MB); the deletion limits are `GIU_ARCHIVE_MAX_DELETE_PERCENT` (default 20)
    and `GIU_ARCHIVE_MAX_DELETE_FILES` (default 50). The CMS credentials are never
    read. Raises `ConfigError` naming the variable.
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
        database_url=Secret(env["DATABASE_URL"]),
        max_bytes=int(max_gb * GB),
        max_file_bytes=load_max_download_bytes(env),
        deletion_limits=deletion_limits(
            env.get(MAX_DELETE_PERCENT_VARIABLE),
            env.get(MAX_DELETE_FILES_VARIABLE),
            percent_name=MAX_DELETE_PERCENT_VARIABLE,
            files_name=MAX_DELETE_FILES_VARIABLE,
        ),
    )


def deletion_limits(
    max_percent: str | None,
    max_files: str | None,
    *,
    percent_name: str = MAX_DELETE_PERCENT_FLAG,
    files_name: str = MAX_DELETE_FILES_FLAG,
    defaults: DeletionLimits = DeletionLimits(),
) -> DeletionLimits:
    """Parse the deletion limits; an empty or missing value keeps the default.

    The percentage is a number from 0 to 100 and the file count a whole number from
    0 (0 asks for confirmation before any deletion). Raises `ConfigError` naming the
    variable or flag.
    """
    percent = defaults.max_percent
    if max_percent:
        try:
            percent = float(max_percent)
        except ValueError:
            percent = math.nan
        if not (math.isfinite(percent) and 0 <= percent <= 100):
            raise ConfigError(f"{percent_name} must be a number from 0 to 100.")
    count = defaults.max_files
    if max_files:
        try:
            count = int(max_files)
        except ValueError:
            count = -1
        if count < 0:
            raise ConfigError(f"{files_name} must be a whole number from 0.")
    return DeletionLimits(max_percent=percent, max_files=count)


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
    folder: Path,
    *,
    engine: Engine,
    store: FileStore,
    max_bytes: int,
    max_file_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
) -> ImportReport:
    """Import or re-import the archive `folder` (see the module docstring).

    Raises `ImportRefused` (not a folder, over the limit) or `ArchiveMapError`
    before anything is stored or removed. Running it again on the same folder
    changes nothing and queues nothing: every file is reported as unchanged.
    """
    planned = prepare_import(
        folder, engine=engine, max_bytes=max_bytes, max_file_bytes=max_file_bytes
    )
    return apply_import(planned, engine=engine, store=store)


def prepare_import(
    folder: Path,
    *,
    engine: Engine,
    max_bytes: int,
    max_file_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES,
) -> PlannedImport:
    """Steps 1 to 5: read the map, the folder and the archive entries, and plan.

    Only reads: nothing is stored, removed or queued, and the file store isn't used.
    Raises `ImportRefused` (not a folder, over the limit) or `ArchiveMapError`.
    A mapped file over `max_file_bytes` is skipped without being hashed.
    """
    if not folder.is_dir():
        raise ImportRefused(f"{folder} is not a folder.")
    archive_map = load_archive_map(folder)
    scan = scan_folder(folder)
    check_size(scan, max_bytes)
    accepted = {item.rel_path: item for item in scan.accepted}
    mapping = archive_map.map_paths(accepted)

    skipped = list(scan.skipped)
    too_large: list[SkippedFile] = []
    hashed: list[HashedFile] = []
    for mapped in mapping.mapped:
        scanned = accepted[mapped.rel_path]
        if scanned.size_bytes > max_file_bytes:
            too_large.append(
                over_file_limit(scanned.rel_path, scanned.size_bytes, max_file_bytes)
            )
            continue
        result = hash_file(scanned, mapped)
        if isinstance(result, SkippedFile):
            skipped.append(result)
        elif result.size_bytes > max_file_bytes:
            # It grew after the folder was walked.
            too_large.append(
                over_file_limit(result.rel_path, result.size_bytes, max_file_bytes)
            )
        else:
            hashed.append(result)
    with engine.connect() as connection:
        entries = list_archive_entries(connection)
        plan = plan_reimport(hashed, entries, scan=scan, mapping=mapping)
        to_store = {item.sha256 for item in plan.new}
        to_store |= {item.sha256 for item, _ in plan.changed}
        stored = _stored_contents(connection, to_store)
    imported = {entry.rel_path for entry in entries}
    skipped += [
        SkippedFile(item.rel_path, f"{item.reason}; {OLD_VERSION_KEPT}")
        if item.rel_path in imported
        else item
        for item in too_large
    ]
    return PlannedImport(
        folder=folder,
        total_bytes=scan.total_bytes,
        file_count=scan.file_count,
        max_bytes=max_bytes,
        plan=plan,
        skipped=tuple(skipped),
        mapping=mapping,
        existing=len(entries),
        stored=stored,
    )


def apply_import(
    planned: PlannedImport, *, engine: Engine, store: FileStore
) -> ImportReport:
    """Step 6: carry out the plan from `prepare_import` and report what was done."""
    plan = planned.plan
    skipped = list(planned.skipped)

    moved: list[MovedFile] = []
    new: list[ImportedFile] = []
    for item, entry in plan.moved:
        with engine.begin() as connection:
            updated = _relabel(connection, entry, item.rel_path, item.mapping)
        if updated is None:
            # Removed since the plan was made: import the file as new instead.
            new_result = import_file(
                engine, store, item.scanned, item.mapping, hashed=_hash_of(item)
            )
            _collect(new_result, new, skipped)
        else:
            moved.append(
                MovedFile(item.rel_path, entry.rel_path, item.mapping, entry.id)
            )

    unchanged: list[UnchangedFile] = []
    for item, entry in plan.unchanged:
        relabel = _labels(entry) != _labels_of(item.mapping)
        if relabel:
            with engine.begin() as connection:
                _relabel(connection, entry, item.rel_path, item.mapping)
        unchanged.append(UnchangedFile(item.rel_path, item.mapping, entry.id, relabel))

    for item in plan.new:
        new_result = import_file(
            engine, store, item.scanned, item.mapping, hashed=_hash_of(item)
        )
        _collect(new_result, new, skipped)

    changed: list[ImportedFile] = []
    replaced: list[RemovedFile] = []
    for item, entry in plan.changed:
        removal = remove_archive_entry(engine, store, entry.id)
        replaced.append(_removed(entry, removal))
        changed_result = import_file(
            engine, store, item.scanned, item.mapping, hashed=_hash_of(item)
        )
        if isinstance(changed_result, SkippedFile):
            skipped.append(
                SkippedFile(
                    changed_result.rel_path,
                    f"{changed_result.reason}; {OLD_VERSION_REMOVED}",
                )
            )
        else:
            changed.append(changed_result)

    removed = [
        _removed(entry, remove_archive_entry(engine, store, entry.id))
        for entry in plan.removed
    ]
    return ImportReport(
        folder=planned.folder,
        total_bytes=planned.total_bytes,
        file_count=planned.file_count,
        max_bytes=planned.max_bytes,
        new=tuple(new),
        changed=tuple(changed),
        moved=tuple(moved),
        unchanged=tuple(unchanged),
        removed=tuple(removed),
        replaced=tuple(replaced),
        kept_unmapped=tuple(entry.rel_path for entry in plan.kept_unmapped),
        skipped=tuple(skipped),
        mapping=planned.mapping,
    )


def hash_file(scanned: ScannedFile, mapped: MappedFile) -> HashedFile | SkippedFile:
    """The SHA-256 of a mapped file, or why it can't be read."""
    try:
        digest, size_bytes = sha256_of(scanned.path)
    except OSError as error:
        return SkippedFile(scanned.rel_path, unreadable(error))
    return HashedFile(scanned, mapped.mapping, digest, size_bytes)


def plan_reimport(
    hashed: list[HashedFile],
    entries: list[ArchiveEntry],
    *,
    scan: FolderScan,
    mapping: MappingResult,
) -> ReimportPlan:
    """Compare the folder's mapped files with the existing entries (T078 Q1).

    An entry counts as gone from the folder only if its path appears nowhere in
    `scan`: not accepted, not skipped, and not inside a folder that couldn't be
    read. Gone entries are moved to new paths with the same content (oldest entry
    first, paths in order); the rest are removed.
    """
    by_path = {entry.rel_path: entry for entry in entries}
    unchanged: list[tuple[HashedFile, ArchiveEntry]] = []
    changed: list[tuple[HashedFile, ArchiveEntry]] = []
    fresh: list[HashedFile] = []
    for item in sorted(hashed, key=lambda item: item.rel_path):
        entry = by_path.get(item.rel_path)
        if entry is None:
            fresh.append(item)
        elif entry.sha256 == item.sha256:
            unchanged.append((item, entry))
        else:
            changed.append((item, entry))

    present = {item.rel_path for item in scan.accepted}
    present |= {item.rel_path for item in scan.skipped}
    unreadable_folders = tuple(
        item.rel_path for item in scan.skipped if item.rel_path.endswith("/")
    )
    gone: dict[str, list[ArchiveEntry]] = {}
    for entry in sorted(entries, key=lambda entry: entry.id):
        if entry.rel_path not in present and not entry.rel_path.startswith(
            unreadable_folders
        ):
            gone.setdefault(entry.sha256, []).append(entry)

    moved: list[tuple[HashedFile, ArchiveEntry]] = []
    new: list[HashedFile] = []
    for item in fresh:
        candidates = gone.get(item.sha256)
        if candidates:
            moved.append((item, candidates.pop(0)))
        else:
            new.append(item)
    removed = sorted(
        (entry for left in gone.values() for entry in left),
        key=lambda entry: entry.rel_path,
    )
    unmapped = set(mapping.unmapped)
    kept_unmapped = tuple(by_path[path] for path in sorted(unmapped) if path in by_path)
    return ReimportPlan(
        unchanged=tuple(unchanged),
        moved=tuple(moved),
        new=tuple(new),
        changed=tuple(changed),
        removed=tuple(removed),
        kept_unmapped=kept_unmapped,
    )


def import_file(
    engine: Engine,
    store: FileStore,
    scanned: ScannedFile,
    mapping: FolderMapping,
    *,
    hashed: tuple[str, int] | None = None,
) -> FileResult:
    """Store one file and record its archive entry.

    The bytes go to `originals/<sha256>.<ext>` unless that content is already
    stored. The `files` row, the entry and the `extract` job (only for new content)
    are written in one transaction. If it fails, bytes written here are removed.
    `hashed` is the file's `(sha256, size)` when the caller already read it.

    A path that has an entry with other content is not replaced here: the caller
    removes the old version first (`run_import`). If one appears anyway, the file is
    skipped with `PATH_TAKEN`.
    """
    rel_path = scanned.rel_path
    if hashed is None:
        try:
            hashed = sha256_of(scanned.path)
        except OSError as error:
            return SkippedFile(rel_path, unreadable(error))
    digest, size_bytes = hashed

    with engine.connect() as connection:
        existing = find_archive_entry_by_path(connection, rel_path)
        stored = connection.execute(
            select(files.c.id).where(files.c.url == archive_key(digest))
        ).scalar_one_or_none()
    if existing is not None and existing.sha256 != digest:
        return SkippedFile(rel_path, PATH_TAKEN)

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
        return SkippedFile(rel_path, PATH_TAKEN)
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


def over_file_limit(rel_path: str, size_bytes: int, max_file_bytes: int) -> SkippedFile:
    """A mapped file too large to import, with its size and the limit (P04 R13)."""
    return SkippedFile(
        rel_path,
        f"over the per-file limit: {size_bytes} bytes, limit {max_file_bytes} bytes "
        f"({MAX_DOWNLOAD_BYTES_VARIABLE})",
    )


def main(
    folder: str,
    environ: Mapping[str, str] | None = None,
    *,
    dry_run: bool = False,
    yes: bool = False,
    max_delete_percent: str | None = None,
    max_delete_files: str | None = None,
    engine_factory: Callable[[Settings], Engine] = create_engine,
    stdin: TextIO | None = None,
) -> int:
    """`mcp-giu archive import [--dry-run] [--yes] <folder>`: print the report.

    Returns 1 if the import was refused or not confirmed; nothing was changed then.
    The `--max-delete-*` flags override the `GIU_ARCHIVE_MAX_DELETE_*` variables.
    """
    try:
        settings = load_import_settings(environ)
        limits = deletion_limits(
            max_delete_percent, max_delete_files, defaults=settings.deletion_limits
        )
        engine = engine_factory(Settings(database_url=settings.database_url))
    except ConfigError as error:
        print(f"mcp-giu archive import: {error}", file=sys.stderr)
        return 1
    try:
        try:
            planned = prepare_import(
                Path(folder),
                engine=engine,
                max_bytes=settings.max_bytes,
                max_file_bytes=settings.max_file_bytes,
            )
        except (ArchiveMapError, ImportRefused) as error:
            print(f"mcp-giu archive import: {error}", file=sys.stderr)
            return 1
        if dry_run:
            print("\n".join(planned.lines()))
            return 0
        if planned.over_limits(limits) and not yes:
            print("\n".join(planned.lines()))
            if not _confirm(planned, limits, sys.stdin if stdin is None else stdin):
                return 1
        report = apply_import(
            planned, engine=engine, store=FileStore.from_environ(environ)
        )
    finally:
        engine.dispose()
    print("\n".join(report.lines()))
    return 0


def _confirm(planned: PlannedImport, limits: DeletionLimits, stdin: TextIO) -> bool:
    """Ask on a terminal whether to go on; refuse when nobody can answer."""
    limit = (
        f"The limit without confirmation is {limits.max_percent:g}% of the entries "
        f"or {limits.max_files} files ({MAX_DELETE_PERCENT_FLAG}, "
        f"{MAX_DELETE_FILES_FLAG})."
    )
    prefix = "mcp-giu archive import:"
    if not stdin.isatty():
        print(
            f"{prefix} {planned.deletion_summary()} {limit} Nothing was changed. "
            "Check that the folder is complete, then run again with --yes to "
            "import it anyway.",
            file=sys.stderr,
        )
        return False
    print(f"{planned.deletion_summary()} {limit}", file=sys.stderr)
    print("Delete them and import? [y/N] ", end="", file=sys.stderr, flush=True)
    if stdin.readline().strip().lower() in ("y", "yes"):
        return True
    print(f"{prefix} not confirmed. Nothing was changed.", file=sys.stderr)
    return False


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


def _hash_of(item: HashedFile) -> tuple[str, int]:
    return item.sha256, item.size_bytes


def _stored_contents(connection: Connection, digests: set[str]) -> frozenset[str]:
    """The `digests` that already have an archive `files` row (no job to queue)."""
    if not digests:
        return frozenset()
    keys = [archive_key(digest) for digest in digests]
    rows = connection.execute(select(files.c.sha256).where(files.c.url.in_(keys)))
    return frozenset(str(digest) for digest in rows.scalars())


def _labels(entry: ArchiveEntry) -> tuple[str, str | None, str | None]:
    return entry.kind, entry.course_code, entry.semester


def _labels_of(mapping: FolderMapping) -> tuple[str, str | None, str | None]:
    return mapping.kind, mapping.course_code, mapping.semester


def _relabel(
    connection: Connection, entry: ArchiveEntry, rel_path: str, mapping: FolderMapping
) -> ArchiveEntry | None:
    return update_archive_entry(
        connection,
        entry.id,
        rel_path=rel_path,
        kind=mapping.kind,
        course_code=mapping.course_code,
        semester=mapping.semester,
    )


def _collect(
    result: FileResult, imported: list[ImportedFile], skipped: list[SkippedFile]
) -> None:
    if isinstance(result, SkippedFile):
        skipped.append(result)
    else:
        imported.append(result)


def _removed(entry: ArchiveEntry, removal: ArchiveRemoval | None) -> RemovedFile:
    # `None`: the entry was already gone, so nothing of it is left to delete here.
    if removal is None:
        return RemovedFile(entry.rel_path, entry.id, False, ())
    return RemovedFile(
        entry.rel_path, entry.id, removal.file_deleted, removal.failed_paths
    )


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
