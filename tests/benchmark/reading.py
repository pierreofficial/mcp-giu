"""Reading benchmark (T083): tokens, calls, time and lossless coverage of `read_file`.

Fixture mode (the default) reads every synthetic fixture from page 1 to "End of
file" on an in-process dev server, in a scratch database on `DATABASE_URL` that it
drops afterwards:

    uv run python tests/benchmark/reading.py [--write] [--only lab_files.zip ...]

It exits 1 if any fixture's final line coverage is below 100%. `--write` puts the
tables in docs/engineering/reading-benchmark.md.

Server mode reads named files on a running server, cold then warm, and prints
numbers only:

    uv run --env-file .env python tests/benchmark/reading.py server --stdio \\
        --course 2617 --season 70 --content 101 102
    uv run python tests/benchmark/reading.py server --url https://HOST/mcp \\
        --course 2617 --season 70 --content 101 102

`--stdio` launches `mcp-giu stdio` and `mcp-giu worker` with this environment (the
developer's own account from `.env`). `--url` logs in through the browser; the
token stays in memory.
"""

import argparse
import asyncio
import contextlib
import io
import logging
import os
import sys
import tempfile
import warnings
from collections.abc import Iterator, Sequence
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="reading.py",
        description="Reading benchmark (T083). Default: fixture mode.",
    )
    parser.add_argument(
        "--no-tiktoken",
        action="store_true",
        help="count tokens as characters / 4 only",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="fixture mode: write the tables to docs/engineering/reading-benchmark.md",
    )
    parser.add_argument(
        "--only",
        nargs="+",
        default=[],
        metavar="NAME",
        help="fixture mode: only these fixtures, by file name (for example lecture_builds.pdf)",
    )
    modes = parser.add_subparsers(dest="mode")
    server = modes.add_parser("server", help="files on a running server")
    where = server.add_mutually_exclusive_group(required=True)
    where.add_argument(
        "--stdio",
        action="store_true",
        help="launch mcp-giu stdio and a worker with this environment",
    )
    where.add_argument("--url", help="a hosted server's MCP URL; logs in in a browser")
    server.add_argument(
        "--no-worker",
        action="store_true",
        help="with --stdio: a worker is already running",
    )
    server.add_argument("--course", type=int, required=True)
    server.add_argument("--season", type=int, required=True)
    server.add_argument(
        "--content",
        type=int,
        nargs="+",
        required=True,
        metavar="ID",
        help="the contentIds to read",
    )
    server.add_argument(
        "--label",
        nargs="+",
        default=[],
        help="names for the files in the output (default: file 1, file 2, ...)",
    )
    return parser.parse_args(argv)


def quiet() -> None:
    """No logs or warnings: they could name files."""
    logging.disable(logging.CRITICAL)
    warnings.filterwarnings("ignore")


@contextlib.contextmanager
def scratch_database() -> Iterator[str]:
    """A new empty database next to `DATABASE_URL`'s, dropped afterwards; yields
    its URL."""
    from sqlalchemy import create_engine, text

    from giu_cms_mcp.config import load_settings
    from giu_cms_mcp.store.db import sqlalchemy_url

    base = sqlalchemy_url(load_settings())
    name = f"giu_bench_{os.getpid()}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        try:
            yield base.set(database=name).render_as_string(hide_password=False)
        finally:
            with admin.connect() as connection:
                connection.execute(
                    text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
                )
    finally:
        admin.dispose()


def run_fixture_mode(args: argparse.Namespace) -> int:
    from benchmark.fixture_mode import run_fixtures
    from benchmark.measure import Tokenizer
    from benchmark.report import fixture_report, write_section
    from reading_fixtures import KINDS

    from giu_cms_mcp.config import load_settings
    from giu_cms_mcp.store.db import create_engine
    from giu_cms_mcp.store.migrate import upgrade_to_head
    from giu_cms_mcp.store.volume import FileStore

    tokenizer = Tokenizer(enabled=not args.no_tiktoken)
    with scratch_database() as url, tempfile.TemporaryDirectory() as files:
        engine = create_engine(load_settings({**os.environ, "DATABASE_URL": url}))
        try:
            upgrade_to_head(engine)
            results = asyncio.run(
                run_fixtures(engine, FileStore(Path(files)), tokenizer, only=args.only)
            )
        finally:
            engine.dispose()
    if not results:
        print("No fixture matched --only.", file=sys.stderr)
        return 2
    report = fixture_report(results, KINDS, tokenizer)
    print(report)
    if args.write:
        write_section(report)
        print("\nWrote docs/engineering/reading-benchmark.md.")
    lossy = [r.fixture.name for r in results if r.final.lines_found < r.final.lines]
    failed = [r.fixture.name for r in results if r.read.error]
    if lossy or failed:
        print(
            f"\nFAIL: coverage below 100% in {', '.join(lossy) or 'none'}; "
            f"read errors in {', '.join(failed) or 'none'}.",
            file=sys.stderr,
        )
        return 1
    return 0


def run_server_mode(args: argparse.Namespace) -> int:
    from benchmark.measure import Tokenizer
    from benchmark.server import hosted_server, measure, server_report, stdio_server

    tokenizer = Tokenizer(enabled=not args.no_tiktoken)

    async def run() -> str:
        connection = (
            hosted_server(args.url)
            if args.url
            else stdio_server(start_worker=not args.no_worker)
        )
        async with connection as client:
            reads = await measure(
                client, args.course, args.season, args.content, args.label, tokenizer
            )
        return server_report(reads)

    print(asyncio.run(run()))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    quiet()
    if isinstance(sys.stdout, io.TextIOWrapper):
        # The tables have "÷" and "–", which a Windows console's code page lacks.
        sys.stdout.reconfigure(encoding="utf-8")
    if args.mode == "server":
        return run_server_mode(args)
    return run_fixture_mode(args)


if __name__ == "__main__":
    # The guard matters: worker extraction starts processes that import this file.
    sys.exit(main())
