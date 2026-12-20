"""The owner's `archive-map.yaml`: course, kind and semester per folder (T076).

The mapping file sits at the root of the owner's archive folder. Each top-level key
is the name of a top-level folder, mapped to its kind, its course code as shown by
`list_courses` (for example `CSEN 401`) and, optionally, its year or semester:

```yaml
CSEN 401 Exams:
  course: CSEN 401
  kind: exam
  semester: Spring 2025
CSEN 401 Quizzes:
  course: CSEN 401
  kind: quiz          # no semester: "semester unknown"
Bachelor Thesis:
  kind: thesis        # thesis and internship have no course
```

Every file in a folder gets that folder's mapping. A file in a folder that isn't in
the map, or directly at the folder root, is unmapped: the import skips it and lists
it in its report. Nothing is guessed from folder names (T076 Q1 to Q3).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import yaml

from giu_cms_mcp.store.archive import ARCHIVE_KINDS, COURSELESS_KINDS, ArchiveKind

ARCHIVE_MAP_FILENAME = "archive-map.yaml"
# How a missing semester is shown (T076 Q2); stored as a null `semester`.
SEMESTER_UNKNOWN = "semester unknown"

_ENTRY_KEYS = ("course", "kind", "semester")


class ArchiveMapError(ValueError):
    """The mapping file can't be used. `problems` names every bad entry."""

    def __init__(self, source: str, problems: Iterable[str]) -> None:
        self.source = source
        self.problems = tuple(problems)
        super().__init__(
            "\n".join([f"{source} is not valid:"] + [f"- {p}" for p in self.problems])
        )


@dataclass(frozen=True)
class FolderMapping:
    """What every file in one top-level folder is labelled with.

    `course_code` is `None` exactly for `thesis` and `internship`. `semester` is
    `None` when the map gives none ("semester unknown"). The fields fit
    `upsert_archive_entry` and `update_archive_entry` as they are.
    """

    folder: str
    kind: ArchiveKind
    course_code: str | None
    semester: str | None


@dataclass(frozen=True)
class MappedFile:
    rel_path: str
    mapping: FolderMapping


@dataclass(frozen=True)
class MappingResult:
    """The files of an import split by the map, for the import and its report.

    `unmapped` are the paths that are skipped (sorted); `unmapped_folders` are their
    top-level folders, with `""` for files directly at the root. `unused_folders`
    are map entries with no file, often a misspelt folder name.
    """

    mapped: tuple[MappedFile, ...]
    unmapped: tuple[str, ...]
    unmapped_folders: tuple[str, ...]
    unused_folders: tuple[str, ...]

    def report_lines(self) -> list[str]:
        """The unmapped part of the import report, one line per item."""
        lines = [
            (
                f"Unmapped files (folder not in {ARCHIVE_MAP_FILENAME}, skipped): "
                f"{len(self.unmapped)}"
            )
        ]
        lines += [f"  {path}" for path in self.unmapped]
        if self.unused_folders:
            lines.append(
                f"Folders in {ARCHIVE_MAP_FILENAME} with no files: "
                f"{len(self.unused_folders)}"
            )
            lines += [f"  {folder}" for folder in self.unused_folders]
        return lines


@dataclass(frozen=True)
class ArchiveMap:
    """A validated mapping file: top-level folder name to its `FolderMapping`."""

    folders: Mapping[str, FolderMapping]

    def lookup(self, rel_path: str) -> FolderMapping | None:
        """The mapping of the file at `rel_path`, or `None` if it is unmapped.

        `rel_path` is relative to the archive folder, with `/` separators, as stored
        in `archive_entries.rel_path`. Folder names match exactly (case included).
        """
        folder = top_level_folder(rel_path)
        return None if folder is None else self.folders.get(folder)

    def map_paths(self, rel_paths: Iterable[str]) -> MappingResult:
        """Split the folder's files into mapped and unmapped ones.

        The mapping file itself (`archive-map.yaml` at the root) is not archive
        content and is left out of both.
        """
        mapped: list[MappedFile] = []
        unmapped: list[str] = []
        used: set[str] = set()
        for rel_path in sorted(set(rel_paths)):
            if rel_path == ARCHIVE_MAP_FILENAME:
                continue
            mapping = self.lookup(rel_path)
            if mapping is None:
                unmapped.append(rel_path)
            else:
                mapped.append(MappedFile(rel_path, mapping))
                used.add(mapping.folder)
        return MappingResult(
            mapped=tuple(mapped),
            unmapped=tuple(unmapped),
            unmapped_folders=tuple(
                sorted({top_level_folder(path) or "" for path in unmapped})
            ),
            unused_folders=tuple(sorted(set(self.folders) - used)),
        )


def top_level_folder(rel_path: str) -> str | None:
    """The first folder of `rel_path`, or `None` for a file directly at the root.

    Raises `ValueError` for a path that isn't relative, or has an empty, `.` or `..`
    part.
    """
    parts = rel_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Not a relative path inside the archive folder: {rel_path!r}")
    return parts[0] if len(parts) > 1 else None


def load_archive_map(folder: Path) -> ArchiveMap:
    """Read and validate `archive-map.yaml` at the root of the archive `folder`.

    Raises `ArchiveMapError` if the file is missing, unreadable or invalid.
    """
    path = folder / ARCHIVE_MAP_FILENAME
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ArchiveMapError(
            ARCHIVE_MAP_FILENAME,
            [f"there is no {ARCHIVE_MAP_FILENAME} at the root of the archive folder"],
        ) from None
    except (OSError, UnicodeDecodeError) as error:
        raise ArchiveMapError(
            ARCHIVE_MAP_FILENAME, [f"it can't be read as UTF-8 text ({error})"]
        ) from None
    return parse_archive_map(text)


def parse_archive_map(text: str, *, source: str = ARCHIVE_MAP_FILENAME) -> ArchiveMap:
    """Validate the mapping file's text.

    Raises `ArchiveMapError` listing every problem, each naming its folder.
    """
    try:
        data = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as error:
        raise ArchiveMapError(source, [f"it is not valid YAML: {error}"]) from None
    if data is None:
        raise ArchiveMapError(source, ["it maps no folders"])
    if not isinstance(data, dict):
        raise ArchiveMapError(
            source, ["it must map folder names to their course, kind and semester"]
        )
    problems: list[str] = []
    folders: dict[str, FolderMapping] = {}
    for key, entry in data.items():
        if not isinstance(key, str):
            problems.append(
                f"folder {key!r}: the folder name must be text; put it in quotes"
            )
            continue
        mapping = _folder_mapping(key, entry, problems)
        if mapping is not None:
            folders[key] = mapping
    if not data:
        problems.append("it maps no folders")
    if problems:
        raise ArchiveMapError(source, problems)
    return ArchiveMap(folders)


def semester_label(semester: str | None) -> str:
    """The year or semester as shown with a file: "semester unknown" when missing."""
    return SEMESTER_UNKNOWN if semester is None else semester


def _folder_mapping(
    folder: str, entry: object, problems: list[str]
) -> FolderMapping | None:
    name = f"folder {folder!r}"
    before = len(problems)
    if folder != folder.strip() or folder in ("", ".", "..") or "/" in folder:
        problems.append(
            f"{name}: must be the name of one top-level folder (no '/', no "
            "leading or trailing spaces)"
        )
    if not isinstance(entry, dict):
        problems.append(
            f"{name}: must have 'kind' and, except for thesis and internship, 'course'"
        )
        return None
    unknown = sorted(str(key) for key in entry if key not in _ENTRY_KEYS)
    if unknown:
        problems.append(
            f"{name}: unknown field {', '.join(map(repr, unknown))}; allowed: "
            + ", ".join(_ENTRY_KEYS)
        )

    raw_kind = entry.get("kind")
    kind = raw_kind if raw_kind in ARCHIVE_KINDS else None
    if raw_kind is None:
        problems.append(f"{name}: 'kind' is missing; one of {_kinds()}")
    elif kind is None:
        problems.append(f"{name}: unknown kind {raw_kind!r}; one of {_kinds()}")

    course = entry.get("course")
    if course is not None and not (isinstance(course, str) and course.strip()):
        problems.append(
            f"{name}: 'course' must be a course code as shown by list_courses, "
            "for example 'CSEN 401'"
        )
    elif kind in COURSELESS_KINDS and course is not None:
        problems.append(f"{name}: {kind} material has no course; remove 'course'")
    elif kind is not None and kind not in COURSELESS_KINDS and course is None:
        problems.append(
            f"{name}: 'course' is missing; give the course code as shown by "
            "list_courses, for example 'CSEN 401'"
        )

    semester = entry.get("semester")
    if isinstance(semester, int) and not isinstance(semester, bool):
        semester = str(semester)
    if semester is not None and not (isinstance(semester, str) and semester.strip()):
        problems.append(
            f"{name}: 'semester' must be text, for example 'Spring 2025', or left out"
        )

    if len(problems) > before or kind is None:
        return None
    return FolderMapping(
        folder=folder,
        kind=cast(ArchiveKind, kind),
        course_code=course.strip() if isinstance(course, str) else None,
        semester=semester.strip() if isinstance(semester, str) else None,
    )


def _kinds() -> str:
    return ", ".join(ARCHIVE_KINDS)


class _UniqueKeyLoader(yaml.SafeLoader):
    """`SafeLoader` that rejects a key given twice instead of keeping the last one."""


def _construct_unique_mapping(
    loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[object, object]:
    seen: set[object] = set()
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in seen
        except TypeError:
            continue
        if duplicate:
            raise yaml.constructor.ConstructorError(
                None,
                None,
                f"{key!r} is given twice",
                key_node.start_mark,
            )
        seen.add(key)
    return loader.construct_mapping(node, deep=deep)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)
