"""The page images `read_file` attaches (T145), against the Postgres named by
DATABASE_URL. Except in the first test, the pages' levels and images are written
directly, as `worker.visuals` leaves them."""

import asyncio
import base64
import json
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest
from fake_cms import FakeCms
from file_reading import (
    COURSE,
    PDF_URL,
    PPTX_URL,
    ZIP_URL,
    FakeClock,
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
from sqlalchemy import Engine, text, update
from tool_harness import call, dev_server
from tool_harness import text as result_text

from giu_cms_mcp.store.files import file_pages
from giu_cms_mcp.store.settings import LECTURE_IMAGES_PAUSED, write_flag
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.tools import files as file_tools
from giu_cms_mcp.tools.compact import CHARS_PER_TOKEN, TOKEN_BUDGET
from giu_cms_mcp.worker.visuals import LectureImages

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
    **arguments: object,
) -> CallToolResult:
    clock = FakeClock(engine, store)
    server = dev_server(fake_cms, file_reader=reader(engine, store, clock))
    result = call(server, "read_file", contentId=content_id, **COURSE, **arguments)
    assert not result.is_error, result_text(result)
    return result


def parts(result: CallToolResult) -> list[str | bytes]:
    """The texts and the images, in the order the app gets them."""
    shown: list[str | bytes] = []
    for part in result.content:
        if isinstance(part, ImageContent):
            assert part.mime_type == "image/png"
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
) -> None:
    """The only stored file's pages after the worker looked at them: `none` unless in
    `levels`, with an image for those in `drawn` (by default the important ones)."""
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
                .values(visual=level, image_path=path)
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

    # The first read gets the text at once, and says what it can't show yet.
    [text] = early
    assert isinstance(text, str)
    assert "### Page 2\n\nFake figure\n\n### Page 3\n\nFake end\n\n" in text
    assert (
        f"_Page 2: may hold a drawing or picture. Use `{view(2)}` to see it._" in text
    )
    assert "_Pages 1, 3: not checked for drawings yet." in text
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


def test_important_pages_over_the_cap_and_unsure_ones_are_listed(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: fake_lecture(8)})
    read(fake_cms, engine, store)
    important = dict.fromkeys([1, 3, 4, 6, 7], "important")
    # Page 3's image failed, so page 6 takes its place.
    drawn = dict.fromkeys([1, 4, 6, 7], IMAGE)
    looked_at(engine, store, {**important, 8: "maybe"}, drawn)

    first, _, second, _, third, _, last = parts(read(fake_cms, engine, store))

    assert str(first).endswith("### Page 1\n\nFake topic 7\n\n_Image 1 of 3: page 1_")
    assert str(second).startswith("### Page 2\n\n")
    assert str(second).endswith("\n\n_Image 2 of 3: page 4_")
    assert str(third).endswith("\n\n_Image 3 of 3: page 6_")
    assert str(last).endswith(
        "### Page 8\n\nFake topic 56\n\n"
        f"_Pages 3, 7: {NOT_ATTACHED} `{view(3)}` to see them, one page per call._\n\n"
        f"_Page 8: may hold a drawing or picture. Use `{view(8)}` to see it._\n\n"
        "---\nRead pages 1\N{EN DASH}8 of 8. End of file: all 8 pages read."
    )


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
    assert f"_Pages 1, 2: {NOT_ATTACHED} `{view(1)}`" in str(after)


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


def test_build_steps_share_the_image_of_the_step_shown(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    steps = ["Fake title\nOne", "Fake title\nOne\nTwo", "Fake title\nOne\nTwo\nThree"]
    others = [f"Fake topic {n * 7}" for n in range(4)]
    pages = [FakePage(words) for words in steps + others]
    serve(fake_cms, {PDF_URL: make_pdf(pages)})
    read(fake_cms, engine, store)
    looked_at(engine, store, dict.fromkeys([1, 2, 3], "important"))

    before, _, after = parts(read(fake_cms, engine, store))
    # A step that shows more than the next one isn't folded into it.
    looked_at(engine, store, {1: "important"})
    apart = parts(read(fake_cms, engine, store))

    assert "### Pages 1\N{EN DASH}3 (build steps, fullest shown)" in str(before)
    assert str(before).endswith("_Image 1 of 1: page 3_")
    assert NOT_ATTACHED not in str(after)
    assert str(apart[0]).endswith(
        "### Page 1\n\nFake title\nOne\n\n_Image 1 of 1: page 1_"
    )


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
    important = dict.fromkeys(range(1, 61), "important")
    footers = []
    for drawn in ({}, dict.fromkeys(range(1, 61), IMAGE)):
        looked_at(engine, store, important, drawn)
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
    clock = FakeClock(engine, store)
    server = dev_server(fake_cms, file_reader=reader(engine, store, clock))
    by_link = call(server, "read_file", url=PDF_URL)

    assert by_link.is_error
    assert not [part for part in by_link.content if isinstance(part, ImageContent)]
