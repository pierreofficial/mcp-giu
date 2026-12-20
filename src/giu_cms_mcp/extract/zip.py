"""ZIP archives: a listing, and each inner file read by its own type (D07).

The ZIP's own pages (`inner_path = ""`) hold its listing as a Markdown table: each
inner file's path, unpacked size, page count and status. Each inner file that can be
read is extracted by the extractor for its extension and its pages are stored under
its `inner_path`, the file's path inside the archive with `/` separators.

Archives come from the CMS, so they are untrusted. Nothing is ever unpacked to disk;
inner files are read into memory one at a time, and:

- an entry whose path could leave the archive (`..`, an absolute path, a drive letter,
  also when written with `\\`) or holds control characters is listed but not read;
- symbolic links, encrypted entries, duplicate paths and ZIPs inside the ZIP (not
  opened: one level only) are listed but not read;
- an entry compressed more than `MAX_COMPRESSION_RATIO` times (once it is over 1 MB
  unpacked) is listed but not read, as a likely ZIP bomb;
- an archive with more than `MAX_ENTRIES` entries, or whose entries add up to more than
  the download limit (`MAX_FILE_BYTES`) unpacked, is refused as a whole. An inner file
  is never read past its declared size, and its checksum is verified.

Entry names without the UTF-8 flag are read as UTF-8 when they are valid UTF-8 (as
written by most tools today), and as code page 437 (the ZIP default) otherwise.
"""

import lzma
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import PurePosixPath

from giu_cms_mcp.extract.base import PAGE_CHARS, ExtractError, Page
from giu_cms_mcp.extract.image import is_image
from giu_cms_mcp.extract.markdown import markdown_table
from giu_cms_mcp.limits import MAX_FILE_BYTES

MAX_ENTRIES = 2000
MAX_COMPRESSION_RATIO = 100
RATIO_CHECK_MIN_BYTES = 1024 * 1024

UNREADABLE = "The file is not a readable ZIP archive."
TOO_MANY_ENTRIES = f"The ZIP has more than {MAX_ENTRIES} entries."
DAMAGED_MEMBER = (
    "The file inside the ZIP is damaged or uses an unsupported compression method."
)
MISSING_MEMBER = "The file is not in the ZIP or can't be read from it."
TOO_LARGE = f"The ZIP is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB unpacked."

# Why a listed entry is not read.
UNSAFE_PATH = "unsafe path"
SYMBOLIC_LINK = "symbolic link"
DUPLICATE_PATH = "duplicate path"
ENCRYPTED = "encrypted"
NESTED_ZIP = "ZIP inside a ZIP, not opened"
COMPRESSION_RATIO = "compressed too much to be safe"

UTF8_NAME_FLAG = 0x800
ENCRYPTED_FLAG = 0x1
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
DRIVE = re.compile(r"[A-Za-z]:")
# Resource forks that macOS adds when it zips a folder; not course content.
MACOS_METADATA = "__MACOSX"


@dataclass(frozen=True)
class Member:
    """A file entry of the archive. `name` is its path with `/` separators (the
    `inner_path` when it is read). `skip` says why it is not read, if it isn't."""

    info: zipfile.ZipInfo
    name: str
    skip: str | None


@dataclass(frozen=True)
class ZipContents:
    """The listing pages and the inner files' pages, and the bytes of the inner PNG
    and JPG files by `inner_path`: those are their own page image (T035)."""

    pages: list[Page]
    images: dict[str, bytes]


def is_zip(ext: str) -> bool:
    return ext.lower().lstrip(".") == "zip"


def extract_zip(data: bytes) -> list[Page]:
    return read_zip(data).pages


def read_zip(data: bytes) -> ZipContents:
    # Imported here: the registry imports this module.
    from giu_cms_mcp.extract import EXTRACTORS, extract_file

    rows: list[list[str]] = []
    pages: list[Page] = []
    images: dict[str, bytes] = {}
    with open_archive(data) as archive:
        for member in list_members(archive):
            size = format_size(member.info.file_size)
            ext = extension(member.name)
            if member.skip is not None:
                rows.append([member.name, size, "", f"not read: {member.skip}"])
                continue
            if ext not in EXTRACTORS:
                rows.append([member.name, size, "", "unsupported file type"])
                continue
            try:
                content = read_entry(archive, member.info)
                inner_pages = extract_file(ext, content)
            except ExtractError as exc:
                rows.append([member.name, size, "", f"unreadable: {exc}"])
                continue
            pages += [replace(page, inner_path=member.name) for page in inner_pages]
            if is_image(ext):
                images[member.name] = content
            rows.append([member.name, size, str(len(inner_pages)), "read"])
    return ZipContents(listing_pages(rows) + pages, images)


def read_member(data: bytes, inner_path: str) -> bytes:
    """The bytes of the inner file stored under `inner_path` by `read_zip`. Raises
    `ExtractError` if the archive or that file can't be read."""
    with open_archive(data) as archive:
        for member in list_members(archive):
            if member.skip is None and member.name == inner_path:
                return read_entry(archive, member.info)
    raise ExtractError(MISSING_MEMBER)


def open_archive(data: bytes) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(BytesIO(data))
    except (zipfile.BadZipFile, EOFError, OSError, ValueError):
        raise ExtractError(UNREADABLE) from None


def list_members(archive: zipfile.ZipFile) -> list[Member]:
    """The archive's file entries in order, each with why it isn't read, if so.
    Raises `ExtractError` for too many entries or too large a total."""
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ExtractError(TOO_MANY_ENTRIES)
    if sum(info.file_size for info in infos) > MAX_FILE_BYTES:
        raise ExtractError(TOO_LARGE)
    members = []
    seen: set[str] = set()
    for info in infos:
        name = entry_name(info).replace("\\", "/")
        if name.endswith("/"):
            continue  # A folder.
        path = safe_path(name)
        if path is None:
            members.append(Member(info, printable(name), UNSAFE_PATH))
            continue
        if path.split("/")[0] == MACOS_METADATA:
            continue
        members.append(Member(info, path, skip_reason(info, path, seen)))
        seen.add(path)
    return members


def skip_reason(info: zipfile.ZipInfo, path: str, seen: set[str]) -> str | None:
    if stat.S_ISLNK(info.external_attr >> 16):
        return SYMBOLIC_LINK
    if path in seen:
        return DUPLICATE_PATH
    if info.flag_bits & ENCRYPTED_FLAG:
        return ENCRYPTED
    if is_zip(extension(path)):
        return NESTED_ZIP
    if (
        info.file_size > RATIO_CHECK_MIN_BYTES
        and info.file_size > MAX_COMPRESSION_RATIO * info.compress_size
    ):
        return COMPRESSION_RATIO
    return None


def entry_name(info: zipfile.ZipInfo) -> str:
    """The entry's name as written. `zipfile` decodes names without the UTF-8 flag as
    code page 437; most tools write UTF-8 without setting the flag."""
    if info.flag_bits & UTF8_NAME_FLAG:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("utf-8")
    except UnicodeError:
        return info.filename


def safe_path(name: str) -> str | None:
    """`name` without empty and `.` parts, or `None` if it could leave the archive
    or holds control characters."""
    if CONTROL.search(name) or name.startswith("/") or DRIVE.match(name):
        return None
    parts = [part for part in name.split("/") if part not in ("", ".")]
    if not parts or ".." in parts:
        return None
    return "/".join(parts)


def printable(name: str) -> str:
    return CONTROL.sub("\ufffd", name)


def extension(path: str) -> str:
    return PurePosixPath(path).suffix.lower().lstrip(".")


def read_entry(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    """The entry's bytes, never more than its declared size; reading to the end makes
    `zipfile` check the checksum."""
    try:
        with archive.open(info) as file:
            content = file.read(info.file_size + 1)
    except (
        zipfile.BadZipFile,
        zlib.error,
        lzma.LZMAError,
        NotImplementedError,
        RuntimeError,
        EOFError,
        OSError,
        ValueError,
    ):
        raise ExtractError(DAMAGED_MEMBER) from None
    if len(content) > info.file_size:
        raise ExtractError(DAMAGED_MEMBER)
    return content


def listing_pages(rows: list[list[str]]) -> list[Page]:
    """The listing as Markdown tables of at most about `PAGE_CHARS` characters each,
    split between rows, each page with the heading and the table header."""
    count = len(rows)
    heading = f"# ZIP listing: {count} file{'' if count == 1 else 's'}"
    if not rows:
        return [Page(page_no=1, text=f"{heading}\n\nThe ZIP is empty.")]
    header = ["Path", "Size", "Pages", "Status"]
    chunks: list[list[list[str]]] = [[]]
    size = 0
    for row in rows:
        row_size = len(markdown_table([header, row]).splitlines()[-1]) + 1
        if chunks[-1] and size + row_size > PAGE_CHARS:
            chunks.append([])
            size = 0
        chunks[-1].append(row)
        size += row_size
    return [
        Page(page_no=number, text=f"{heading}\n\n{markdown_table([header, *chunk])}")
        for number, chunk in enumerate(chunks, start=1)
    ]


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"
