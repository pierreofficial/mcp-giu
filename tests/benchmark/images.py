"""Lecture image benchmark (T145, T147): what the pictures cost and how many reach the
app, on a folder of real files.

Every PDF, PowerPoint, Word, PNG and JPG file in FOLDER is served by the fake CMS to an
in-process dev server, in a scratch database on `DATABASE_URL` that is dropped
afterwards. Each file is read once (download and extraction), the worker's background
work is run and timed, then the file is read `--repeat` times from page 1 to "End of
file". Last, small new files are opened while a real worker loop is busy with the
background work of the whole folder, to see how long a student waits for them:

    uv run python tests/benchmark/images.py FOLDER [--repeat 5] [--cap 8] [--new 10]

With `--first`, it only opens each file of the folder once in an empty database, with a
real worker loop running, and measures how long the first `read_file` takes and how many
of its part's images come with it. `--wait` changes how long it waits for them.

It also runs on the code before T145, for a comparison measured the same way: put that
checkout's `src` first in `PYTHONPATH`. PowerPoint needs LibreOffice (`soffice`); without
it, slides are listed instead of attached.

Only numbers are printed. Files are numbered in name order, never named.
"""

import argparse
import asyncio
import io
import os
import random
import re
import statistics
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parents[1]
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

TYPES = ("pdf", "pptx", "docx", "png", "jpg", "jpeg")
PAGE = re.compile(r"^### (?:Page|Slide) (\d+)$", re.MULTILINE)
IMAGE_TOKENS = 1_500
"""About what an app counts for one page image (D07)."""


@dataclass
class Measured:
    """One file's numbers. Times are in seconds, sizes in bytes."""

    ext: str
    size: int
    pages: int = 0
    first: float = 0.0
    background: float = 0.0
    levels: dict[str, int] = field(default_factory=dict)
    images: int = 0
    image_bytes: int = 0
    calls: int = 0
    seconds: list[float] = field(default_factory=list)
    reply_bytes: list[int] = field(default_factory=list)
    tokens: list[int] = field(default_factory=list)
    attached: list[int] = field(default_factory=list)
    error: str = ""


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="images.py", description=__doc__)
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    parser.add_argument("folder", type=Path)
    parser.add_argument("--repeat", type=int, default=5, help="cached reads per file")
    parser.add_argument("--cap", type=int, help="most images per part")
    parser.add_argument("--first", action="store_true", help="only first reads")
    parser.add_argument("--wait", type=float, help="seconds to wait for images (T147)")
    parser.add_argument(
        "--new", type=int, default=10, help="new files opened at the end"
    )
    return parser.parse_args(argv)


def percentile(values: Sequence[float], share: int) -> float:
    if len(values) < 2:
        return values[0] if values else 0.0
    return statistics.quantiles(values, n=100, method="inclusive")[share - 1]


def lecture_images(engine: Any, store: Any) -> Any:
    """The background work of T145, or None on older code."""
    try:
        from giu_cms_mcp.worker.visuals import LectureImages
    except ImportError:
        return None
    return LectureImages(engine, store)


def stored_pages(engine: Any, store: Any, url: str, measured: Measured) -> None:
    from sqlalchemy import text

    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT to_jsonb(p) - 'text' - 'tsv' AS page FROM file_pages p"
                " JOIN files f ON f.id = p.file_id WHERE f.url LIKE :url"
            ),
            {"url": f"%{url}"},
        ).all()
    measured.pages = len(rows)
    for (page,) in rows:
        level = page.get("visual") or "unchecked"
        measured.levels[level] = measured.levels.get(level, 0) + 1
        # A PNG or JPG file's image is the original, not one more file.
        if page["image_path"] and measured.ext in ("pdf", "pptx", "docx"):
            measured.images += 1
            measured.image_bytes += len(store.read(page["image_path"]))


async def measure_file(
    client: Any, item: Any, engine: Any, store: Any, clock: Any, repeat: int
) -> Measured:
    from benchmark.measure import Tokenizer, estimate_tokens, read_fully, result_text
    from file_reading import run_remaining_jobs
    from mcp.types import ImageContent
    from reading_fixtures import COURSE

    measured = Measured(item.fixture.ext, len(item.fixture.data))
    arguments = {**COURSE, "contentId": item.content_id}
    started = time.perf_counter()
    first = await client.call_tool("read_file", arguments)
    measured.first = time.perf_counter() - started
    if first.is_error:
        measured.error = "not read"
        return measured
    await asyncio.to_thread(run_remaining_jobs, engine, store)

    images = lecture_images(engine, store)
    if images is not None:
        started = time.perf_counter()
        while await asyncio.to_thread(images.run_next):
            pass
        measured.background = time.perf_counter() - started
        images.close()
    stored_pages(engine, store, item.url, measured)

    async def call_tool(name: str, values: dict[str, Any]) -> Any:
        started = time.perf_counter()
        result = await client.call_tool(name, values)
        # What a hosted server sends, base64 included.
        body = result.model_dump_json(by_alias=True, exclude_none=True)
        measured.seconds.append(time.perf_counter() - started)
        attached = sum(isinstance(part, ImageContent) for part in result.content)
        measured.reply_bytes.append(len(body.encode()))
        measured.attached.append(attached)
        measured.tokens.append(
            estimate_tokens(result_text(result)) + attached * IMAGE_TOKENS
        )
        return result

    for _ in range(repeat):
        read = await read_fully(call_tool, arguments, Tokenizer(False), clock.sleep)
        measured.calls = len(read.calls)
        measured.error = read.error or measured.error
    return measured


async def open_new_files(
    client: Any, items: Sequence[Any], engine: Any, store: Any
) -> list[float]:
    """Seconds until each of `items` is read for the first time, while a worker loop
    does the background work of every other file."""
    from reading_fixtures import COURSE
    from sqlalchemy import text

    from giu_cms_mcp.worker.loop import job_handlers, run

    images = lecture_images(engine, store)
    on_idle = None
    if images is not None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE file_pages SET visual = NULL, visual_queued = false,"
                    " image_path = NULL"
                )
            )
        on_idle = images.run_next
    stop = threading.Event()
    work = partial(run, engine, "bench", stop, job_handlers(engine, store))
    worker = threading.Thread(target=partial(work, on_idle=on_idle), daemon=True)
    worker.start()
    waits = []
    pauses = random.Random(145)
    try:
        for item in items:
            await asyncio.sleep(pauses.uniform(0.5, 1.5))
            started = time.perf_counter()
            result = await client.call_tool(
                "read_file", {**COURSE, "contentId": item.content_id}
            )
            assert not result.is_error
            waits.append(time.perf_counter() - started)
    finally:
        stop.set()
        await asyncio.to_thread(worker.join)
        if images is not None:
            images.close()
    return waits


def fixture(name: str, data: bytes) -> Any:
    from reading_fixtures import ReadingFixture

    ext = name.rsplit(".", 1)[1]
    return ReadingFixture(
        name=name, kind=ext, title="Fake", ext=ext, data=data, markers=()
    )


def folder_files(folder: Path) -> list[Any]:
    paths = sorted(
        path for path in folder.iterdir() if path.suffix.lower()[1:] in TYPES
    )
    return [
        fixture(f"file{n}{path.suffix.lower()}", path.read_bytes())
        for n, path in enumerate(paths, 1)
    ]


async def measure_first_reads(
    folder: Path, wait: float | None, engine: Any, store: Any
) -> list[tuple[float, int, int]]:
    """For each file: the seconds its first `read_file` took, the images that came with
    it, and the important pages in the part it returned. Each file is opened once the
    worker has finished the one before."""
    from benchmark.fixture_mode import UNLIMITED, fake_cms
    from benchmark.measure import result_text
    from mcp.client import Client
    from mcp.types import ImageContent
    from reading_fixtures import COURSE, place, serve_course
    from sqlalchemy import text
    from tool_harness import dev_server

    from giu_cms_mcp.cms.rate_limiter import RateLimiter
    from giu_cms_mcp.store.download import FileDownloader
    from giu_cms_mcp.store.reader import FileReader
    from giu_cms_mcp.worker.loop import job_handlers, run
    from giu_cms_mcp.worker.ocr import OcrProcess

    items = place(folder_files(folder), first_content_id=6001, folder=6001)
    cms = fake_cms()
    serve_course(cms, [items])
    reading = FileReader(FileDownloader(engine, store), engine)
    if wait is not None:
        reading = replace(reading, image_wait_seconds=wait)
    server = dev_server(
        cms,
        file_reader=reading,
        rate_limiter=RateLimiter(per_minute=UNLIMITED, burst=UNLIMITED),
    )
    images = lecture_images(engine, store)
    ocr_process = OcrProcess()
    idle = threading.Event()

    def on_idle() -> bool:
        ocr_process.close()
        if images.run_next():
            return True
        idle.set()
        return False

    stop = threading.Event()
    handlers = job_handlers(engine, store, ocr_process)
    worker = threading.Thread(
        target=partial(run, engine, "bench", stop, handlers, on_idle=on_idle),
        daemon=True,
    )
    worker.start()
    measured = []
    try:
        async with Client(server) as client:
            for number, item in enumerate(items, 1):
                print(f"{number}/{len(items)}", end="\r", file=sys.stderr, flush=True)
                started = time.perf_counter()
                result = await client.call_tool(
                    "read_file", {**COURSE, "contentId": item.content_id}
                )
                seconds = time.perf_counter() - started
                attached = sum(isinstance(p, ImageContent) for p in result.content)
                read = [int(n) for n in PAGE.findall(result_text(result))]
                await asyncio.sleep(1)
                idle.clear()
                await asyncio.to_thread(idle.wait)
                with engine.connect() as connection:
                    important = connection.scalar(
                        text(
                            "SELECT count(*) FROM file_pages p JOIN files f"
                            " ON f.id = p.file_id WHERE f.url LIKE :url"
                            " AND visual = 'important' AND page_no = ANY(:pages)"
                        ),
                        {"url": f"%{item.url}", "pages": read},
                    )
                measured.append((seconds, attached, important or 0))
                print(
                    f"{item.fixture.name} {seconds:.1f} s, {attached} of {important} images",
                    file=sys.stderr,
                    flush=True,
                )
    finally:
        stop.set()
        await asyncio.to_thread(worker.join)
        ocr_process.close()
        images.close()
    return measured


async def measure(
    folder: Path, repeat: int, new: int, engine: Any, store: Any
) -> tuple[list[Measured], list[float]]:
    from benchmark.fixture_mode import UNLIMITED, fake_cms
    from file_reading import FakeClock, reader
    from generated_files import FakePage, make_pdf
    from mcp.client import Client
    from reading_fixtures import place, serve_course
    from tool_harness import dev_server

    from giu_cms_mcp.cms.rate_limiter import RateLimiter
    from giu_cms_mcp.store.download import FileDownloader
    from giu_cms_mcp.store.reader import FileReader

    given = folder_files(folder)
    small = [
        fixture(
            f"new{n}.pdf", make_pdf([FakePage(f"Fake topic {n} {p}") for p in "abc"])
        )
        for n in range(new)
    ]
    items = place(given, first_content_id=6001, folder=6001)
    new_items = place(small, first_content_id=8001, folder=8001)
    cms = fake_cms()
    serve_course(cms, [items, new_items])

    limiter = RateLimiter(per_minute=UNLIMITED, burst=UNLIMITED)
    clock = FakeClock(engine, store)
    server = dev_server(
        cms, file_reader=reader(engine, store, clock), rate_limiter=limiter
    )
    results = []
    async with Client(server) as client:
        for number, item in enumerate(items, 1):
            print(f"{number}/{len(items)}", end="\r", file=sys.stderr, flush=True)
            results.append(
                await measure_file(client, item, engine, store, clock, repeat)
            )
    server = dev_server(
        cms,
        file_reader=FileReader(FileDownloader(engine, store), engine),
        rate_limiter=limiter,
    )
    async with Client(server) as client:
        waits = await open_new_files(client, new_items, engine, store) if new else []
    return results, waits


def row(number: int, m: Measured) -> list[str]:
    levels = " / ".join(
        str(m.levels.get(level, 0))
        for level in ("important", "maybe", "none", "unchecked")
    )
    return [
        str(number),
        m.ext,
        f"{m.size / 1e6:.1f}",
        str(m.pages),
        f"{m.first:.2f}",
        f"{m.background:.2f}",
        levels,
        f"{m.images} / {m.image_bytes / 1e6:.2f}",
        str(m.calls),
        f"{1000 * percentile(m.seconds, 50):.0f} / {1000 * percentile(m.seconds, 95):.0f}",
        str(max(m.attached, default=0)),
        f"{percentile(m.reply_bytes, 50) / 1000:.0f} / {max(m.reply_bytes, default=0) / 1000:.0f}",
        f"{percentile(m.tokens, 50):,.0f} / {max(m.tokens, default=0):,}",
        m.error,
    ]


HEADER = (
    "File",
    "Type",
    "MB",
    "Pages",
    "First read (s)",
    "Background (s)",
    "Important / maybe / none / unchecked",
    "Stored images / MB",
    "Calls",
    "Cached call (ms, p50 / p95)",
    "Most images in a call",
    "Reply (KB, p50 / max)",
    "Tokens per call (p50 / max)",
    "Error",
)


def totals(results: Sequence[Measured], waits: Sequence[float]) -> list[str]:
    def both(name: str, values: Sequence[float], digits: int = 2) -> str:
        middle, high = percentile(values, 50), percentile(values, 95)
        return f"- {name}: p50 {middle:,.{digits}f}, p95 {high:,.{digits}f}"

    attached_once = sum(sum(m.attached[: m.calls]) for m in results)
    important = sum(m.levels.get("important", 0) for m in results)
    return [
        f"- Files: {len(results)}, pages: {sum(m.pages for m in results)}",
        both("First read, s per file", [m.first for m in results]),
        both("Background work, s per file", [m.background for m in results]),
        both("Stored images, MB per file", [m.image_bytes / 1e6 for m in results]),
        (
            f"- Stored images: {sum(m.images for m in results)}, "
            f"{sum(m.image_bytes for m in results) / 1e6:.1f} MB"
        ),
        (
            f"- Important pages attached in one full read: {attached_once} of"
            f" {important} ({attached_once / max(important, 1):.0%})"
        ),
        both("Calls to read a file", [m.calls for m in results], 0),
        both("Cached call, ms", [1000 * s for m in results for s in m.seconds], 0),
        both("Reply, KB", [b / 1000 for m in results for b in m.reply_bytes], 0),
        both("Tokens per call", [t for m in results for t in m.tokens], 0),
        both(
            f"First read of a new small file while the worker is busy, s ({len(waits)})",
            waits,
        ),
    ]


def first_read_totals(measured: Sequence[tuple[float, int, int]]) -> list[str]:
    seconds = [m[0] for m in measured]
    pictured = [m for m in measured if m[2]]
    return [
        f"- Files: {len(measured)}, with important pages in part 1: {len(pictured)}",
        (
            f"- First read, s: p50 {percentile(seconds, 50):.2f},"
            f" p95 {percentile(seconds, 95):.2f}"
        ),
        (
            f"- Images in the first read: {sum(m[1] for m in measured)} of"
            f" {sum(m[2] for m in measured)}, all of them in"
            f" {sum(m[1] >= m[2] for m in pictured)} of {len(pictured)} files"
        ),
    ]


def main(argv: Sequence[str] | None = None) -> int:
    from benchmark.reading import quiet, scratch_database
    from benchmark.report import table

    from giu_cms_mcp.config import load_settings
    from giu_cms_mcp.store.db import create_engine
    from giu_cms_mcp.store.migrate import upgrade_to_head
    from giu_cms_mcp.store.volume import FileStore
    from giu_cms_mcp.tools import files as file_tools

    args = parse_args(sys.argv[1:] if argv is None else argv)
    quiet()
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.cap is not None:
        file_tools.MAX_ATTACHED_IMAGES = args.cap
    with scratch_database() as url, tempfile.TemporaryDirectory() as stored:
        engine = create_engine(load_settings({**os.environ, "DATABASE_URL": url}))
        try:
            upgrade_to_head(engine)
            if args.first:
                measured = asyncio.run(
                    measure_first_reads(
                        args.folder, args.wait, engine, FileStore(Path(stored))
                    )
                )
                rows = [
                    [str(n), f"{seconds:.2f}", str(attached), str(important)]
                    for n, (seconds, attached, important) in enumerate(measured, 1)
                ]
                header = ("File", "First read (s)", "Images", "Important pages")
                print(table(header, rows))
                print()
                print("\n".join(first_read_totals(measured)))
                return 0
            results, waits = asyncio.run(
                measure(
                    args.folder, args.repeat, args.new, engine, FileStore(Path(stored))
                )
            )
        finally:
            engine.dispose()
    if not results:
        print("No file to measure in this folder.", file=sys.stderr)
        return 2
    print(table(HEADER, [row(n, m) for n, m in enumerate(results, 1)]))
    print()
    print("\n".join(totals(results, waits)))
    return 0


if __name__ == "__main__":
    # The guard matters: the worker starts processes that import this file.
    sys.exit(main())
