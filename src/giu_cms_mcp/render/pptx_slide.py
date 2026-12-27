"""PowerPoint slides to PNG: LibreOffice converts the deck to PDF, PyMuPDF draws the
slide (D07). PowerPoint itself is never used.

`convert_pptx_to_pdf` runs headless LibreOffice (`soffice --convert-to pdf`) in a fresh
temporary folder with its own LibreOffice profile, so conversions running at the same
time don't share state. The deck it converts has no links outside itself
(`write_without_external_links`, T066), so LibreOffice doesn't fetch the URLs or files
a deck names. Hidden slides are exported too, so PDF page n is slide n as
numbered by extraction (T032). The conversion is stopped after 2 minutes per file (T038
Q1): the whole process tree is killed and `ConversionTimeout` is raised. That, and a
LibreOffice that was killed (out of memory), may not be the deck's fault, so they are a
`ConversionInterrupted` (T149).

`render_slide` draws one page of the converted PDF scaled so its long side is about
1600 px, the same as PDF pages (T037 Q2). Slides are scaled up as well as down, so a
4:3 deck is as wide as a 16:9 one.

If the conversion fails, `render_slide_images` draws the slide's embedded pictures where
they sit on a blank slide instead (the D07 fallback).
"""

import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import zipfile
import zlib
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import quoteattr
from zipfile import BadZipFile

import pptx
import pymupdf
from pptx.exc import PackageNotFoundError
from pptx.shapes.base import BaseShape
from pptx.shapes.group import GroupShape
from pptx.shapes.picture import Picture
from pptx.util import Emu

from giu_cms_mcp.limits import MAX_FILE_BYTES
from giu_cms_mcp.render.pdf_page import MAX_LONG_SIDE, RenderError, render_pdf_page

CONVERT_TIMEOUT_SECONDS = 2 * 60
SOFFICE: tuple[str, ...] = ("soffice",)
RELATIONSHIPS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
URL_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
MAX_RELS_BYTES = 1024 * 1024
# A deck is at most `MAX_FILE_BYTES` downloaded; its parts are mostly compressed
# media already, so this only stops a ZIP bomb from being copied.
MAX_UNPACKED_BYTES = 4 * MAX_FILE_BYTES
# Impress' PDF export with hidden slides included; JSON filter options need
# LibreOffice 7.4 or later.
PDF_FILTER = (
    'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}'
)
# A slide's long side is at least 1 inch, so at this DPI the long side, not the DPI,
# always sets the scale: every slide is drawn with a long side of `MAX_LONG_SIDE`.
SLIDE_DPI = MAX_LONG_SIDE
EMU_PER_POINT = 12700
# python-pptx's default (4:3) when a deck doesn't give its slide size.
DEFAULT_SLIDE_SIZE = (Emu(9144000), Emu(6858000))

CONVERSION_FAILED = "LibreOffice could not convert the slides to PDF."
CONVERSION_TIMEOUT = (
    "Converting the slides with LibreOffice took longer than the 2-minute limit "
    "and was stopped."
)
PAGE_COUNT_MISMATCH = "The slides converted to PDF don't match the deck's slides."
UNREADABLE = "The file is not a readable PowerPoint file."
NO_SUCH_SLIDE = "The deck has no such slide."
NO_IMAGES = "The slide has no embedded images to show."


class ConversionError(RenderError):
    """LibreOffice could not convert the deck. The message is safe to store."""


class ConversionInterrupted(ConversionError):
    """The conversion was stopped from outside, so it may work later."""


class ConversionTimeout(ConversionInterrupted):
    pass


def convert_pptx_to_pdf(
    data: bytes,
    timeout: float = CONVERT_TIMEOUT_SECONDS,
    soffice: Sequence[str] = SOFFICE,
) -> bytes:
    """The PDF of the PPTX `data`, one page per slide (hidden slides included)."""
    slides = slide_count(data)
    with tempfile.TemporaryDirectory(prefix="giu-pptx-") as folder:
        work = Path(folder)
        source = work / "slides.pptx"
        write_without_external_links(data, source)
        output = work / "out"
        command = [
            *soffice,
            # A profile of its own: LibreOffice refuses to share one between runs.
            f"-env:UserInstallation={(work / 'profile').as_uri()}",
            "--headless",
            "--norestore",
            "--nologo",
            "--convert-to",
            PDF_FILTER,
            "--outdir",
            str(output),
            str(source),
        ]
        exit_code = run_killing_tree(command, work, timeout)
        # LibreOffice exits with 0 even when it could not convert the file.
        failure = ConversionInterrupted if exit_code else ConversionError
        try:
            pdf = (output / "slides.pdf").read_bytes()
        except FileNotFoundError:
            raise failure(CONVERSION_FAILED) from None
    try:
        with pymupdf.open(stream=pdf, filetype="pdf") as document:
            pages = document.page_count
    except RuntimeError:
        raise failure(CONVERSION_FAILED) from None
    if pages != slides:
        raise failure(PAGE_COUNT_MISMATCH)
    return pdf


def write_without_external_links(data: bytes, path: Path) -> None:
    """Write the PPTX `data` to `path` without its links outside the deck (T066).

    A deck can link a picture, a video or an OLE object by URL or file path
    (`TargetMode="External"`), and LibreOffice may load it while converting: a request
    from the worker to any host the deck names. Linked content isn't drawn from the
    deck anyway, so every such relationship is dropped and the other parts are copied
    unchanged. A deck without one is written as it is.
    """
    try:
        with zipfile.ZipFile(BytesIO(data)) as deck:
            members = deck.infolist()
            changed: dict[str, bytes] = {}
            for info in members:
                if info.filename.lower().endswith(".rels"):
                    if info.file_size > MAX_RELS_BYTES:
                        raise ConversionError(CONVERSION_FAILED)
                    cleaned = without_external_relationships(deck.read(info))
                    if cleaned is not None:
                        changed[info.filename] = cleaned
            if not changed:
                path.write_bytes(data)
                return
            if sum(info.file_size for info in members) > MAX_UNPACKED_BYTES:
                raise ConversionError(CONVERSION_FAILED)
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as output:
                for info in members:
                    entry = zipfile.ZipInfo(info.filename, info.date_time)
                    entry.compress_type = zipfile.ZIP_DEFLATED
                    if info.filename in changed:
                        output.writestr(entry, changed[info.filename])
                        continue
                    with deck.open(info) as member, output.open(entry, "w") as copy:
                        shutil.copyfileobj(member, copy)
    except (
        zipfile.BadZipFile,
        zlib.error,
        EOFError,
        NotImplementedError,
        RuntimeError,
        ElementTree.ParseError,
    ):
        raise ConversionError(CONVERSION_FAILED) from None


def without_external_relationships(xml: bytes) -> bytes | None:
    """The relationships part `xml` without its external relationships, or None
    when it has none. A target with a URL scheme counts as external too."""
    root = ElementTree.fromstring(xml)
    if root.tag != f"{{{RELATIONSHIPS_NS}}}Relationships":
        return None
    kept = [
        rel
        for rel in root
        if rel.get("TargetMode", "Internal") == "Internal"
        and not URL_SCHEME.match(rel.get("Target", ""))
    ]
    if len(kept) == len(root):
        return None
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        f'<Relationships xmlns="{RELATIONSHIPS_NS}">',
    ]
    for rel in kept:
        attributes = "".join(
            f" {name}={quoteattr(value)}"
            for name in ("Id", "Type", "Target")
            if (value := rel.get(name)) is not None
        )
        parts.append(f"<Relationship{attributes}/>")
    parts.append("</Relationships>")
    return "".join(parts).encode()


def run_killing_tree(command: list[str], cwd: Path, timeout: float) -> int:
    """Run `command` and return its exit code; after `timeout` seconds kill it and every
    process it started (`ConversionTimeout`). Nothing it starts is left running either
    way."""
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            # Its own process group, so the whole tree can be killed at once.
            start_new_session=sys.platform != "win32",
        )
    except FileNotFoundError:
        raise ConversionError(CONVERSION_FAILED) from None
    except OSError:
        # For example no memory for another process.
        raise ConversionInterrupted(CONVERSION_FAILED) from None
    try:
        return process.wait(timeout)
    except subprocess.TimeoutExpired:
        raise ConversionTimeout(CONVERSION_TIMEOUT) from None
    finally:
        kill_tree(process)


def kill_tree(process: subprocess.Popen[bytes]) -> None:
    if sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    elif process.poll() is None:
        # Development on Windows only; the image runs Linux.
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    process.kill()
    process.wait()


def render_slide(pdf: bytes, slide_no: int) -> bytes:
    """The PNG of slide `slide_no` (1-based) of a deck converted to `pdf`."""
    return render_pdf_page(pdf, slide_no, dpi=SLIDE_DPI)


def render_slide_images(data: bytes, slide_no: int) -> bytes:
    """The PNG of slide `slide_no` of the PPTX `data` showing only its embedded
    pictures, each where it sits on the slide, on a blank slide of the deck's size.
    Pictures PyMuPDF can't read (EMF, WMF, linked files) are left out."""
    presentation = open_deck(data)
    slides = presentation.slides
    if not 1 <= slide_no <= len(slides):
        raise RenderError(NO_SUCH_SLIDE)
    width = presentation.slide_width or DEFAULT_SLIDE_SIZE[0]
    height = presentation.slide_height or DEFAULT_SLIDE_SIZE[1]
    with pymupdf.open() as document:
        page = document.new_page(
            width=width / EMU_PER_POINT, height=height / EMU_PER_POINT
        )
        placed = 0
        for picture, rect in pictures(slides[slide_no - 1].shapes, TOP_LEVEL):
            try:
                blob = picture.image.blob
                page.insert_image(rect, stream=blob, keep_proportion=False)
            except (ValueError, KeyError, RuntimeError):
                continue
            placed += 1
        if not placed:
            raise RenderError(NO_IMAGES)
        pdf = document.tobytes()
    return render_slide(pdf, 1)


@dataclass(frozen=True)
class Transform:
    """Maps a shape's EMU position in its group (or on the slide) to slide points:
    `x' = x * scale_x + offset_x`."""

    scale_x: float
    scale_y: float
    offset_x: float
    offset_y: float

    def rect(self, left: int, top: int, width: int, height: int) -> pymupdf.Rect:
        x0 = left * self.scale_x + self.offset_x
        y0 = top * self.scale_y + self.offset_y
        return pymupdf.Rect(
            x0, y0, x0 + width * self.scale_x, y0 + height * self.scale_y
        )

    def inside(self, group: GroupShape) -> "Transform":
        """The transform for the shapes of `group`, whose children are placed in
        their own coordinates (`chOff`, `chExt`) stretched onto the group's box."""
        xfrm = group._element.grpSpPr.xfrm
        child_offset = None if xfrm is None else xfrm.find(qn_a("chOff"))
        child_extent = None if xfrm is None else xfrm.find(qn_a("chExt"))
        if child_offset is None or child_extent is None:
            return self
        cx, cy = int(child_extent.get("cx", 0)), int(child_extent.get("cy", 0))
        sx = group.width / cx if cx else 1.0
        sy = group.height / cy if cy else 1.0
        x = group.left - int(child_offset.get("x", 0)) * sx
        y = group.top - int(child_offset.get("y", 0)) * sy
        return Transform(
            self.scale_x * sx,
            self.scale_y * sy,
            self.offset_x + x * self.scale_x,
            self.offset_y + y * self.scale_y,
        )


TOP_LEVEL = Transform(1 / EMU_PER_POINT, 1 / EMU_PER_POINT, 0.0, 0.0)


def qn_a(tag: str) -> str:
    return f"{{http://schemas.openxmlformats.org/drawingml/2006/main}}{tag}"


def pictures(
    shapes: Iterable[BaseShape], transform: Transform
) -> Iterator[tuple[Picture, pymupdf.Rect]]:
    """Each picture with its box in slide points, in slide order, groups included."""
    for shape in shapes:
        if isinstance(shape, GroupShape):
            yield from pictures(shape.shapes, transform.inside(shape))
        elif isinstance(shape, Picture):
            box = (shape.left, shape.top, shape.width, shape.height)
            if None not in box and shape.width and shape.height:
                yield shape, transform.rect(*box)


def slide_count(data: bytes) -> int:
    return len(open_deck(data).slides)


def open_deck(data: bytes) -> pptx.presentation.Presentation:
    try:
        return pptx.Presentation(BytesIO(data))
    except (BadZipFile, PackageNotFoundError, KeyError, ValueError, SyntaxError):
        raise RenderError(UNREADABLE) from None
