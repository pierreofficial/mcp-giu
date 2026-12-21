"""Planning benchmark (T086): what it costs to learn a course's files before reading.

Course C's 18 files are served on the fake course page (whose fixture has 3 more file
items of its own), in a scratch database on `DATABASE_URL` that is dropped
afterwards:

    uv run python tests/benchmark/planning.py

Without `outline`, the only way to learn a file's size is `get_course` and then the
first `read_file` call of each file. With it, one `outline` call on the course lists
every file's state, pages, tokens and calls, and `outline` on a file lists its pages.
The `outline` rows are skipped on code that has no `outline` tool.

The `summarize_course` row (T087) follows that prompt's plan on course C, in a second
scratch database so no file has been read yet: `outline` on the course, then every
file read to "End of file", with the line and marker coverage of all the reads (as in
`reading.py`).
"""

import asyncio
import io
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parents[1]
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

Row = tuple[str, int, int, int | None]
FileRow = tuple[str, Row, Row | None]


@dataclass(frozen=True)
class Plan:
    """The `summarize_course` plan's calls, tokens (chars ÷ 4, and by the
    tokenizer when it is installed) and coverage."""

    calls: int
    tokens: int
    real_tokens: int | None
    lines_found: int
    lines: int
    markers_found: int
    markers: int


def _tokens(label: str, outputs: list[str], tokenizer: Any) -> Row:
    from benchmark.measure import estimate_tokens

    text = "".join(outputs)
    return (label, len(outputs), estimate_tokens(text), tokenizer.count(text))


async def _texts(client: Any, name: str, calls: list[dict[str, Any]]) -> list[str]:
    """What `name` returns for each of `calls`; none may be an error."""
    from benchmark.measure import result_text

    outputs = []
    for arguments in calls:
        result = await client.call_tool(name, arguments)
        assert not result.is_error, result_text(result)
        outputs.append(result_text(result))
    return outputs


async def plan(engine: Any, store: Any, tokenizer: Any) -> Plan | None:
    """The `summarize_course` plan (T087) on course C, in a database of its own so
    every file starts unread: `outline` on the course, then every file read to "End
    of file", with the line and marker coverage of all the reads. None on code
    without `outline`."""
    from benchmark.fixture_mode import UNLIMITED, fake_cms, stored_documents
    from benchmark.lossless import coverage
    from benchmark.measure import estimate_tokens, read_fully
    from file_reading import FakeClock, reader
    from mcp.client import Client
    from reading_fixtures import COURSE, course_c, place, serve_course
    from tool_harness import dev_server

    from giu_cms_mcp.cms.rate_limiter import RateLimiter

    items = place(course_c(), first_content_id=6101, folder=6101)
    cms = fake_cms()
    serve_course(cms, [items])
    clock = FakeClock(engine, store)
    server = dev_server(
        cms,
        file_reader=reader(engine, store, clock),
        rate_limiter=RateLimiter(per_minute=UNLIMITED, burst=UNLIMITED),
    )
    async with Client(server) as client:
        if "outline" not in {tool.name for tool in (await client.list_tools()).tools}:
            return None
        text = "".join(await _texts(client, "outline", [COURSE]))
        calls, tokens, real = 1, estimate_tokens(text), tokenizer.count(text)
        lines = lines_found = markers = markers_found = 0
        for item in items:
            read = await read_fully(
                client.call_tool,
                {**COURSE, "contentId": item.content_id},
                tokenizer,
                clock.sleep,
            )
            calls += len(read.calls)
            tokens += read.tokens
            real = (
                None
                if real is None or read.real_tokens is None
                else real + read.real_tokens
            )
            found = coverage(
                stored_documents(engine, item.url),
                "\n".join(read.outputs),
                item.fixture.markers,
            )
            lines += found.lines
            lines_found += found.lines_found
            markers += found.markers
            markers_found += found.markers_found
    return Plan(calls, tokens, real, lines_found, lines, markers_found, markers)


async def measure(
    engine: Any, store: Any, tokenizer: Any
) -> tuple[list[Row], list[FileRow]]:
    """The course C rows, and per fixture (F1-F7, then course C) its first
    `read_file` call and its `outline`."""
    from benchmark.fixture_mode import UNLIMITED, fake_cms
    from file_reading import FakeClock, reader
    from mcp.client import Client
    from reading_fixtures import (
        COURSE,
        course_c,
        place,
        serve_course,
        single_fixtures,
    )
    from tool_harness import dev_server

    from giu_cms_mcp.cms.rate_limiter import RateLimiter

    rows: list[Row] = []
    files: list[FileRow] = []
    groups = [
        ("course C", place(course_c(), first_content_id=6101, folder=6101)),
        ("F1-F7", place(single_fixtures(), first_content_id=6001, folder=6001)),
    ]
    for group, items in groups:
        # One course page per group, so the course outline is course C's alone.
        cms = fake_cms()
        serve_course(cms, [items])
        clock = FakeClock(engine, store)
        server = dev_server(
            cms,
            file_reader=reader(engine, store, clock),
            rate_limiter=RateLimiter(per_minute=UNLIMITED, burst=UNLIMITED),
        )
        async with Client(server) as client:
            tools = {tool.name for tool in (await client.list_tools()).tools}
            has_outline = "outline" in tools
            each = [{**COURSE, "contentId": item.content_id} for item in items]
            if group == "course C" and has_outline:
                cold = await _texts(client, "outline", [COURSE])
                rows.append(
                    _tokens(
                        "`outline` on the course, no file read yet", cold, tokenizer
                    )
                )
            course = await _texts(client, "get_course", [COURSE])
            firsts = await _texts(client, "read_file", each)
            outlines = await _texts(client, "outline", each) if has_outline else []
            if group == "course C":
                rows.append(
                    _tokens(
                        "`get_course` + first `read_file` call of each file",
                        course + firsts,
                        tokenizer,
                    )
                )
                if has_outline:
                    warm = await _texts(client, "outline", [COURSE])
                    rows.append(
                        _tokens("`outline` on the course, files read", warm, tokenizer)
                    )
                    rows.append(_tokens("`outline` on each file", outlines, tokenizer))
            for index, item in enumerate(items):
                name = item.fixture.name
                files.append(
                    (
                        group,
                        _tokens(name, [firsts[index]], tokenizer),
                        _tokens(name, [outlines[index]], tokenizer)
                        if has_outline
                        else None,
                    )
                )
    return rows, files


def _count(row: Row | None) -> str:
    if row is None:
        return "-"
    real = f"{row[3]:,}" if row[3] is not None else "-"
    return f"{row[2]:,} / {real}"


def _share(found: int, total: int) -> str:
    return "100%" if total == 0 else f"{found}/{total} ({found / total:.0%})"


def main() -> int:
    from benchmark.measure import Tokenizer
    from benchmark.reading import quiet, scratch_database

    from giu_cms_mcp.config import load_settings
    from giu_cms_mcp.store.db import create_engine
    from giu_cms_mcp.store.migrate import upgrade_to_head
    from giu_cms_mcp.store.volume import FileStore

    quiet()
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    tokenizer = Tokenizer()
    results: list[Any] = []
    # Two databases, so the plan's course C starts with no file read.
    for run in (measure, plan):
        with scratch_database() as url, tempfile.TemporaryDirectory() as stored:
            engine = create_engine(load_settings({**os.environ, "DATABASE_URL": url}))
            try:
                upgrade_to_head(engine)
                results.append(
                    asyncio.run(run(engine, FileStore(Path(stored)), tokenizer))
                )
            finally:
                engine.dispose()
    (rows, files), planned = results
    counted = f"chars ÷ 4 / {tokenizer.name}"
    print(f"| Course C (18 files) | Calls | Tokens ({counted}) |")
    print("|---|---|---|")
    for row in rows:
        print(f"| {row[0]} | {row[1]} | {_count(row)} |")
    print()
    if planned is not None:
        real = f"{planned.real_tokens:,}" if planned.real_tokens is not None else "-"
        print(
            f"| `summarize_course` plan on course C | Calls | Tokens ({counted}) "
            "| Line coverage | Marker coverage |"
        )
        print("|---|---|---|---|---|")
        print(
            "| `outline` on the course, then every file to the end "
            f"| {planned.calls} | {planned.tokens:,} / {real} "
            f"| {_share(planned.lines_found, planned.lines)} "
            f"| {_share(planned.markers_found, planned.markers)} |"
        )
        print()
    print(f"| File | Group | First `read_file` call ({counted}) | `outline` |")
    print("|---|---|---|---|")
    for group, first, outline in files:
        print(f"| `{first[0]}` | {group} | {_count(first)} | {_count(outline)} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
