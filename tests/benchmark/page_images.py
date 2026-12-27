"""How long a student waits for page images (T149): the web side of the measurement.

It plays the web container: the dev server on the fake CMS, on `DATABASE_URL` (an empty
database, migrated here) and the file store in `GIU_FILE_STORE`. The worker is a real
one, `mcp-giu worker` in its own container at production's limits, on the same database
and volume; start it once this prints "ready". FOLDER holds one course file per name:
`pages.pdf` (16 pages or more), `deck.pptx`, `scan.pdf` (OCR only) and `figures.pdf`.

    python tests/benchmark/page_images.py FOLDER --rounds 5 > result.json

It also runs on the code before T149, for a comparison measured the same way: put that
checkout's `src` first in `PYTHONPATH`. Only numbers are printed.

- `idle`, `ocr`: 1, 8 and 16 pages of `pages.pdf` asked for at once, by one-page calls
  and, where the tool has it, by one call with `pages`; while the worker is idle, and
  while it reads `--ocr-file` (`scan.pdf`). The time of each page and of the last one.
- `new`: the first `read_file` of each file as `--app`, the images in its reply, how many
  important pages its part has and how many of them the reply shows or names, when OCR
  started, and when its text and its first 1 and 8 important images were stored.
- `reply`: what `read_file` of the finished file sends to each app.
"""

import argparse
import asyncio
import base64
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parents[1]
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

COUNTS = (1, 8, 16)
IMAGE_TOKENS = 1_500
"""About what an app counts for one page image (D07)."""


class Bench:
    def __init__(self, folder: Path, engine: Any, store: Any) -> None:
        from benchmark.fixture_mode import UNLIMITED, fake_cms
        from benchmark.images import fixture
        from reading_fixtures import place, serve_course

        self.engine = engine
        self.store = store
        paths = sorted(folder.iterdir())
        self.items = {
            path.name: item
            for path, item in zip(
                paths,
                place(
                    [fixture(path.name, path.read_bytes()) for path in paths],
                    first_content_id=6001,
                    folder=6001,
                ),
                strict=True,
            )
        }
        self.cms = fake_cms()
        serve_course(self.cms, [list(self.items.values())])
        self.unlimited = UNLIMITED

    def server(self, app: str | None = None) -> Any:
        import inspect

        import tool_harness

        from giu_cms_mcp.cms.rate_limiter import GlobalRateLimiter, RateLimiter
        from giu_cms_mcp.store.download import FileDownloader
        from giu_cms_mcp.store.reader import FileReader

        options: dict[str, Any] = {}
        if "client_name" in inspect.signature(tool_harness.dev_server).parameters:
            options["client_name"] = app
        return tool_harness.dev_server(
            self.cms,
            file_reader=FileReader(
                FileDownloader(self.engine, self.store), self.engine
            ),
            rate_limiter=RateLimiter(per_minute=self.unlimited, burst=self.unlimited),
            global_limiter=GlobalRateLimiter(per_second=self.unlimited),
            **options,
        )

    def arguments(self, name: str) -> dict[str, Any]:
        from reading_fixtures import COURSE

        return {**COURSE, "contentId": self.items[name].content_id}

    def sql(self, statement: str, **values: Any) -> Any:
        from sqlalchemy import text

        with self.engine.begin() as connection:
            result = connection.execute(text(statement), values)
            return result.all() if result.returns_rows else None

    def file_id(self, name: str) -> int | None:
        rows = self.sql(
            "SELECT id FROM files WHERE url LIKE :url", url=f"%{self.items[name].url}"
        )
        return rows[0][0] if rows else None

    def forget(self, name: str) -> None:
        """The file is new again: no row, no job, no image."""
        file_id = self.file_id(name)
        if file_id is not None:
            for table, column in (("jobs", "file_id"), ("file_pages", "file_id")):
                self.sql(f"DELETE FROM {table} WHERE {column} = :id", id=file_id)
            self.sql("DELETE FROM files WHERE id = :id", id=file_id)
        digest = hashlib.sha256(self.items[name].fixture.data).hexdigest()
        self.store.delete(f"converted/{digest}.pdf")

    async def settled(self) -> None:
        """Wait until the worker has nothing left to do."""
        quiet = 0
        while quiet < 4:
            (left,) = self.sql(
                "SELECT (SELECT count(*) FROM jobs WHERE status IN"
                " ('queued','running')) + (SELECT count(*) FROM file_pages"
                " WHERE visual IS NULL OR visual_queued)"
            )[0]
            quiet = 0 if left else quiet + 1
            await asyncio.sleep(0.5)

    async def pages_at_once(
        self, client: Any, count: int, together: bool
    ) -> dict[str, Any]:
        from mcp.types import ImageContent

        file_id = self.file_id("pages.pdf")
        # The last call's pages that are drawn ahead aren't part of this one.
        while self.sql(
            "SELECT 1 FROM jobs WHERE kind = 'render' AND status IN"
            " ('queued','running') LIMIT 1"
        ):
            await asyncio.sleep(0.05)
        self.sql("DELETE FROM jobs WHERE file_id = :id", id=file_id)
        self.sql(
            "UPDATE file_pages SET image_path = NULL, visual = 'none',"
            " visual_queued = false WHERE file_id = :id",
            id=file_id,
        )
        arguments = self.arguments("pages.pdf")
        started = time.perf_counter()

        async def ask(**which: Any) -> tuple[float, int, int]:
            seconds, got, size = 0.0, 0, 0
            missing = True
            while missing:
                result = await client.call_tool("view_page", {**arguments, **which})
                seconds = time.perf_counter() - started
                pictures = [p for p in result.content if isinstance(p, ImageContent)]
                got = len(pictures)
                size = len(result.model_dump_json(by_alias=True))
                missing = not got
            return seconds, got, size

        if together:
            asked = [ask(pages=f"1-{count}")]
        else:
            asked = [ask(page=n) for n in range(1, count + 1)]
        answers = await asyncio.gather(*asked)
        return {
            "count": count,
            "together": together,
            "seconds": [round(a[0], 3) for a in answers],
            "images": sum(a[1] for a in answers),
            "bytes": sum(a[2] for a in answers),
        }

    async def stop_ocr(self, name: str) -> None:
        """Forget a file whose OCR may be running, once the worker is done with it."""
        self.sql("DELETE FROM jobs WHERE status = 'queued' AND kind = 'ocr'")
        while self.sql("SELECT 1 FROM jobs WHERE status = 'running'"):
            await asyncio.sleep(0.2)
        self.forget(name)

    async def busy_with_ocr(self, client: Any, name: str) -> None:
        """Open `name` as a new file and wait until its first OCR batch runs."""
        await self.stop_ocr(name)
        await client.call_tool("read_file", self.arguments(name))
        while not self.sql(
            "SELECT 1 FROM jobs WHERE kind = 'ocr' AND status = 'running'"
        ):
            await asyncio.sleep(0.02)
        # Not at the very start of a batch: a student asks at any moment.
        await asyncio.sleep(0.7)

    async def open_new(self, client: Any, name: str) -> dict[str, Any]:
        from mcp.types import ImageContent

        self.forget(name)
        times: dict[str, float] = {}
        started = time.perf_counter()
        done = asyncio.Event()

        async def watch() -> None:
            while True:
                rows = await asyncio.to_thread(
                    self.sql,
                    "SELECT f.status, count(p.*) AS pages,"
                    " count(*) FILTER (WHERE visual = 'important') AS important,"
                    " count(*) FILTER (WHERE visual IS NULL) AS unchecked,"
                    " count(*) FILTER (WHERE visual = 'important' AND image_path"
                    " IS NOT NULL) AS images, bool_or(visual_queued) AS queued,"
                    " EXISTS (SELECT 1 FROM jobs WHERE jobs.file_id = f.id AND"
                    " kind = 'ocr' AND locked_at IS NOT NULL) AS ocr"
                    " FROM files f LEFT JOIN file_pages p ON p.file_id = f.id"
                    " WHERE f.url LIKE :url GROUP BY f.id",
                    url=f"%{self.items[name].url}",
                )
                now = round(time.perf_counter() - started, 2)
                if rows:
                    row = rows[0]
                    if row.pages:
                        times.setdefault("pages_stored", now)
                    if row.ocr:
                        times.setdefault("ocr_started", now)
                    if row.status == "ready":
                        times.setdefault("text_complete", now)
                    if row.images:
                        times.setdefault("image_1", now)
                    if row.images >= 8:
                        times.setdefault("image_8", now)
                    times["images"] = row.images
                    times["important"] = row.important
                    if row.status in ("ready", "failed") and not (
                        row.unchecked or row.queued
                    ):
                        times.setdefault("everything", now)
                        return
                if done.is_set() and now > 400:
                    return
                await asyncio.sleep(0.05)

        watching = asyncio.create_task(watch())
        result = await client.call_tool("read_file", self.arguments(name))
        times["reply"] = round(time.perf_counter() - started, 2)
        times["reply_images"] = sum(isinstance(p, ImageContent) for p in result.content)
        done.set()
        await watching
        times |= self.first_part(name, result)
        return times

    def first_part(self, name: str, result: Any) -> dict[str, int]:
        """The important pages of the part that was read, and those of them the reply
        shows or names in its `view_page` call."""
        from benchmark.measure import result_text

        text = result_text(result)
        last = re.search(r"Read (?:page|slide)s? (?:1\N{EN DASH})?(\d+) of", text)
        rows = self.sql(
            "SELECT page_no FROM file_pages WHERE file_id = :id AND page_no <= :last"
            " AND visual = 'important'",
            id=self.file_id(name),
            last=int(last.group(1)) if last else 0,
        )
        shown = {
            int(n) for n in re.findall(r"_Image \d+ of \d+: (?:page|slide) (\d+)", text)
        }
        named: set[int] = set()
        for pages in re.findall(
            r'view_page\([^)]*pages="([^"]*)"\)` to see them', text
        ):
            for pair in pages.split(","):
                first, _, end = pair.partition("-")
                named |= set(range(int(first), int(end or first) + 1))
        for page in re.findall(r"view_page\([^)]*page=(\d+)\)` to see it\.", text):
            named.add(int(page))
        important = {row.page_no for row in rows}
        return {
            "part_important": len(important),
            "part_shown": len(important & shown),
            "part_named": len(important & named),
        }

    async def reply(self, name: str, app: str | None) -> dict[str, Any]:
        from benchmark.measure import estimate_tokens, result_text
        from mcp.client import Client
        from mcp.types import ImageContent

        async with Client(self.server(app)) as client:
            result = await client.call_tool("read_file", self.arguments(name))
        pictures = [p for p in result.content if isinstance(p, ImageContent)]
        text = result_text(result)
        call = re.search(r'view_page\([^)]*pages="[^)]*\)', text)
        return {
            "images": len(pictures),
            "image_bytes": sum(len(base64.b64decode(p.data)) for p in pictures),
            "bytes": len(result.model_dump_json(by_alias=True, exclude_none=True)),
            "text_tokens": estimate_tokens(text),
            "tokens": estimate_tokens(text) + len(pictures) * IMAGE_TOKENS,
            "call": call.group(0) if call else None,
        }


async def measure(
    bench: Bench,
    rounds: int,
    parts: Sequence[str],
    ocr_file: str,
    app: str | None = None,
) -> dict[str, Any]:
    from mcp.client import Client

    results: dict[str, Any] = {"idle": [], "ocr": [], "new": {}, "reply": {}}
    async with Client(bench.server(app)) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        together = [False]
        if "pages" in tools["view_page"].input_schema["properties"]:
            together.append(True)
        for name in bench.items:
            await client.call_tool("read_file", bench.arguments(name))
        await bench.settled()
        for number in range(1, rounds + 1):
            print(f"round {number}/{rounds}", file=sys.stderr, flush=True)
            if "idle" in parts:
                for count in COUNTS:
                    for way in together:
                        await asyncio.sleep(0.3)
                        found = await bench.pages_at_once(client, count, way)
                        results["idle"].append(found)
            if "ocr" in parts:
                for count in COUNTS:
                    for way in together:
                        await bench.busy_with_ocr(client, ocr_file)
                        found = await bench.pages_at_once(client, count, way)
                        results["ocr"].append(found)
                await bench.stop_ocr(ocr_file)
            if "new" in parts:
                await bench.settled()
                for name in bench.items:
                    found = await bench.open_new(client, name)
                    results["new"].setdefault(name, []).append(found)
                    await bench.settled()
    if "reply" in parts:
        for name in bench.items:
            if bench.file_id(name) is None:
                continue
            for reader in ("Claude", "ChatGPT", "Google"):
                results["reply"].setdefault(name, {})[reader] = await bench.reply(
                    name, reader
                )
    return results


def main(argv: Sequence[str] | None = None) -> int:
    from benchmark.reading import quiet

    from giu_cms_mcp.config import load_settings
    from giu_cms_mcp.store.db import create_engine
    from giu_cms_mcp.store.migrate import upgrade_to_head
    from giu_cms_mcp.store.volume import FileStore

    parser = argparse.ArgumentParser(prog="page_images.py", description=__doc__)
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    parser.add_argument("folder", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--parts", default="idle,ocr,new,reply")
    parser.add_argument("--ocr-file", default="scan.pdf")
    parser.add_argument("--app", help="the app that asks, for example ChatGPT")
    args = parser.parse_args(argv)
    quiet()
    engine = create_engine(load_settings(os.environ))
    try:
        upgrade_to_head(engine)
        print("ready", file=sys.stderr, flush=True)
        bench = Bench(args.folder, engine, FileStore.from_environ(os.environ))
        parts = args.parts.split(",")
        results = asyncio.run(
            measure(bench, args.rounds, parts, args.ocr_file, args.app)
        )
    finally:
        engine.dispose()
    print(json.dumps(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
