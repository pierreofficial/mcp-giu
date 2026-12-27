"""`view_page` (T040) end to end: the fake CMS, Postgres, the file store and the worker's
jobs, run while the tool waits on a fake clock."""

import base64
import zipfile
from collections.abc import Iterator
from io import BytesIO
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
    serve,
)
from generated_files import (
    FakeImage,
    FakePage,
    FakeSheet,
    FakeSlide,
    make_docx,
    make_pdf,
    make_pptx,
    make_xlsx,
    make_zip,
    text_image_file,
)
from mcp.types import CallToolResult, ImageContent
from sqlalchemy import Engine, select, text, update
from tool_harness import call, dev_server, page_requests
from tool_harness import text as result_text

from giu_cms_mcp.extract.docx import docx_page_images
from giu_cms_mcp.store.jobs import jobs
from giu_cms_mcp.store.reader import POLL_SECONDS
from giu_cms_mcp.store.render import request_renders
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.tools import files as file_tools
from giu_cms_mcp.worker import render
from giu_cms_mcp.worker.loop import job_handlers, run_one

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

DOCX_URL = PDF_URL.replace(".pdf", ".docx")
SMALL_PX = (120, 80)
EMF_NOTE = "this format can't be shown as an image"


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


def view(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    app: str | None = None,
    /,
    **arguments: object,
) -> CallToolResult:
    server = dev_server(
        fake_cms,
        file_reader=reader(engine, store, FakeClock(engine, store)),
        client_name=app,
    )
    return call(server, "view_page", **arguments)


def run_jobs(engine: Engine, store: FileStore) -> None:
    """Run every queued job, as the worker would between two calls."""
    handlers = job_handlers(engine, store)
    while run_one(engine, "worker-a", handlers):
        pass


def render_jobs(engine: Engine) -> list[dict[str, object]]:
    with engine.connect() as connection:
        return [
            row.payload
            for row in connection.execute(
                select(jobs.c.payload)
                .where(jobs.c.kind == "render")
                .order_by(jobs.c.id)
            )
        ]


def images(result: CallToolResult) -> list[tuple[str, bytes]]:
    assert not result.is_error, result_text(result)
    return [
        (block.mime_type, base64.b64decode(block.data))
        for block in result.content
        if isinstance(block, ImageContent)
    ]


def error(result: CallToolResult, code: str) -> str:
    assert result.is_error
    message = result_text(result)
    assert f"**Error `{code}`:** " in message, message
    return message


def as_metafiles(document: bytes, media: set[str]) -> bytes:
    """`document` with the pictures named in `media` (`image1.png`, ...) stored as EMF
    parts, as Word does for pasted vector drawings."""
    source = zipfile.ZipFile(BytesIO(document))
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as target:
        for entry in source.infolist():
            data = source.read(entry)
            name = entry.filename
            if name == "[Content_Types].xml":
                data = data.replace(
                    b"<Default ",
                    b'<Default Extension="emf" ContentType="image/x-emf"/><Default ',
                    1,
                )
            elif name == "word/_rels/document.xml.rels":
                for picture in media:
                    data = data.replace(
                        f"media/{picture}".encode(),
                        f"media/{picture.rsplit('.', 1)[0]}.emf".encode(),
                    )
            elif name.removeprefix("word/media/") in media:
                name = name.rsplit(".", 1)[0] + ".emf"
            target.writestr(name, data)
    return output.getvalue()


def five_page_pdf() -> bytes:
    return make_pdf(
        [FakePage("Fake page one"), FakePage("Fake diagram", image=True)]
        + [FakePage(f"Fake page {n}") for n in range(3, 6)]
    )


def test_a_pdf_page_is_drawn_while_view_page_waits_then_returned_as_an_image(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: five_page_pdf()})

    drawn = view(fake_cms, engine, store, contentId=5001, page=2, **COURSE)
    again = view(fake_cms, engine, store, contentId=5001, page=2, **COURSE)

    assert images(drawn) == [("image/png", store.read("pages/1/2.png"))]
    assert result_text(drawn) == ""
    assert images(again) == images(drawn)
    # Only the page asked for is drawn, once.
    assert render_jobs(engine) == [{"inner_path": "", "page_no": 2}]


def test_a_page_not_drawn_in_20_seconds_is_still_processing(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: five_page_pdf()})
    # Extract the file first, so the wait is only for the page image.
    extracted = dev_server(
        fake_cms, file_reader=reader(engine, store, FakeClock(engine, store))
    )
    assert not call(extracted, "read_file", contentId=5001, **COURSE).is_error
    idle = FakeClock(engine, store, worker=False)
    server = dev_server(fake_cms, file_reader=reader(engine, store, idle))

    first = call(server, "view_page", contentId=5001, page=2, **COURSE)
    again = call(server, "view_page", contentId=5001, page=2, **COURSE)

    for pending in (first, again):
        assert error(pending, "still_processing").endswith(
            "`view_page(course=2617, season=70, contentId=5001, page=2)`"
        )
    assert idle.now == 40.0
    assert set(idle.waits) == {POLL_SECONDS}
    assert render_jobs(engine) == [{"inner_path": "", "page_no": 2}]

    run_jobs(engine, store)
    drawn = call(server, "view_page", contentId=5001, page=2, **COURSE)

    assert images(drawn) == [("image/png", store.read("pages/1/2.png"))]
    assert render_jobs(engine) == [{"inner_path": "", "page_no": 2}]


def test_several_pages_come_in_one_reply_each_after_its_number(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: five_page_pdf()})

    result = view(fake_cms, engine, store, contentId=5001, pages="4, 1-2, 9", **COURSE)

    assert images(result) == [
        ("image/png", store.read(f"pages/1/{page}.png")) for page in (4, 1, 2)
    ]
    assert [getattr(part, "text", "image") for part in result.content] == [
        "_Page 4 (1 of 3):_",
        "image",
        "_Page 1 (2 of 3):_",
        "image",
        "_Page 2 (3 of 3):_",
        "image",
        "_This file has only 5 pages._",
    ]


def test_pages_over_the_limit_are_named_with_the_call_that_shows_them(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(file_tools, "MAX_ATTACHED_IMAGES", 2)
    monkeypatch.setattr(file_tools, "MAX_PAGES_QUEUED", 4)
    lecture = make_pdf([FakePage(f"Fake page {n}") for n in range(1, 6)])
    serve(fake_cms, {PDF_URL: lecture})

    first = view(fake_cms, engine, store, contentId=5001, pages="1-5", **COURSE)
    queued = [job["page_no"] for job in render_jobs(engine)]
    second = view(fake_cms, engine, store, contentId=5001, pages="3-5", **COURSE)
    third = view(fake_cms, engine, store, contentId=5001, pages="5", **COURSE)

    call_for = "view_page(course=2617, season=70, contentId=5001, pages={})"
    assert len(images(first)) == len(images(second)) == 2
    assert result_text(first).endswith(
        "_Pages 3\N{EN DASH}5: **not in this reply yet**. Use "
        f"`{call_for.format('"3-5"')}` to see them._"
    )
    assert "contentId=5001, page=5)` to see it._" in result_text(second)
    assert len(images(third)) == 1
    assert "not in this reply" not in result_text(third)
    # The next call's pages are drawn while the app looks at the first ones.
    assert queued == [1, 2, 3, 4]


def test_a_reply_ends_before_the_image_that_would_make_it_too_large(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    serve(fake_cms, {PDF_URL: five_page_pdf()})
    whole = images(view(fake_cms, engine, store, contentId=5001, pages="1-5", **COURSE))
    sizes = [len(data) for _, data in whole]
    monkeypatch.setattr(file_tools, "MAX_ATTACHED_BYTES", sum(sizes[:3]))

    cut = view(fake_cms, engine, store, contentId=5001, pages="1-5", **COURSE)

    assert images(cut) == whole[:3]
    assert 'pages="4-5")` to see them._' in result_text(cut)


def test_pages_not_drawn_in_time_are_asked_for_again_together(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: five_page_pdf()})
    view(fake_cms, engine, store, contentId=5001, page=2, **COURSE)
    idle = FakeClock(engine, store, worker=False)
    server = dev_server(fake_cms, file_reader=reader(engine, store, idle))

    some = call(server, "view_page", contentId=5001, pages="1-3", **COURSE)
    none = call(server, "view_page", contentId=5001, pages="1, 3", **COURSE)

    again = 'view_page(course=2617, season=70, contentId=5001, pages="1, 3")`'
    assert images(some) == [("image/png", store.read("pages/1/2.png"))]
    assert result_text(some).startswith("_Page 2:_")
    assert f"_Pages 1, 3: **not in this reply yet**. Use `{again}" in result_text(some)
    assert error(none, "still_processing").endswith(again)
    assert len(render_jobs(engine)) == 3


def test_pages_that_all_failed_are_named_and_the_later_ones_keep_their_call(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    lecture = make_pdf([FakePage(f"Fake page {n}") for n in range(1, 11)])
    serve(fake_cms, {PDF_URL: lecture})
    view(fake_cms, engine, store, contentId=5001, page=10, **COURSE)
    request_renders(engine, 1, "", range(1, 9))
    with engine.begin() as connection:
        connection.execute(
            update(jobs)
            .where(jobs.c.kind == "render", jobs.c.status == "queued")
            .values(status="failed", error="Fake reason.")
        )

    result = view(fake_cms, engine, store, contentId=5001, pages="1-9", **COURSE)

    assert images(result) == []
    for page in range(1, 9):
        assert f"_Page {page}: can't be shown as an image. Fake reason._" in (
            result_text(result)
        )
    assert "contentId=5001, page=9)` to see it._" in result_text(result)


def test_an_app_that_shows_no_images_gets_an_honest_answer_and_nothing_is_drawn(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: five_page_pdf()})

    one = view(fake_cms, engine, store, "Google", contentId=5001, page=2, **COURSE)
    many = view(
        fake_cms, engine, store, "Google", contentId=5001, pages="2-3", **COURSE
    )
    other = view(fake_cms, engine, store, "Google", contentId=9999, page=2, **COURSE)

    for result, pages in ((one, "2"), (many, '"2-3"')):
        assert images(result) == []
        assert "Tell the student you can't see it" in result_text(result)
        assert (
            f"`read_file(course=2617, season=70, contentId=5001, pages={pages})`"
            in result_text(result)
        )
    error(other, "not_found")
    assert render_jobs(engine) == []


def test_a_pptx_slide_is_returned_as_an_image(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LibreOffice is only in the Docker image: a fake converter stands in for it
    (as in tests/integration/test_render_job.py)."""
    converted = make_pdf([FakePage(f"Fake slide {n}", size=(720, 540)) for n in (1, 2)])
    monkeypatch.setattr(render, "convert_pptx_to_pdf", lambda *args: converted)
    deck = make_pptx([FakeSlide(title="Fake slide one"), FakeSlide(title="Two")])
    serve(fake_cms, {PPTX_URL: deck})

    drawn = view(fake_cms, engine, store, contentId=4990, page=2, **COURSE)
    past_the_end = view(fake_cms, engine, store, contentId=4990, page=3, **COURSE)

    assert images(drawn) == [("image/png", store.read("pages/1/2.png"))]
    assert "This file has 2 slides; ask for one of slides 1\N{EN DASH}2." in error(
        past_the_end, "not_found"
    )


@pytest.mark.parametrize(
    ("ext", "mime_type"), [("png", "image/png"), ("jpg", "image/jpeg")]
)
def test_a_png_or_jpg_file_is_returned_as_it_is(
    fake_cms: FakeCms, engine: Engine, store: FileStore, ext: str, mime_type: str
) -> None:
    url = PDF_URL.replace(".pdf", f".{ext}")
    picture = text_image_file("Fake whiteboard", ext)
    serve(fake_cms, {url: picture}, swap=url)

    result = view(fake_cms, engine, store, contentId=5001, page=1, **COURSE)

    assert images(result) == [(mime_type, picture)]
    assert render_jobs(engine) == []


def test_a_word_page_returns_each_picture_in_document_order(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    document = make_docx(
        [
            "A fake paragraph.",
            FakeImage("A1", SMALL_PX),
            FakeImage("B2", SMALL_PX),
        ]
    )
    serve(fake_cms, {DOCX_URL: document}, swap=DOCX_URL)

    result = view(fake_cms, engine, store, contentId=5001, page=1, **COURSE)

    pictures = docx_page_images(document, 1)
    assert len(pictures) == 2
    assert images(result) == [(p.content_type, p.data) for p in pictures]
    assert result_text(result) == ""
    assert render_jobs(engine) == []


def test_emf_and_wmf_pictures_are_left_out_with_a_note(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    document = make_docx([FakeImage("A1", SMALL_PX), FakeImage("B2", SMALL_PX)])
    serve(fake_cms, {DOCX_URL: as_metafiles(document, {"image2.png"})}, swap=DOCX_URL)

    result = view(fake_cms, engine, store, contentId=5001, page=1, **COURSE)

    assert images(result) == [("image/png", docx_page_images(document, 1)[0].data)]
    assert result_text(result) == (
        f"_(1 EMF or WMF picture on this page left out: {EMF_NOTE})_"
    )
    # Images first, then the note.
    assert isinstance(result.content[0], ImageContent)


def test_a_word_page_with_only_emf_pictures_returns_just_the_note(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    document = make_docx([FakeImage("A1", SMALL_PX), FakeImage("B2", SMALL_PX)])
    metafiles = as_metafiles(document, {"image1.png", "image2.png"})
    serve(fake_cms, {DOCX_URL: metafiles}, swap=DOCX_URL)

    result = view(fake_cms, engine, store, contentId=5001, page=1, **COURSE)

    assert images(result) == []
    assert result_text(result) == (
        f"_(2 EMF or WMF pictures on this page left out: {EMF_NOTE})_"
    )


def test_a_word_page_without_pictures_points_to_its_text(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {DOCX_URL: make_docx(["Only text."])}, swap=DOCX_URL)

    result = view(fake_cms, engine, store, contentId=5001, page=1, **COURSE)

    assert images(result) == []
    assert result_text(result) == (
        "_(page 1 has no pictures; read its text with "
        "`read_file(course=2617, season=70, contentId=5001, pages=1)`)_"
    )


def test_a_page_of_a_file_inside_a_zip_is_shown(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    inner = "lab5/fake notes.docx"
    document = make_docx([FakeImage("Fake circuit", SMALL_PX)])
    archive = make_zip(
        [(inner, document), ("lab5/manual.pdf", make_pdf([FakePage("x")]))]
    )
    serve(fake_cms, {ZIP_URL: archive})

    word = view(
        fake_cms, engine, store, contentId=5002, inner_path=inner, page=1, **COURSE
    )
    pdf = view(
        fake_cms,
        engine,
        store,
        contentId=5002,
        inner_path="lab5/manual.pdf",
        page=1,
        **COURSE,
    )
    whole_zip = view(fake_cms, engine, store, contentId=5002, page=1, **COURSE)
    missing = view(
        fake_cms,
        engine,
        store,
        contentId=5002,
        inner_path="lab5/other.pdf",
        page=1,
        **COURSE,
    )

    assert images(word) == [("image/png", docx_page_images(document, 1)[0].data)]
    assert [mime_type for mime_type, _ in images(pdf)] == ["image/png"]
    assert render_jobs(engine) == [{"inner_path": "lab5/manual.pdf", "page_no": 1}]
    assert "name a file in it with inner_path" in error(whole_zip, "unsupported")
    assert "No readable file with that inner_path" in error(missing, "not_found")


def test_a_file_without_page_images_is_unsupported(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    url = PDF_URL.replace(".pdf", ".xlsx")
    serve(fake_cms, {url: make_xlsx([FakeSheet("Marks", [["Fake", 1]])])}, swap=url)

    result = view(fake_cms, engine, store, contentId=5001, page=1, **COURSE)

    message = error(result, "unsupported")
    assert "`read_file(course=2617, season=70, contentId=5001)`" in message
    assert render_jobs(engine) == []


def test_a_page_past_the_end_is_not_found_and_nothing_is_queued(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {PDF_URL: make_pdf([FakePage("One"), FakePage("Two")])})

    result = view(fake_cms, engine, store, contentId=5001, page=3, **COURSE)

    assert error(result, "not_found").endswith(
        "This file has 2 pages; ask for one of pages 1\N{EN DASH}2."
    )
    assert render_jobs(engine) == []


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"contentId": 5001, "page": 0, **COURSE}, "page must be a page number"),
        ({"contentId": 5001, "page": 1}, "Give the file's course too"),
        ({"contentId": 9999, "page": 1, **COURSE}, "Content 9999 is not on the course"),
        ({"contentId": 5004, "page": 1, **COURSE}, "Content 5004 has no file to read."),
    ],
)
def test_bad_arguments_are_not_found(
    fake_cms: FakeCms,
    engine: Engine,
    store: FileStore,
    arguments: dict[str, object],
    message: str,
) -> None:
    serve(fake_cms, {})

    result = view(fake_cms, engine, store, **arguments)

    assert message in error(result, "not_found")


def test_a_video_returns_its_link_only_and_is_not_downloaded(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    serve(fake_cms, {})

    result = view(fake_cms, engine, store, contentId=5003, page=1, **COURSE)

    assert images(result) == []
    assert "Video (link only): " in result_text(result)
    assert not [url for url in page_requests(fake_cms) if "/Uploads/" in url]


def test_a_server_without_a_file_reader_says_reading_is_not_set_up(
    fake_cms: FakeCms,
) -> None:
    result = call(dev_server(fake_cms), "view_page", contentId=5001, page=1, **COURSE)

    assert error(result, "unsupported").endswith(
        "Reading files isn't set up on this server."
    )
    assert page_requests(fake_cms) == []


def test_a_stored_page_is_shown_only_when_its_file_is_on_the_callers_course_page(
    fake_cms: FakeCms, engine: Engine, store: FileStore
) -> None:
    """D06: page images are shared across students, so a student whose course page
    doesn't list a file never gets them, even when another student's call stored
    them."""
    picture = text_image_file("Fake private whiteboard", "png")
    url = PDF_URL.replace(".pdf", ".png")
    serve(fake_cms, {url: picture}, swap=url)
    first = view(fake_cms, engine, store, url=url, page=1)
    assert images(first) == [("image/png", picture)]

    serve(fake_cms, {}, swap=PDF_URL.replace(".pdf", "_other.pdf"))
    forget_seen_files(engine)
    by_link = view(fake_cms, engine, store, url=url, page=1)
    by_id = view(fake_cms, engine, store, contentId=5001, page=1, **COURSE)

    error(by_link, "not_found")
    assert not any(isinstance(block, ImageContent) for block in by_id.content)
