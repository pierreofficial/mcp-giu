"""The page images `read_file` attaches (T145, T147), against the Postgres named by
DATABASE_URL. Except in the tests that run `LectureImages`, the pages' levels and images
are written directly, as `worker.visuals` leaves them."""

import asyncio
import base64
import json
import re
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path

import pytest
from fake_cms import FakeCms
from file_reading import (
    COURSE,
    PDF_URL,
    PPTX_URL,
    ZIP_URL,
    FakeClock,
    forget_seen_files,
    reader,
    run_remaining_jobs,
    serve,
)
from generated_files import (
    FakePage,
    FakeSlide,
    make_pdf,
    make_pptx,
    make_zip,
    plain_image,
    text_image_file,
)
from mcp.client import Client
from mcp.types import CallToolResult, ImageContent, TextContent
from sqlalchemy import Engine, func, select, text, update
from tool_harness import call, dev_server
from tool_harness import text as result_text

from giu_cms_mcp.store.files import file_pages, files
from giu_cms_mcp.store.first_images import FIRST_IMAGES
from giu_cms_mcp.store.reader import (
    IMAGE_WAIT_SECONDS,
    NO_PROGRESS_SECONDS,
    POLL_SECONDS,
)
from giu_cms_mcp.store.settings import LECTURE_IMAGES_PAUSED, write_flag
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.tools import files as file_tools
from giu_cms_mcp.tools.compact import CHARS_PER_TOKEN, TOKEN_BUDGET
from giu_cms_mcp.tools.files import LARGE_DECK_BYTES, MAX_ATTACHED_IMAGES
from giu_cms_mcp.worker.visuals import FirstImages, LectureImages

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

IMAGE = plain_image().tobytes("png")
# What `read_file` published before T145.
OLD_OUTPUT_SCHEMA = {
    "properties": {"result": {"title": "Result", "type": "string"}},
    "required": ["result"],
    "title": "read_fileOutput",
    "type": "object",
}
NOT_ATTACHED = "**image not attached**. Part of the lecture: use"


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE archive_entries, jobs, file_pages, files, file_access "
                "RESTART IDENTITY"
            )
        )
    yield migrated_engine


@pytest.fixture
def store(tmp_path: Path) -> FileStore:
    return FileStore(tmp_path / "files")


def read(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    content_id: int = 5001,
    clock: FakeClock | None = None,
    app: str | None = None,
    **arguments: object,
) -> CallToolResult:
    clock = clock or FakeClock(engine, store)
    server = dev_server(
        fake_cms, file_reader=reader(engine, store, clock), client_name=app
    )
    result = call(server, "read_file", contentId=content_id, **COURSE, **arguments)
    assert not result.is_error, result_text(result)
    return result


class WorkerClock(FakeClock):
    """A `FakeClock` whose worker also makes lecture images when it has no job."""

    def __init__(self, engine: Engine, store: FileStore) -> None:
        super().__init__(engine, store)
        self.images = LectureImages(engine, store)

    async def sleep(self, seconds: float) -> None:
        await super().sleep(seconds)
        await asyncio.to_thread(self.images.run_next)


def parts(result: CallToolResult) -> list[str | bytes]:
    """The texts and the images, in the order the app gets them."""
    shown: list[str | bytes] = []
    for part in result.content:
        if isinstance(part, ImageContent):
            assert part.mime_type in ("image/png", "image/jpeg")
            shown.append(base64.b64decode(part.data))
        else:
            assert isinstance(part, TextContent)
            shown.append(part.text)
    return shown


def read_with_old_definition(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> CallToolResult:
    """`read`, by an app that still holds the definition from before T145. The SDK's
    client raises when a result doesn't fit the output schema it holds."""
    server = dev_server(
        fake_cms, file_reader=reader(engine, store, FakeClock(engine, store))
    )

    async def run() -> CallToolResult:
        async with Client(server) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert tools["read_file"].output_schema is None
            client.session._tool_output_schemas["read_file"] = OLD_OUTPUT_SCHEMA
            return await client.call_tool("read_file", {"contentId": 5001, **COURSE})

    return asyncio.run(run())


def view(page: int, content_id: int = 5001, inner: str = "") -> str:
    inner_path = f", inner_path={json.dumps(inner)}" if inner else ""
    return (
        f"view_page(course=2617, season=70, contentId={content_id}{inner_path}, "
        f"page={page})"
    )


def looked_at(
    engine: Engine,
    store: FileStore,
    levels: Mapping[int, str],
    drawn: Mapping[int, bytes] | None = None,
    inner: str = "",
    queued: Collection[int] = (),
) -> None:
    """The only stored file's pages after the worker looked at them: `none` unless in
    `levels`, with an image for those in `drawn` (by default the important ones). Those
    in `queued` are still to be drawn; the other important ones failed."""
    if drawn is None:
        drawn = {page: IMAGE for page, level in levels.items() if level == "important"}
    with engine.begin() as connection:
        one = file_pages.c.inner_path == inner
        connection.execute(update(file_pages).where(one).values(visual="none"))
        for page, level in levels.items():
            path = None
            if page in drawn:
                path = f"pages/1/{page}.png"
                store.write(path, drawn[page])
            connection.execute(
                update(file_pages)
                .where(one, file_pages.c.page_no == page)
                .values(visual=level, image_path=path, visual_queued=page in queued)
            )


def test_a_page_the_worker_chose_comes_with_its_image_on_the_next_read(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    lecture = [
        FakePage("Fake intro"),
        FakePage("Fake figure", figure=1),
        FakePage("Fake end"),
    ]
    serve(fake_cms, {PDF_URL: make_pdf(lecture)})

    early = parts(read(fake_cms, engine, store))
    # The picture's text is read (OCR) before the page is looked at.
    run_remaining_jobs(engine, store)
    worker = LectureImages(engine, store)
    while worker.run_next():
        pass
    worker.close()
    later = parts(read(fake_cms, engine, store))

    # No worker looked at the pages in time: the text says what it can't show yet.
    [text] = early
    assert isinstance(text, str)
    assert "### Page 2\n\nFake figure\n\n### Page 3\n\nFake end\n\n" in text
    assert (
        f"_Page 2: may hold a drawing or picture. Use `{view(2)}` to see it._" in text
    )
    assert "_Pages 1, 3: not checked for drawings yet; reading this part again" in text
    before, image, after = later
    assert isinstance(before, str)
    assert before.endswith("### Page 2\n\nFake figure\n\n_Image 1 of 1: page 2_")
    assert image == store.read("pages/1/2.png")
    assert after == (
        "### Page 3\n\nFake end\n\n"
        "---\nRead pages 1\N{EN DASH}3 of 3. End of file: all 3 pages read."
    )


def fake_lecture(pages: int) -> bytes:
    return make_pdf([FakePage(f"Fake topic {n * 7}") for n in range(1, pages + 1)])


RANGE = re.compile(r'pages="(\d+-\d+)"\)`$')


def read_to_the_end(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> list[list[str | bytes]]:
    """The parts a reader following the footers' calls gets."""
    replies: list[list[str | bytes]] = []
    pages: str | None = None
    while True:
        shown = parts(read(fake_cms, engine, store, pages=pages))
        replies.append(shown)
        assert len(replies) < 50, "the next calls never reach the end"
        found = RANGE.search(str(shown[-1]))
        if found is None:
            return replies
        pages = found[1]


def pages_in(replies: list[list[str | bytes]]) -> list[int]:
    """The pages the replies hold, in order."""
    texts = [part for reply in replies for part in reply if isinstance(part, str)]
    return [
        int(n) for t in texts for n in re.findall(r"^### Page (\d+)$", t, re.MULTILINE)
    ]


def images_in(replies: list[list[str | bytes]]) -> list[list[bytes]]:
    return [[part for part in reply if isinstance(part, bytes)] for reply in replies]


def test_reading_to_the_end_gives_every_image_and_every_page_once(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(24)})
    read(fake_cms, engine, store)
    # Pages 1 to 20 are important, and page 3 couldn't be drawn.
    levels = {**dict.fromkeys(range(1, 21), "important"), 22: "maybe"}
    drawn = {n: IMAGE + bytes([n]) for n in range(1, 21) if n != 3}
    looked_at(engine, store, levels, drawn)

    replies = read_to_the_end(fake_cms, engine, store)

    assert pages_in(replies) == list(range(1, 25))
    # Page 3 takes no place, so the first part has a page more.
    images = list(drawn.values())
    assert images_in(replies) == [images[:8], images[8:16], images[16:]]
    first, second, last = (str(reply[-1]) for reply in replies)
    assert "tokens: about 3 calls to read it all._" in str(replies[0][0])
    assert f"_Page 3: {NOT_ATTACHED} `{view(3)}` to see it._" in first
    assert (
        "Read pages 1\N{EN DASH}9 of 24 (37%). Not the end of the file. "
        "11 more pages with important images still to come. Next: `read_file("
    ) in first
    assert "3 more pages with important images still to come. Next:" in second
    assert f"_Page 22: may hold a drawing or picture. Use `{view(22)}`" in last
    assert last.endswith("End of file: all 24 pages read.")


def test_a_part_ends_before_the_image_that_would_make_it_too_large(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(file_tools, "MAX_ATTACHED_BYTES", len(IMAGE) * 2 + 10)
    serve(fake_cms, {PDF_URL: fake_lecture(6)})
    read(fake_cms, engine, store)
    looked_at(engine, store, dict.fromkeys([1, 3, 5], "important"))

    replies = read_to_the_end(fake_cms, engine, store)

    assert images_in(replies) == [[IMAGE, IMAGE], [IMAGE]]
    assert pages_in(replies[:1]) == [1, 2, 3, 4]
    assert pages_in(replies[1:]) == [5, 6]
    assert "1 more page with an important image still to come." in str(replies[0][-1])


def test_a_range_ends_at_the_image_limit_and_continues_to_its_end(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(14)})
    read(fake_cms, engine, store)
    looked_at(engine, store, dict.fromkeys(range(1, 15), "important"))

    first = parts(read(fake_cms, engine, store, pages="3-12"))
    rest = parts(read(fake_cms, engine, store, pages="11-12"))

    assert pages_in([first]) == list(range(3, 11))
    assert str(first[-1]).endswith('pages="11-12")`')
    assert pages_in([rest]) == [11, 12]
    assert (
        "2 more pages with important images still to come. "
        "Pages 13\N{EN DASH}14 not read yet: `read_file("
    ) in str(rest[-1])


def test_switched_off_a_part_ends_only_at_the_text_limit(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(20)})
    read(fake_cms, engine, store)
    levels = dict.fromkeys(range(1, 21), "important")
    looked_at(engine, store, levels, queued=range(10, 21))
    write_flag(engine, LECTURE_IMAGES_PAUSED, True)
    clock = FakeClock(engine, store)

    try:
        [whole] = parts(read(fake_cms, engine, store, clock=clock))
        cut = parts(read(fake_cms, engine, store, pages="1-19"))
    finally:
        write_flag(engine, LECTURE_IMAGES_PAUSED, False)

    assert str(whole).endswith("End of file: all 20 pages read.")
    assert "(95%). Not the end of the file. Page 20 not read yet:" in str(cut[-1])
    assert clock.waits == []


def test_a_read_waits_for_the_images_the_worker_is_about_to_make(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    lecture = [FakePage("Fake intro"), FakePage("Fake figure", figure=1)]
    serve(fake_cms, {PDF_URL: make_pdf(lecture)})
    read(fake_cms, engine, store)
    run_remaining_jobs(engine, store)
    clock = WorkerClock(engine, store)

    try:
        first = parts(read(fake_cms, engine, store, clock=clock))
    finally:
        clock.images.close()

    with engine.connect() as connection:
        path = connection.scalar(
            select(file_pages.c.image_path).where(file_pages.c.page_no == 2)
        )
    assert path is not None
    assert store.read(path) in first


def test_a_read_waits_a_limited_time_and_only_for_the_file_the_worker_does_next(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(2)})
    read(fake_cms, engine, store)
    looked_at(engine, store, {2: "important"}, {}, queued=[2])

    def waits() -> list[float]:
        clock = FakeClock(engine, store, worker=False)
        [text] = parts(read(fake_cms, engine, store, clock=clock))
        assert f"_Page 2: {NOT_ATTACHED} `{view(2)}` to see it._" in str(text)
        return clock.waits

    def add_job(kind: str, url: str) -> None:
        with engine.begin() as connection:
            connection.execute(text("TRUNCATE jobs"))
            connection.execute(
                text(
                    "INSERT INTO jobs (kind, priority, file_id, payload)"
                    " SELECT :kind, 0, id, '{}' FROM files WHERE url LIKE :url"
                ),
                {"kind": kind, "url": f"%{url}"},
            )

    limit = [POLL_SECONDS] * int(IMAGE_WAIT_SECONDS / POLL_SECONDS)
    assert waits() == limit

    # The file is ready just before its own `extract` job ends.
    add_job("extract", PDF_URL)
    assert waits() == limit
    add_job("ocr", PDF_URL)
    assert waits() == []
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO files (url, ext, size_bytes, sha256, status,"
                " original_path, source, extraction_version)"
                " VALUES ('new', 'pdf', 1, 'new', 'queued', 'new', 'cms', 0)"
            )
        )
    add_job("extract", "new")
    assert waits() == []

    # A newer file is looked at first, unless the worker has started on this one.
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE jobs"))
        connection.execute(
            update(file_pages).values(visual=None, visual_queued=False, has_images=True)
        )
        connection.execute(
            text(
                "INSERT INTO files (url, ext, size_bytes, sha256, status,"
                " original_path, source, extraction_version)"
                " VALUES ('fake', 'pdf', 1, 'fake', 'ready', 'fake', 'cms', 1)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO file_pages (file_id, inner_path, page_no, text, ocr,"
                " has_images) SELECT max(id), '', 1, 'Fake', false, false FROM files"
            )
        )
    clock = FakeClock(engine, store, worker=False)
    read(fake_cms, engine, store, clock=clock)
    assert clock.waits == []

    with engine.begin() as connection:
        connection.execute(
            update(files).where(files.c.id == 1).values(visual_attempts=1)
        )
    clock = FakeClock(engine, store, worker=False)
    read(fake_cms, engine, store, clock=clock)
    assert clock.waits != []

    # Nor is there a wait for the newest file while the worker is on an older one.
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM files WHERE id > 1"))
        connection.execute(update(files).values(visual_attempts=0))
        connection.execute(
            text(
                "INSERT INTO files (id, url, ext, size_bytes, sha256, status,"
                " original_path, source, extraction_version, visual_attempts)"
                " VALUES (0, 'old', 'pdf', 1, 'old', 'ready', 'old', 'cms', 1, 1)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO file_pages (file_id, inner_path, page_no, text, ocr,"
                " has_images) VALUES (0, '', 1, 'Fake', false, false)"
            )
        )
    clock = FakeClock(engine, store, worker=False)
    read(fake_cms, engine, store, clock=clock)
    assert clock.waits == []


def test_a_scan_s_images_come_before_its_text(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    scan = [FakePage(f"Fake scan {n}", scanned=True) for n in range(1, 11)]
    serve(fake_cms, {PDF_URL: make_pdf(scan)})
    clock = FakeClock(engine, store, ocr=False)
    read(fake_cms, engine, store, clock=clock)
    looked_at(engine, store, dict.fromkeys(range(1, 11), "important"))

    shown = parts(read(fake_cms, engine, store, clock=clock))
    [chatgpt] = parts(read(fake_cms, engine, store, app="ChatGPT", clock=clock))

    assert shown.count(IMAGE) == MAX_ATTACHED_IMAGES
    running = "_Pages 1\N{EN DASH}10: OCR still running"
    assert running in str(shown[0])
    assert str(shown[0]).endswith("_Image 1 of 8: page 1_")
    assert "_Image 8 of 8: page 8_" in str(shown[-3])
    rest = view(9).replace("page=9", 'pages="9-10"')
    assert f"_Pages 9, 10: {NOT_ATTACHED} `{rest}` to see them._" in str(shown[-1])
    assert running in str(chatgpt)
    assert 'pages="1-10")` to see them._' in str(chatgpt)


class FirstImagesClock(FakeClock):
    """A `FakeClock` whose worker makes a new file's first images and never reaches its
    OCR, as when the OCR takes longer than a read may wait."""

    def __init__(self, engine: Engine, store: FileStore) -> None:
        super().__init__(engine, store, ocr=False)
        self.images = FirstImages(engine, store)

    async def sleep(self, seconds: float) -> None:
        await super().sleep(seconds)
        await asyncio.to_thread(self.images.run_next)


@pytest.mark.parametrize(
    ("app", "images"), [("Claude", 2), ("ChatGPT", 0), ("Google", 0)]
)
def test_the_first_read_of_a_file_still_in_ocr_waits_for_what_the_app_can_use(
    fake_cms: FakeCms, engine: Engine, store: FileStore, app: str, images: int
) -> None:
    lecture = [
        FakePage("Fake intro"),
        FakePage("Fake figure", figure=1),
        FakePage("Fake plot", figure=2),
        FakePage("Fake scan", scanned=True),
    ]
    serve(fake_cms, {PDF_URL: make_pdf(lecture)})
    clock = FirstImagesClock(engine, store)

    try:
        shown = parts(read(fake_cms, engine, store, app=app, clock=clock))
    finally:
        clock.images.close()

    words = "".join(part for part in shown if isinstance(part, str))
    assert "OCR still running" in words
    assert sum(isinstance(part, bytes) for part in shown) == images
    with engine.connect() as connection:
        looked = connection.execute(
            select(func.count(file_pages.c.visual))
        ).scalar_one()
        last_drawn = connection.execute(
            select(file_pages.c.image_path).where(file_pages.c.page_no == 3)
        ).scalar_one()
    if app == "Claude":
        assert "Image 1 of " in words and "image not attached" not in words
    elif app == "ChatGPT":
        # The numbers are enough for the call: it doesn't wait for the drawing.
        assert looked == 4 and last_drawn is None
        assert re.search(r'view_page\([^)]*pages="2-3', words)
    else:
        assert looked == 0


def test_a_later_part_of_a_file_in_ocr_does_not_wait_once_the_first_images_are_made(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    lecture = [FakePage(f"Fake page {n}", figure=n) for n in range(1, 11)]
    serve(
        fake_cms, {PDF_URL: make_pdf([*lecture, FakePage("Fake scan", scanned=True)])}
    )
    read(fake_cms, engine, store, clock=FakeClock(engine, store, ocr=False))
    pages = range(1, 11)
    drawn = {n: IMAGE for n in pages if n <= FIRST_IMAGES}
    levels = dict.fromkeys(pages, "important")
    looked_at(engine, store, levels, drawn, queued=[9, 10])
    clock = FakeClock(engine, store, worker=False)

    [later] = parts(read(fake_cms, engine, store, pages="9-10", clock=clock))

    assert clock.waits == []
    assert f"_Pages 9, 10: {NOT_ATTACHED}" in str(later)


def test_a_wait_that_was_no_use_is_not_repeated_until_the_worker_does_something(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("Fake figure", figure=1)] * 3)})
    read(fake_cms, engine, store)
    run_remaining_jobs(engine, store)
    clock = FakeClock(engine, store, worker=False)
    server = dev_server(fake_cms, file_reader=reader(engine, store, clock))

    def waited() -> float:
        before = clock.now
        result = call(server, "read_file", contentId=5001, **COURSE)
        assert not result.is_error, result_text(result)
        return clock.now - before

    def attempts(count: int) -> None:
        with engine.begin() as connection:
            connection.execute(update(files).values(visual_attempts=count))

    assert waited() == IMAGE_WAIT_SECONDS
    assert waited() == 0
    # It starts on the file, which may take longer than one read waits.
    attempts(1)
    assert waited() == IMAGE_WAIT_SECONDS
    assert waited() == IMAGE_WAIT_SECONDS
    # It has looked at the pages, then stops again.
    looked_at(engine, store, {2: "important"}, {}, queued=[2])
    attempts(0)
    assert waited() == IMAGE_WAIT_SECONDS
    assert waited() == 0
    clock.now += NO_PROGRESS_SECONDS
    assert waited() == IMAGE_WAIT_SECONDS


def test_a_scan_read_again_in_the_background_is_shown_like_a_finished_one(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    scan = [FakePage(f"Fake scan {n}", scanned=True) for n in (1, 2)]
    serve(fake_cms, {PDF_URL: make_pdf(scan)})
    read(fake_cms, engine, store)
    run_remaining_jobs(engine, store)
    looked_at(engine, store, {1: "important"})
    page = {"inner_path": "", "page_no": 1, "renew": True}
    with engine.begin() as connection:
        unchecked = update(file_pages).where(file_pages.c.page_no == 2)
        connection.execute(unchecked.values(visual=None))
        connection.execute(text("UPDATE jobs SET run_after = now() - interval '1 day'"))
        connection.execute(
            text(
                "INSERT INTO jobs (kind, priority, file_id, payload)"
                " SELECT 'ocr', 9, id, CAST(:payload AS jsonb) FROM files"
            ),
            {"payload": json.dumps({"pages": [page], "images": []})},
        )
    clock = FakeClock(engine, store, worker=False)

    shown = parts(read(fake_cms, engine, store, clock=clock))

    assert shown.count(IMAGE) == 1
    assert "Fake scan 1" in str(shown[0])
    assert "OCR still running" not in "".join(map(str, shown))
    assert clock.waits == []


def test_only_a_part_with_a_picture_or_drawing_waits_for_the_look_at_its_pages(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    lecture = [
        FakePage("Fake intro"),
        FakePage("Fake text"),
        FakePage("Fake figure", figure=1),
    ]
    serve(fake_cms, {PDF_URL: make_pdf(lecture)})
    read(fake_cms, engine, store)
    run_remaining_jobs(engine, store)

    def waits(pages: str) -> bool:
        clock = FakeClock(engine, store, worker=False)
        read(fake_cms, engine, store, pages=pages, clock=clock)
        return bool(clock.waits)

    assert not waits("1-2")
    assert waits("1-3")


def test_a_large_deck_answers_before_the_worker_has_converted_it(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    slide = FakeSlide(title="Fake slide", image=True)
    serve(fake_cms, {PPTX_URL: make_pptx([slide])})
    read(fake_cms, engine, store, 4990)

    def waits(size: int) -> list[float]:
        with engine.begin() as connection:
            connection.execute(update(files).values(size_bytes=size))
        clock = FakeClock(engine, store, worker=False)
        read(fake_cms, engine, store, 4990, clock=clock)
        return clock.waits

    assert waits(LARGE_DECK_BYTES - 1) != []
    assert waits(LARGE_DECK_BYTES) == []
    # Once it is converted, its images follow soon.
    looked_at(engine, store, {1: "important"}, {}, queued=[1])
    assert waits(LARGE_DECK_BYTES) != []


@pytest.mark.parametrize("app", ["ChatGPT", " chatgpt "])
def test_an_app_that_drops_attached_images_gets_one_call_that_shows_them(
    fake_cms: FakeCms, engine: Engine, store: FileStore, app: str
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(6)})
    read(fake_cms, engine, store)
    looked_at(engine, store, {2: "important", 4: "important", 5: "maybe"})

    result = read(fake_cms, engine, store, app=app)
    server = dev_server(
        fake_cms,
        file_reader=reader(engine, store, FakeClock(engine, store)),
        client_name=app,
    )
    shown = call(server, "view_page", contentId=5001, pages="2, 4", **COURSE)

    [text] = parts(result)
    assert result.structured_content == {"result": text}
    show = view(2).replace("page=2", 'pages="2, 4"')
    assert "_Pages 2, 4: **important drawings**, part of the lecture" in str(text)
    assert f"Before you explain this part, use `{show}` to see them._" in str(text)
    assert f"_Page 5: may hold a drawing or picture. Use `{view(5)}`" in str(text)
    assert parts(shown).count(IMAGE) == 2


def test_an_app_that_shows_no_images_is_told_which_pages_the_student_must_open(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(20)})
    read(fake_cms, engine, store)
    looked_at(engine, store, dict.fromkeys(range(2, 14), "important") | {15: "maybe"})
    clock = FakeClock(engine, store)

    [text] = parts(read(fake_cms, engine, store, app="Google", clock=clock))

    # A part isn't shortened for images that aren't in it.
    assert str(text).endswith("End of file: all 20 pages read.")
    assert (
        "_Pages 2\N{EN DASH}13: **important drawings you can't see**: this app doesn't"
        " show you page images from this server. Tell the student which pages to open"
        in str(text)
    )
    assert "_Page 15: may hold a drawing or picture you can't see." in str(text)
    assert "view_page" not in str(text)
    assert clock.waits == []


def test_an_app_not_known_gets_what_claude_gets(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(3)})
    read(fake_cms, engine, store)
    looked_at(engine, store, {2: "important"})

    unknown, claude, other = (
        parts(read(fake_cms, engine, store, app=app))
        for app in (None, "Claude", "Google Chat Fake")
    )

    assert unknown == claude == other
    assert unknown.count(IMAGE) == 1


def test_a_questions_slide_with_names_takes_no_image_place_and_a_quiz_keeps_it(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pages = [
        FakePage("Fake Course\nDr. Fake Name"),
        FakePage("Questions?\nWhich gate is this?"),
        FakePage("Questions?\nDr. Fake Name\nEng. Other Name"),
    ]
    serve(fake_cms, {PDF_URL: make_pdf(pages)})
    read(fake_cms, engine, store)
    looked_at(engine, store, {2: "important", 3: "important"})

    before, image, after = parts(read(fake_cms, engine, store))

    assert str(before).endswith("_Image 1 of 1: page 2_")
    assert image == IMAGE
    assert f"_Page 3: may hold a drawing or picture. Use `{view(3)}`" in str(after)


def test_a_closing_slide_is_listed_and_takes_no_image_place(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pages = [
        FakePage("Fake topic"),
        FakePage("Thank you!\nDr. Fake Name\nfake@example.com"),
    ]
    serve(fake_cms, {PDF_URL: make_pdf(pages)})
    read(fake_cms, engine, store)
    looked_at(engine, store, dict.fromkeys([1, 2], "important"))

    _, image, after = parts(read(fake_cms, engine, store))

    assert image == IMAGE
    assert f"_Page 2: may hold a drawing or picture. Use `{view(2)}`" in str(after)


def test_an_image_that_is_missing_or_too_large_is_listed(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(file_tools, "MAX_ATTACHED_BYTES", len(IMAGE) + 10)
    serve(fake_cms, {PDF_URL: fake_lecture(4)})
    read(fake_cms, engine, store)
    levels = dict.fromkeys([1, 2, 3], "important")
    looked_at(engine, store, levels, {1: IMAGE, 2: IMAGE + bytes(20), 3: IMAGE})
    store.delete("pages/1/1.png")

    before, image, after = parts(read(fake_cms, engine, store))

    assert str(before).endswith("_Image 1 of 1: page 3_")
    assert image == IMAGE
    call = view(1).replace("page=1", 'pages="1-2"')
    assert f"_Pages 1, 2: {NOT_ATTACHED} `{call}` to see them._" in str(after)


def test_switched_off_no_image_is_attached_and_pages_say_what_they_have(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pages = [FakePage("Fake lecture one"), FakePage("Diagram below", image=True)]
    serve(fake_cms, {PDF_URL: make_pdf(pages)})
    read(fake_cms, engine, store)
    looked_at(engine, store, {1: "important", 2: "important"})
    write_flag(engine, LECTURE_IMAGES_PAUSED, True)

    [off] = parts(read(fake_cms, engine, store))
    write_flag(engine, LECTURE_IMAGES_PAUSED, False)
    on = parts(read(fake_cms, engine, store))

    assert str(off).endswith(
        "### Page 1\n\nFake lecture one\n\n### Page 2\n\nDiagram below\n\n"
        f"_(this page has images or drawings: use `{view(2)}` to see them)_\n\n"
        "---\nRead pages 1\N{EN DASH}2 of 2. End of file: all 2 pages read."
    )
    assert on.count(IMAGE) == 2


@pytest.mark.parametrize("paused", [False, True], ids=["no images", "images paused"])
def test_an_app_with_the_old_definition_can_read_a_reply_without_images(
    fake_cms: FakeCms, engine: Engine, store: FileStore, paused: bool
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(2)})
    read(fake_cms, engine, store)
    looked_at(engine, store, {2: "important"} if paused else {})
    write_flag(engine, LECTURE_IMAGES_PAUSED, paused)

    try:
        result = read_with_old_definition(fake_cms, engine, store)
    finally:
        write_flag(engine, LECTURE_IMAGES_PAUSED, False)

    [text] = parts(result)
    assert "### Page 2\n\nFake topic 14\n\n" in str(text)
    assert result.structured_content == {"result": text}


def test_a_reply_with_images_has_no_structured_content(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(2)})
    read(fake_cms, engine, store)
    looked_at(engine, store, {2: "important"})

    result = read(fake_cms, engine, store)

    assert IMAGE in parts(result)
    assert "structured_content" not in result.model_fields_set


def test_one_page_read_alone_has_its_image(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(3)})
    read(fake_cms, engine, store)
    looked_at(engine, store, {1: "important", 2: "important"})

    before, image, after = parts(read(fake_cms, engine, store, pages=2))

    assert str(before).endswith("### Page 2\n\nFake topic 14\n\n_Image 1 of 1: page 2_")
    assert image == IMAGE
    assert NOT_ATTACHED not in str(after)


def test_diagrams_under_one_title_are_each_attached_or_named(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    diagrams = [
        FakePage("Fake title", figure=n, picture="FAKE LABEL") for n in (1, 2, 3)
    ]
    steps = [FakePage("Fake list\nOne"), FakePage("Fake list\nOne\nTwo")]
    serve(fake_cms, {PDF_URL: make_pdf([*diagrams, *steps])})
    all_three = view(1).replace("page=1", 'pages="1-3"')

    def by_app(clock: FakeClock) -> list[list[str | bytes]]:
        """What Claude, ChatGPT and Gemini get."""
        replies = [
            parts(read(fake_cms, engine, store, app=app, clock=clock))
            for app in ("Claude", "ChatGPT", "Google")
        ]
        for reply in replies:
            text = "\n".join(part for part in reply if isinstance(part, str))
            assert re.findall(r"^### (.+)$", text, re.MULTILINE) == [
                "Page 1",
                "Page 2",
                "Page 3",
                "Pages 4\N{EN DASH}5 (build steps, fullest shown)",
            ]
        return replies

    # Before OCR and before the worker looked at the pages.
    [claude], [chatgpt], [gemini] = by_app(FakeClock(engine, store, ocr=False))
    assert f"`{all_three}`" in str(claude)
    assert f"`{all_three}`" in str(chatgpt)
    assert "Pages 1\N{EN DASH}3" in str(gemini)

    run_remaining_jobs(engine, store)
    drawn = {1: IMAGE + b"1", 3: IMAGE + b"3"}
    looked_at(engine, store, dict.fromkeys([1, 2, 3], "important"), drawn)
    attached, [chatgpt], [gemini] = by_app(FakeClock(engine, store))

    assert images_in([attached]) == [list(drawn.values())]
    assert f"_Page 2: {NOT_ATTACHED} `{view(2)}` to see it._" in "\n".join(
        part for part in attached if isinstance(part, str)
    )
    assert f"`{all_three}`" in str(chatgpt)
    assert "Pages 1\N{EN DASH}3" in str(gemini)


def test_slides_and_files_in_a_zip_have_their_images(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    pptx = make_pptx([FakeSlide(title=f"Fake slide {n}") for n in (1, 2)])
    serve(fake_cms, {PPTX_URL: pptx})
    read(fake_cms, engine, store, 4990)
    looked_at(engine, store, {1: "important", 2: "maybe"})

    before, image, after = parts(read(fake_cms, engine, store, 4990))

    assert str(before).endswith("_Image 1 of 1: slide 1_")
    assert image == IMAGE
    assert "_Slide 2: may hold a drawing" in str(after)

    with engine.begin() as connection:
        connection.execute(text("TRUNCATE file_pages, files RESTART IDENTITY CASCADE"))
    inner = "lab/fake.pdf"
    serve(fake_cms, {ZIP_URL: make_zip([(inner, fake_lecture(2))])})
    read(fake_cms, engine, store, 5002, inner_path=inner)
    looked_at(engine, store, dict.fromkeys([1, 2], "important"), {1: IMAGE}, inner)

    _, image, after = parts(read(fake_cms, engine, store, 5002, inner_path=inner))

    assert image == IMAGE
    assert f"_Page 2: {NOT_ATTACHED} `{view(2, 5002, inner)}`" in str(after)


def test_a_picture_file_is_attached_without_waiting_for_the_worker(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    url = PDF_URL.replace(".pdf", ".png")
    picture = text_image_file("FAKE IMAGE TEXT", "png")
    serve(fake_cms, {url: picture}, swap=url)
    read(fake_cms, engine, store)
    run_remaining_jobs(engine, store)

    _, image, _ = parts(read(fake_cms, engine, store))

    assert image == picture


def test_chunks_end_at_the_same_pages_whichever_images_are_ready(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    lines = "\n".join(f"Fake fact {i} about lists, trees and heaps" for i in range(30))
    pages = [FakePage(f"Fake section {n * 7}\n{lines}\n{n * 13}") for n in range(60)]
    serve(fake_cms, {PDF_URL: make_pdf(pages)})
    read(fake_cms, engine, store)
    # Few enough that the text limit ends the part, with room for their labels.
    important = dict.fromkeys(range(1, 61, 6), "important")
    footers = []
    for drawn in ({}, dict.fromkeys(important, IMAGE)):
        looked_at(engine, store, important, drawn, queued=important.keys() - drawn)
        shown = parts(read(fake_cms, engine, store))
        texts = "\n\n".join(part for part in shown if isinstance(part, str))
        assert len(texts) <= TOKEN_BUDGET * CHARS_PER_TOKEN
        footers.append(texts.rsplit("---\n", 1)[1])

    assert footers[0] == footers[1]
    assert "Not the end of the file" in footers[0]


def test_an_image_is_shown_only_to_a_student_whose_course_page_has_the_file(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    """D06: a page image has the access rule of its file."""
    serve(fake_cms, {PDF_URL: fake_lecture(1)})
    read(fake_cms, engine, store)
    looked_at(engine, store, {1: "important"})
    assert IMAGE in parts(read(fake_cms, engine, store))

    serve(fake_cms, {}, swap=PDF_URL.replace(".pdf", "_other.pdf"))
    forget_seen_files(engine)
    clock = FakeClock(engine, store)
    server = dev_server(fake_cms, file_reader=reader(engine, store, clock))
    by_link = call(server, "read_file", url=PDF_URL)

    assert by_link.is_error
    assert not [part for part in by_link.content if isinstance(part, ImageContent)]
