"""How long a course takes after a student opens it (T163): the numbers, before and
after, on a slow fake CMS.

    python tests/benchmark/course_loading.py one FOLDER
    python tests/benchmark/course_loading.py prepare; ... web; ... crowd
    python tests/benchmark/course_loading.py memory NAME

It works on older code too: copy it into that checkout. Everything needs
`DATABASE_URL` (its own database: the tables are emptied) and `FILE_STORE_DIR`, and a
running `mcp-giu worker` on both. `one` opens a course holding the files in FOLDER,
once per measurement, and asks questions made from the files' own words: a page's
rarest ones. `crowd` runs many students against `web`, the hosted server of
`load.py`. `memory` samples the container it runs in. Only numbers are printed: never
file names, text or queries. See docs/engineering/testing.md#course-loading.
"""

import argparse
import asyncio
import json
import os
import random
import re
import shutil
import statistics
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parents[1]
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

# As in production's logs: 11 files of 24.9 MB in 3 s, 6 of 11.8 MB in 2 s.
CMS_DELAY = 0.15
CMS_BYTES_PER_SECOND = 10e6
LOGIN_DELAY = 2.3
CHUNK_BYTES = 64 * 1024
LIMIT_SECONDS = 1200.0
QUESTIONS_PER_FILE = 4
GIVE_UP_SECONDS = 180
ASK_AGAIN_SECONDS = 2
ASKED_FILES = (0.0, 0.25, 0.5, 0.75, 1.0)
"""Where on the course page the files are whose text answers a first question."""
STORED_TODAY = 0.19
"""Part of a course's files that production has stored."""
WORD = re.compile(r"[a-z]{4,}")
HIT = re.compile(r"^(?:Slide|Page) (\d+) of .*`contentId: (\d+)`", re.MULTILINE)


def percentiles(values: Sequence[float]) -> dict[str, float | int]:
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "p50": round(statistics.median(ordered), 2),
        "p95": round(ordered[max(0, -(-95 * len(ordered) // 100) - 1)], 2),
        "max": round(ordered[-1], 2),
    }


@dataclass(frozen=True)
class Question:
    words: str
    content_id: int
    page: int


class Database:
    def __init__(self) -> None:
        from giu_cms_mcp.config import load_settings
        from giu_cms_mcp.store.db import create_engine
        from giu_cms_mcp.store.migrate import upgrade_to_head
        from giu_cms_mcp.store.volume import FileStore

        self.engine = create_engine(load_settings(os.environ))
        self.store = FileStore.from_environ(os.environ)
        upgrade_to_head(self.engine)

    def sql(self, statement: str, **values: Any) -> Any:
        from sqlalchemy import text

        with self.engine.begin() as connection:
            result = connection.execute(text(statement), values)
            return result.all() if result.returns_rows else None

    def progress(self) -> tuple[int, int, int]:
        """Files stored, files whose own text was read (or failed), jobs not finished."""
        ((stored, read, left),) = self.sql(
            "SELECT (SELECT count(*) FROM files WHERE original_path IS NOT NULL),"
            " (SELECT count(*) FROM jobs WHERE kind = 'extract'"
            " AND status IN ('done', 'failed')),"
            " (SELECT count(*) FROM jobs WHERE status IN ('queued', 'running'))"
        )
        return stored, read, left

    async def settled(self) -> None:
        while self.progress()[2]:
            await asyncio.sleep(0.2)

    async def empty(self) -> None:
        """Every file is unread again."""
        from sqlalchemy.exc import OperationalError

        self.sql("DELETE FROM jobs WHERE status = 'queued'")
        await self.settled()
        self.sql("TRUNCATE users CASCADE")
        files = "archive_entries, jobs, file_pages, files"
        try:
            self.sql(f"TRUNCATE {files} RESTART IDENTITY CASCADE")
        except OperationalError:  # a deadlock with the worker, which writes at times
            await asyncio.sleep(2)
            self.sql(f"TRUNCATE {files} RESTART IDENTITY CASCADE")
        self.store.root.mkdir(parents=True, exist_ok=True)
        for folder in self.store.root.iterdir():
            if folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)

    def pause_loading(self, paused: bool) -> None:
        try:
            from giu_cms_mcp.store.settings import COURSE_LOADING_PAUSED, write_flag
        except ImportError:
            return
        write_flag(self.engine, COURSE_LOADING_PAUSED, paused)


def file_headers(body: str | bytes) -> dict[str, str]:
    """As the CMS sends a file: a type that isn't HTML, and its length."""
    return {
        "Content-Type": "application/octet-stream",
        "Content-Length": str(len(body)),
    }


class Course:
    """One student and a course with the files of a folder."""

    def __init__(self, folder: Path, database: Database) -> None:
        from fake_cms import FAKE_PASSWORD, FakeCms, Page
        from file_reading import PDF_URL, PPTX_URL, ZIP_URL
        from reading_fixtures import ReadingFixture, place, serve_course

        from giu_cms_mcp.cms.nt_hash import md4
        from giu_cms_mcp.parsers.course_page import COURSE_PAGE_PATH

        self.database = database
        self.words: dict[tuple[str, int], list[str]] = {}
        fixtures = [
            ReadingFixture(
                name=path.name,
                kind=path.suffix[1:],
                title=re.sub(r"[^A-Za-z0-9]+", " ", path.stem),
                ext=path.suffix[1:].lower(),
                data=path.read_bytes(),
                markers=(),
            )
            for path in sorted(folder.rglob("*"))
            if path.is_file()
        ]
        self.items = place(fixtures, first_content_id=6001, folder=6001)
        self.titles = {i.content_id: i.fixture.title for i in self.items}
        self.cms = FakeCms(
            md4(FAKE_PASSWORD.encode("utf-16-le")),
            response_delay=CMS_DELAY,
            login_delay=LOGIN_DELAY,
        )
        half = len(self.items) // 2
        serve_course(self.cms, [self.items[:half], self.items[half:]])
        page = self.cms.pages[COURSE_PAGE_PATH]
        body = str(page.body)
        for url in (PDF_URL, ZIP_URL, PPTX_URL):
            body = body.replace(url, url.rsplit(".", 1)[0] + ".mp4")
        self.cms.pages[COURSE_PAGE_PATH] = Page(body=body, headers=page.headers)
        for item in self.items:
            self.cms.pages[item.url] = Page(
                body=item.fixture.data,
                headers=file_headers(item.fixture.data),
                read_delay=CHUNK_BYTES / CMS_BYTES_PER_SECOND,
            )

    def read_words(self) -> None:
        """Keep the words of every page. Called when each file's own text is read, so
        that no question is about text that only OCR finds minutes later."""
        rows = self.database.sql(
            "SELECT f.url, p.page_no, lower(p.text) FROM file_pages p"
            " JOIN files f ON f.id = p.file_id WHERE p.inner_path = ''"
            " ORDER BY f.url, p.page_no"
        )
        self.words = {(url, page): WORD.findall(body) for url, page, body in rows}

    def client(self) -> Any:
        """A client of a new server, with production's limits and nothing cached."""
        import inspect

        import tool_harness
        from mcp import Client

        from giu_cms_mcp.cms.rate_limiter import GlobalRateLimiter, RateLimiter
        from giu_cms_mcp.dev import DEV_CACHE_USER_ID
        from giu_cms_mcp.store.cache import UserCache
        from giu_cms_mcp.store.download import FileDownloader
        from giu_cms_mcp.store.reader import FileReader
        from giu_cms_mcp.store.search import SearchIndex
        from giu_cms_mcp.store.sync import SyncStateStore

        engine = self.database.engine
        options: dict[str, Any] = {}
        if "load_courses" in inspect.signature(tool_harness.dev_server).parameters:
            options["load_courses"] = True
        user = DEV_CACHE_USER_ID
        return Client(
            tool_harness.dev_server(
                self.cms,
                file_reader=FileReader(
                    FileDownloader(engine, self.database.store), engine
                ),
                cache=UserCache(engine, local_user=user),
                search_index=SearchIndex(engine, local_user=user),
                sync_state=SyncStateStore(engine, local_user=user),
                rate_limiter=RateLimiter(),
                global_limiter=GlobalRateLimiter(per_second=5),
                **options,
            )
        )

    def questions(self) -> list[Question]:
        """`QUESTIONS_PER_FILE` pages of every read file, each asked for by its five
        rarest words that aren't only in a picture (`read_words`)."""
        words = self.words
        common = Counter(word for found in words.values() for word in set(found))
        by_file: dict[str, list[Question]] = {}
        contents = {item.url: item.content_id for item in self.items}
        for (url, page), found in words.items():
            distinct = list(dict.fromkeys(found))
            path = url.removeprefix("https://cms.giu-uni.de")
            if len(distinct) < 12 or path not in contents:
                continue
            rare = sorted(distinct, key=lambda word: (common[word], word))[:5]
            by_file.setdefault(url, []).append(
                Question(
                    " ".join(w for w in distinct if w in rare), contents[path], page
                )
            )
        chosen: list[Question] = []
        for asked in by_file.values():
            step = max(1, len(asked) // QUESTIONS_PER_FILE)
            chosen += asked[::step][:QUESTIONS_PER_FILE]
        return chosen


async def call(client: Any, tool: str, **arguments: Any) -> tuple[float, str]:
    """Seconds and the reply's text."""
    started = time.monotonic()
    result = await client.call_tool(tool, arguments)
    seconds = time.monotonic() - started
    return seconds, "\n".join(getattr(part, "text", "") for part in result.content)


def loads_itself() -> bool:
    """Whether this checkout loads a course after it was opened."""
    import importlib.util

    return importlib.util.find_spec("giu_cms_mcp.loading") is not None


async def measure_open(course: Course) -> dict[str, Any]:
    """Seconds until each stage, from the start of `get_course`. Older code only
    loads inside `sync` calls, so there `sync` is called again and again."""
    from reading_fixtures import COURSE

    database, total = course.database, len(course.items)
    await database.empty()
    done: dict[str, float] = {}
    calls = 1
    async with course.client() as client:
        started = time.monotonic()
        reply, _ = await call(client, "get_course", **COURSE)
        next_call = time.monotonic() + (45 if loads_itself() else 0)
        syncing: asyncio.Task[Any] | None = None
        while "all_done" not in done:
            seconds = time.monotonic() - started
            stored, read, left = database.progress()
            if stored >= total:
                done.setdefault("downloaded", seconds)
            if read >= total:
                if "text_searchable" not in done:
                    done["text_searchable"] = seconds
                    course.read_words()
                if not left:
                    done["all_done"] = seconds
            waiting = syncing is not None and not syncing.done()
            if stored < total and not waiting and time.monotonic() >= next_call:
                calls += 1
                if loads_itself():
                    next_call += 45
                    syncing = asyncio.create_task(call(client, "list_courses"))
                else:
                    syncing = asyncio.create_task(
                        call(client, "sync", include_files=True, **COURSE)
                    )
            if seconds > LIMIT_SECONDS:
                break
            await asyncio.sleep(0.1)
        if syncing is not None:
            await syncing
    failed = database.sql("SELECT count(*) FROM files WHERE status = 'failed'")
    return {
        "files": total,
        "failed": failed[0][0],
        "calls": calls,
        "first_reply": round(reply, 2),
        **{name: round(seconds, 1) for name, seconds in done.items()},
    }


async def measure_question(
    course: Course, questions: Sequence[Question], *, named: bool
) -> dict[str, Any]:
    """Seconds and calls from opening until `search` shows a page of the right file.
    Older code is told to `sync`, so it does between searches. Gives up after
    `GIVE_UP_SECONDS`. With `named`, the question names the file."""
    from reading_fixtures import COURSE

    times, calls, first, answered = [], [], 0, 0
    for place in ASKED_FILES:
        item = course.items[round(place * (len(course.items) - 1))]
        asked = [q for q in questions if q.content_id == item.content_id]
        if not asked:
            continue
        words = asked[len(asked) // 2].words
        if named:
            words = f"{course.titles[item.content_id]} {words}"
        await course.database.empty()
        async with course.client() as client:
            await call(client, "get_course", **COURSE)
            started = time.monotonic()
            number = 0
            found = False
            while not found and time.monotonic() - started < GIVE_UP_SECONDS:
                if number:
                    await asyncio.sleep(ASK_AGAIN_SECONDS)
                number += 1
                _, reply = await call(
                    client, "search", query=words, course=COURSE["course"]
                )
                found = any(int(c) == item.content_id for _, c in HIT.findall(reply))
                if not found and not loads_itself():
                    await call(client, "sync", include_files=True, **COURSE)
            times.append(time.monotonic() - started)
            calls.append(number)
            first += found and number == 1
            answered += found
    return {
        **percentiles(times),
        "answered": answered,
        "searches": calls,
        "answered_by_first": first,
    }


async def measure_right_page(
    course: Course, questions: Sequence[Question], *, stored: float, wait: float
) -> dict[str, Any]:
    """The part of the questions with the right page in the first 1, 3 and 10 hits,
    `wait` seconds after opening the course with that part of its files read."""
    from reading_fixtures import COURSE

    await course.database.empty()
    async with course.client() as client:
        course.database.pause_loading(True)
        step = round(1 / stored) if stored else 0
        for item in course.items[::step] if step else []:
            await call(client, "read_file", contentId=item.content_id, **COURSE)
        await course.database.settled()
        course.database.pause_loading(False)
        await call(client, "get_course", **COURSE)
        await asyncio.sleep(wait)
        ranks = []
        for question in questions:
            _, reply = await call(
                client, "search", query=question.words, course=COURSE["course"]
            )
            hits = [(int(c), int(p)) for p, c in HIT.findall(reply)]
            wanted = (question.content_id, question.page)
            ranks.append(hits.index(wanted) + 1 if wanted in hits else 0)
    return {
        "questions": len(ranks),
        **{
            f"first_{n}": round(sum(0 < r <= n for r in ranks) / len(ranks), 2)
            for n in (1, 3, 10)
        },
    }


async def measure_own_calls(
    course: Course, questions: Sequence[Question]
) -> dict[str, Any]:
    """The student's own calls about one read file: idle, then while the course
    loads. On older code a `sync` was started before them."""
    from reading_fixtures import COURSE

    database = course.database
    about = {i.content_id: i for i in course.items if i.fixture.ext == "pdf"}
    question = next(q for q in questions if q.content_id in about)
    file = {**COURSE, "contentId": question.content_id}
    calls: list[tuple[str, dict[str, Any]]] = [
        ("search", {"query": question.words, "course": COURSE["course"]}),
        ("read_file", file),
        ("view_page", {**file, "pages": str(question.page)}),
    ]
    await database.empty()
    database.pause_loading(True)
    found: dict[str, Any] = {}
    async with course.client() as client:
        for tool, arguments in calls * 2:
            await call(client, tool, **arguments)
        await database.settled()

        async def rounds(going: Callable[[int], bool]) -> dict[str, Any]:
            times: dict[str, list[float]] = {tool: [] for tool, _ in calls}
            number = 0
            while going(number):
                number += 1
                for tool, arguments in calls:
                    times[tool].append((await call(client, tool, **arguments))[0])
                await asyncio.sleep(0.3)
            return {tool: percentiles(seconds) for tool, seconds in times.items()}

        found["idle"] = await rounds(lambda n: n < 15)
        database.pause_loading(False)
        if loads_itself():
            await call(client, "get_course", **COURSE)
        else:
            await call(client, "sync", include_files=True, **COURSE)
        total = len(course.items)
        found["loading"] = await rounds(
            lambda n: n < 60 and database.progress()[0] < total
        )
    return found


async def one(folder: Path) -> dict[str, Any]:
    database = Database()
    database.pause_loading(False)
    course = Course(folder, database)
    report: dict[str, Any] = {"loads_itself": loads_itself()}

    async def add(name: str, result: Awaitable[Any]) -> None:
        report[name] = await result
        print(json.dumps({name: report[name]}), flush=True)

    await add("open", measure_open(course))
    questions = course.questions()
    await add("question", measure_question(course, questions, named=False))
    await add("question_named", measure_question(course, questions, named=True))
    for name, stored in (("page_empty", 0.0), ("page_as_today", STORED_TODAY)):
        await add(name, measure_right_page(course, questions, stored=stored, wait=60))
    await add("page_all_read", measure_right_page(course, questions, stored=1, wait=1))
    await add("own_calls", measure_own_calls(course, questions))
    return report


# Many students ------------------------------------------------------------------


def config_path() -> Path:
    return Path(os.environ["FILE_STORE_DIR"]).parent / "crowd.json"


def prepare(args: argparse.Namespace) -> None:
    """Empty the database, add the students and write the scenario for `web`."""
    from benchmark import load
    from benchmark.load_scenario import Sizes

    database = Database()
    asyncio.run(database.empty())
    sizes = Sizes(
        students=args.students,
        courses=args.courses,
        files_per_course=args.files,
        reads=1,
        scanned_pages=3,
        long_pages=20,
    )
    guard = config_path().with_name("guard.txt")
    guard.touch()
    config_path().write_text(
        json.dumps(
            {
                "port": 8000,
                "sizes": asdict(sizes),
                "cms_delay": CMS_DELAY,
                "login_delay": LOGIN_DELAY,
                "guard_file": str(guard),
                "budget": "shared",
                "background_file": str(guard),
                "users": load.add_users(
                    database.engine, [load.WARMUP, *range(1, args.students + 1)]
                ),
            }
        ),
        encoding="utf-8",
    )


def web() -> int:
    """`load.py`'s hosted server, its files taking as long as a 1.2 MB one."""
    from dataclasses import replace

    from benchmark import load
    from benchmark.load_scenario import build_site

    from giu_cms_mcp.logs import configure_logging

    configure_logging("web")

    def slow(plan: Any) -> Any:
        site = build_site(plan)
        delay = 1.2e6 / CMS_BYTES_PER_SECOND / 2
        files = {
            item: replace(page, headers=file_headers(page.body), read_delay=delay)
            for item, page in site.files.items()
        }
        return replace(site, files=files)

    setattr(load, "build_site", slow)  # noqa: B010 - mypy: not exported
    return load.serve_web(config_path())


async def crowd() -> dict[str, Any]:
    """Everyone opens a course within two seconds, then asks four questions, each
    about a random file of it; a question the search can't answer reads the file."""
    from benchmark import load
    from benchmark.load_scenario import SEASON, Sizes, make_plan, read_call
    from mcp.client import Client
    from mcp.client.oauth import BearerAuth

    database = Database()
    config = json.loads(config_path().read_text(encoding="utf-8"))
    plan = make_plan(Sizes(**config["sizes"]))
    url = f"http://127.0.0.1:{config['port']}"
    record = load.Recorder()
    opened: list[float] = []
    searched: list[float] = []
    answered: list[float] = []
    found_at_once = 0
    connections = [0]
    files = plan.files
    before = await load.fetch_stats(url)
    started = time.monotonic()

    async def student(number: int) -> None:
        nonlocal found_at_once
        choose = random.Random(number)
        course = plan.courses[(number - 1) % len(plan.courses)]
        items = [item for item in plan.files if item.course == course]
        await asyncio.sleep(choose.uniform(0, 2))
        auth = BearerAuth(load.token_for(number))
        async with Client(f"{url}/mcp", auth=auth) as client:
            sent = time.monotonic()
            result = await client.call_tool(
                "get_course", {"course": course, "season": SEASON}
            )
            opened.append(time.monotonic() - sent)
            if result.is_error:
                record.errors["get_course"] += 1
            for _ in range(4):
                await asyncio.sleep(choose.uniform(8, 12))
                item = choose.choice(items)
                asked = time.monotonic()
                seconds, reply = await call(
                    client, "search", query=item.marker, course=course
                )
                searched.append(seconds)
                if any(int(c) == item.content_id for _, c in HIT.findall(reply)):
                    found_at_once += 1
                else:
                    await load.perform(client, number, read_call(item, "first"), record)
                answered.append(time.monotonic() - asked)

    async def watch() -> float:
        while True:
            ((count,),) = database.sql(
                "SELECT count(*) - 1 FROM pg_stat_activity"
                " WHERE datname = current_database()"
            )
            connections[0] = max(connections[0], count)
            seconds = time.monotonic() - started
            if database.progress()[0] >= len(files) or seconds > 420:
                return seconds
            await asyncio.sleep(0.5)

    watching = asyncio.create_task(watch())
    await asyncio.gather(*(student(s.number) for s in plan.students))
    ended = time.monotonic() - started
    at_end = database.progress()
    # Loading goes on for a while after the last call.
    await asyncio.sleep(40)
    later = database.progress()
    watching.cancel()
    after = await load.fetch_stats(url)
    slots = [t for t in after["slots"] if t not in set(before["slots"])]
    return {
        "loads_itself": loads_itself(),
        "students": len(plan.students),
        "files": len(files),
        "first_reply": percentiles(opened),
        "search": percentiles(searched),
        "answer": percentiles(answered),
        "answered_by_search": round(found_at_once / len(answered), 2),
        "errors": dict(record.errors),
        "still_processing": record.still_processing,
        "students_ended": round(ended, 1),
        "stored_then_and_40s_later": [at_end[0], later[0]],
        "read_then_and_40s_later": [at_end[1], later[1]],
        "db_connections": connections[0],
        "logins": after["logins"],
        "cms_requests": after["cms_requests"],
        "cms_most_in_a_second": load.most_in_one_second(slots),
        "refused_by_cap": after["cap_refused"],
        "refused_by_student_limit": after["user_refused"],
        "blocked_urls": after["allow_list_failures"],
    }


def memory(name: str) -> None:
    """Write this container's highest process memory (MiB, without the file cache) to
    `memory-NAME.txt` next to the file store, until stopped."""
    peak = 0
    while True:
        stats = Path("/sys/fs/cgroup/memory.stat").read_text(encoding="ascii")
        now = int(re.search(r"^anon (\d+)$", stats, re.MULTILINE)[1])  # type: ignore[index]
        if now > peak:
            peak = now
            config_path().with_name(f"memory-{name}.txt").write_text(
                str(peak // 2**20), encoding="ascii"
            )
        time.sleep(0.2)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("one").add_argument("folder", type=Path)
    crowded = commands.add_parser("prepare")
    crowded.add_argument("--students", type=int, default=50)
    crowded.add_argument("--courses", type=int, default=10)
    crowded.add_argument("--files", type=int, default=30)
    commands.add_parser("web")
    commands.add_parser("crowd")
    commands.add_parser("memory").add_argument("name")
    args = parser.parse_args()
    match args.command:
        case "one":
            print(json.dumps(asyncio.run(one(args.folder)), indent=1))
        case "prepare":
            prepare(args)
        case "web":
            return web()
        case "crowd":
            print(json.dumps(asyncio.run(crowd()), indent=1))
        case "memory":
            memory(args.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
