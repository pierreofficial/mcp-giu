"""Lecture image benchmark (T145): what the pictures cost, on a folder of real files.

Every PDF, PowerPoint, Word, PNG and JPG file in FOLDER is served by the fake CMS to an
in-process dev server, in a scratch database on `DATABASE_URL` that is dropped
afterwards. Each file is read once (download and extraction), the worker's background
work is run and timed, then the file is read `--repeat` times from page 1 to "End of
file". Last, small new files are opened while a real worker loop is busy with the
background work of the whole folder, to see how long a student waits for them:

    uv run python tests/benchmark/images.py FOLDER [--repeat 5] [--cap 3] [--new 10]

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
import statistics
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parents[1]
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

TYPES = ("pdf", "pptx", "docx", "png", "jpg", "jpeg")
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
    parser.add_argument("--cap", type=int, help="most images per reply (T145)")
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


async def measure(
    folder: Path, repeat: int, new: int, engine: Any, store: Any
) -> tuple[list[Measured], list[float]]:
    from benchmark.fixture_mode import UNLIMITED, fake_cms
    from file_reading import FakeClock, reader
    from generated_files import FakePage, make_pdf
    from mcp.client import Client
    from reading_fixtures import ReadingFixture, place, serve_course
    from tool_harness import dev_server

    from giu_cms_mcp.cms.rate_limiter import RateLimiter
    from giu_cms_mcp.store.download import FileDownloader
    from giu_cms_mcp.store.reader import FileReader

    paths = sorted(
        path for path in folder.iterdir() if path.suffix.lower()[1:] in TYPES
    )

    def fixture(name: str, data: bytes) -> ReadingFixture:
        ext = name.rsplit(".", 1)[1]
        return ReadingFixture(
            name=name, kind=ext, title="Fake", ext=ext, data=data, markers=()
        )

    given = [
        fixture(f"file{n}{path.suffix.lower()}", path.read_bytes())
        for n, path in enumerate(paths, 1)
    ]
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
            f" {sum(m.levels.get('important', 0) for m in results)}"
        ),
        both("Cached call, ms", [1000 * s for m in results for s in m.seconds], 0),
        both("Reply, KB", [b / 1000 for m in results for b in m.reply_bytes], 0),
        both("Tokens per call", [t for m in results for t in m.tokens], 0),
        both(
            f"First read of a new small file while the worker is busy, s ({len(waits)})",
            waits,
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
