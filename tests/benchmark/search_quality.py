"""Search quality benchmark (T151): how often `search` finds the right page.

`search_questions.json` holds 84 questions in English, Arabic and Franco about 18 public
PDFs (lecture slides, book chapters and papers), with the pages that answer each. The
PDFs aren't in the repo: FOLDER is any folder that has them, under any names, and a file
is recognised by its SHA-256. They are served by the fake CMS to an in-process dev
server and read into a scratch database on `DATABASE_URL`, which is dropped afterwards:

    uv run python tests/benchmark/search_quality.py FOLDER [--repeat 5] [--each]

Every question is searched twice: with the fixed `query` of the test set, and with
`ai_query`, the first query an AI model wrote for the question. The tables show how many
questions have a right page in the first 1, 3 and 10 results.

It also runs on older code, for a comparison measured the same way: put that checkout's
`src` first in `PYTHONPATH`.
"""

import argparse
import asyncio
import hashlib
import io
import json
import os
import statistics
import sys
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parents[1]
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

QUESTIONS = Path(__file__).with_name("search_questions.json")
FIRST_CONTENT_ID = 6101
TOPS = (1, 3, 10)


def pdfs_by_hash(folder: Path) -> dict[str, bytes]:
    found = {}
    for path in folder.rglob("*.pdf"):
        data = path.read_bytes()
        found[hashlib.sha256(data).hexdigest()[:16]] = data
    return found


async def read_files(files: list[Any], engine: Any, store: Any) -> None:
    """Read `files` on the dev server, then finish the worker's jobs, so that every page
    is in the index. A file's content ID is `FIRST_CONTENT_ID` plus its position."""
    from benchmark.fixture_mode import UNLIMITED, fake_cms
    from file_reading import FakeClock, reader, run_remaining_jobs
    from mcp.client import Client
    from reading_fixtures import COURSE, place, serve_course
    from tool_harness import dev_server, text

    from giu_cms_mcp.cms.rate_limiter import RateLimiter
    from giu_cms_mcp.dev import DEV_CACHE_USER_ID
    from giu_cms_mcp.store.search import SearchIndex

    items = place(files, first_content_id=FIRST_CONTENT_ID, folder=FIRST_CONTENT_ID)
    cms = fake_cms()
    serve_course(cms, [items])
    server = dev_server(
        cms,
        file_reader=reader(engine, store, FakeClock(engine, store)),
        search_index=SearchIndex(engine, local_user=DEV_CACHE_USER_ID),
        rate_limiter=RateLimiter(per_minute=UNLIMITED, burst=UNLIMITED),
    )
    async with Client(server) as client:
        for number, item in enumerate(items, 1):
            print(f"{number}/{len(items)}", end="\r", file=sys.stderr, flush=True)
            result = await client.call_tool(
                "read_file", {**COURSE, "contentId": item.content_id}
            )
            if result.is_error:
                raise RuntimeError(f"file {number}: {text(result)}")
    run_remaining_jobs(engine, store)


def first_right(
    hits: Sequence[tuple[str | None, int | None]], answers: dict[str, list[int]]
) -> int | None:
    """The position (from 1) of the first hit on a page that answers the question."""
    return next(
        (
            n
            for n, (name, page) in enumerate(hits, 1)
            if name is not None and page in answers.get(name, [])
        ),
        None,
    )


def measure(
    questions: list[dict[str, Any]], names: list[str], engine: Any, repeat: int
) -> tuple[dict[str, dict[str, int | None]], list[float]]:
    """The position of the right page per query field and question, and the time of every
    search in milliseconds."""
    from giu_cms_mcp.dev import DEV_CACHE_USER_ID
    from giu_cms_mcp.store.search import SearchIndex

    index = SearchIndex(engine, local_user=DEV_CACHE_USER_ID)
    user = str(DEV_CACHE_USER_ID)
    by_id = dict(enumerate(names, FIRST_CONTENT_ID))
    index.search(user, "warm up")
    ranks: dict[str, dict[str, int | None]] = {"query": {}, "ai_query": {}}
    times = []
    for field, found in ranks.items():
        for question in questions:
            for _ in range(repeat):
                started = time.perf_counter()
                results = index.search(user, question[field])
                times.append(1000 * (time.perf_counter() - started))
            hits = [(by_id.get(hit.content_id or 0), hit.page) for hit in results.hits]
            found[question["id"]] = first_right(hits, question["answers"])
    return ranks, times


def rows(
    questions: list[dict[str, Any]], ranks: dict[str, dict[str, int | None]]
) -> list[list[str]]:
    groups = [("all", questions)]
    for field in ("lang", "kind"):
        for value in dict.fromkeys(q[field] for q in questions):
            groups.append((value, [q for q in questions if q[field] == value]))
    return [
        [
            name,
            str(len(group)),
            *(
                " / ".join(
                    str(sum((found[q["id"]] or top + 1) <= top for q in group))
                    for top in TOPS
                )
                for found in ranks.values()
            ),
        ]
        for name, group in groups
    ]


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="search_quality.py", description=__doc__)
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    parser.add_argument("folder", type=Path)
    parser.add_argument("--repeat", type=int, default=5, help="searches per query")
    parser.add_argument("--each", action="store_true", help="also list every question")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    from benchmark.reading import quiet, scratch_database
    from benchmark.report import table
    from reading_fixtures import ReadingFixture
    from sqlalchemy import text

    from giu_cms_mcp.config import load_settings
    from giu_cms_mcp.store.db import create_engine
    from giu_cms_mcp.store.migrate import upgrade_to_head
    from giu_cms_mcp.store.volume import FileStore

    args = parse_args(sys.argv[1:] if argv is None else argv)
    quiet()
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    test_set = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    questions = test_set["questions"]
    found = pdfs_by_hash(args.folder)
    missing = [f for f in test_set["files"] if f["sha256_16"] not in found]
    if missing:
        for file in missing:
            print(f"Missing: {file['source']} ({file['name']})", file=sys.stderr)
        return 2
    files = [
        ReadingFixture(
            name=f"{file['name']}.pdf",
            kind="pdf",
            title=file["title"],
            ext="pdf",
            data=found[file["sha256_16"]],
            markers=(),
        )
        for file in test_set["files"]
    ]
    with scratch_database() as url, tempfile.TemporaryDirectory() as stored:
        engine = create_engine(load_settings({**os.environ, "DATABASE_URL": url}))
        try:
            upgrade_to_head(engine)
            asyncio.run(read_files(files, engine, FileStore(Path(stored))))
            with engine.connect() as connection:
                pages, size = connection.execute(
                    text(
                        "SELECT (SELECT count(*) FROM file_pages), sum(pg_relation_size("
                        "indexrelid)) FROM pg_index WHERE indrelid = 'file_pages'::regclass"
                    )
                ).one()
            names = [file["name"] for file in test_set["files"]]
            ranks, times = measure(questions, names, engine, args.repeat)
        finally:
            engine.dispose()
    header = ("Questions", "n", "Fixed query: top 1 / 3 / 10", "AI's first query")
    print(table(header, rows(questions, ranks)))
    print()
    cuts = statistics.quantiles(times, n=20, method="inclusive")
    print(f"- Pages: {pages}, indexes on file_pages: {int(size) / 1e6:.1f} MB")
    print(f"- Search, ms: p50 {cuts[9]:.0f}, p95 {cuts[18]:.0f}, max {max(times):.0f}")
    if args.each:
        print()
        for question in questions:
            places = [found[question["id"]] for found in ranks.values()]
            print(question["id"], question["kind"], *(p or "-" for p in places))
    return 0


if __name__ == "__main__":
    sys.exit(main())
