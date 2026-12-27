"""PowerPoint slides to PNG on generated decks.

Tests marked with the `libreoffice` fixture run the real `soffice`: inside the Docker
image (`REQUIRE_LIBREOFFICE=1` in CI makes them fail rather than skip there). The
others run anywhere.
"""

import os
import shutil
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import pptx
import pymupdf
import pytest
from generated_files import FakePage, FakeSlide, make_pdf, make_pptx
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.util import Emu, Inches

from giu_cms_mcp.render.pdf_page import RenderError, render_pdf_page
from giu_cms_mcp.render.pptx_slide import (
    CONVERSION_FAILED,
    CONVERSION_TIMEOUT,
    CONVERT_TIMEOUT_SECONDS,
    NO_IMAGES,
    ConversionError,
    ConversionInterrupted,
    ConversionTimeout,
    convert_pptx_to_pdf,
    render_slide,
    render_slide_images,
    without_external_relationships,
    write_without_external_links,
)

GRAY = (200, 200, 200)
WHITE = (255, 255, 255)
# 16:9 (13.333 x 7.5 inches), PowerPoint's default today; python-pptx's is 4:3.
WIDESCREEN = (Emu(12192000), Emu(6858000))

FAKE_SOFFICE = """
import pathlib, subprocess, sys, time
folder = pathlib.Path(sys.argv[1])
(folder / "args.txt").write_text("\\n".join(sys.argv[2:]))
if folder.joinpath("keep-deck").exists():
    folder.joinpath("converted.pptx").write_bytes(pathlib.Path(sys.argv[-1]).read_bytes())
if folder.joinpath("exit-now").exists():
    sys.exit(int(folder.joinpath("exit-now").read_text() or 0))
child = (
    "import pathlib, sys, time; folder = pathlib.Path(sys.argv[1]); "
    "(folder / 'child-started').touch(); time.sleep(4); "
    "(folder / 'child-survived').touch()"
)
subprocess.Popen([sys.executable, "-c", child, str(folder)])
time.sleep(60)
"""


@pytest.fixture
def libreoffice() -> None:
    if shutil.which("soffice") is None:
        if os.environ.get("REQUIRE_LIBREOFFICE"):
            pytest.fail("LibreOffice (soffice) is required here but is not installed")
        pytest.skip("LibreOffice (soffice) is not installed; runs in the Docker image")


def png_size(png: bytes) -> tuple[int, int]:
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    pixmap = pymupdf.Pixmap(png)
    return pixmap.width, pixmap.height


def edited(deck: bytes, size: tuple[Emu, Emu] | None = None, hidden: int = 0) -> bytes:
    """`deck` with its slide size changed and slide `hidden` (1-based) hidden."""
    presentation = pptx.Presentation(BytesIO(deck))
    if size is not None:
        presentation.slide_width, presentation.slide_height = size
    if hidden:
        presentation.slides[hidden - 1]._element.set("show", "0")
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


@pytest.mark.usefixtures("libreoffice")
@pytest.mark.parametrize(
    ("size", "expected"), [(None, (1600, 1200)), (WIDESCREEN, (1600, 900))]
)
def test_generated_slide_renders_to_a_png_with_libreoffice(
    size: tuple[Emu, Emu] | None, expected: tuple[int, int]
) -> None:
    deck = make_pptx(
        [
            FakeSlide(title="Fake first slide"),
            FakeSlide(title="Fake hidden slide", texts=["Fake body"], image=True),
            FakeSlide(title="Fake last slide"),
        ]
    )
    deck = edited(deck, size=size, hidden=2)

    pdf = convert_pptx_to_pdf(deck)

    # Hidden slides are exported, so page n is slide n as numbered by extraction.
    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        texts = [page.get_text() for page in document]
    assert len(texts) == 3
    assert "Fake hidden slide" in texts[1] and "Fake body" in texts[1]
    assert "Fake last slide" in texts[2]
    png = render_slide(pdf, 2)
    assert png_size(png) == expected
    # The picture is drawn: its gray is somewhere on the slide.
    pixmap = pymupdf.Pixmap(png)
    assert any(
        pixmap.pixel(x, y) == GRAY
        for x in range(0, pixmap.width, 8)
        for y in range(0, pixmap.height, 8)
    )


@pytest.mark.usefixtures("libreoffice")
def test_concurrent_conversions_use_separate_profiles() -> None:
    decks = [make_pptx([FakeSlide(title=f"Fake deck {n}")] * n) for n in (1, 2, 3)]

    with ThreadPoolExecutor(3) as pool:
        pdfs = list(pool.map(convert_pptx_to_pdf, decks))

    for n, pdf in enumerate(pdfs, start=1):
        with pymupdf.open(stream=pdf, filetype="pdf") as document:
            assert document.page_count == n
            assert f"Fake deck {n}" in document[0].get_text()


@pytest.mark.parametrize(
    ("size", "expected"),
    [((720, 540), (1600, 1200)), ((960, 540), (1600, 900)), ((540, 720), (1200, 1600))],
)
def test_slide_long_side_is_about_1600_px(
    size: tuple[float, float], expected: tuple[int, int]
) -> None:
    pdf = make_pdf([FakePage("Fake slide", size=size)])

    assert png_size(render_slide(pdf, 1)) == expected


def test_4_by_3_slide_is_enlarged_where_a_pdf_page_is_not() -> None:
    pdf = make_pdf([FakePage("Fake slide", size=(720, 540))])

    assert png_size(render_pdf_page(pdf, 1)) == (1500, 1125)
    assert png_size(render_slide(pdf, 1)) == (1600, 1200)


def test_fallback_draws_the_slide_pictures_where_they_sit() -> None:
    deck = make_pptx(
        [FakeSlide(title="Fake text only"), FakeSlide(texts=["Fake"], image=True)]
    )

    png = render_slide_images(deck, 2)

    # The picture is 2 x 2 inches at (7, 2) on a 10 x 7.5 inch slide: 160 px an inch.
    pixmap = pymupdf.Pixmap(png)
    assert (pixmap.width, pixmap.height) == (1600, 1200)
    assert pixmap.pixel(8 * 160, 3 * 160) == GRAY
    assert pixmap.pixel(4 * 160, 3 * 160) == WHITE
    with pytest.raises(RenderError, match=NO_IMAGES):
        render_slide_images(deck, 1)


def test_fallback_places_pictures_inside_scaled_groups() -> None:
    presentation = pptx.Presentation(
        BytesIO(make_pptx([FakeSlide(image=True, grouped=True)]))
    )
    (group,) = presentation.slides[0].shapes
    # The group holds only the 2 x 2 inch picture at (7, 2). Its children keep their
    # own coordinates, so moving and stretching the group's box moves the picture to
    # (1, 1) and doubles its size.
    group.left, group.top = Inches(1), Inches(1)
    group.width, group.height = Inches(4), Inches(4)
    output = BytesIO()
    presentation.save(output)

    pixmap = pymupdf.Pixmap(render_slide_images(output.getvalue(), 1))

    assert pixmap.pixel(int(1.1 * 160), int(1.1 * 160)) == GRAY
    assert pixmap.pixel(int(4.9 * 160), int(4.9 * 160)) == GRAY
    assert pixmap.pixel(int(5.2 * 160), int(5.2 * 160)) == WHITE


def test_fallback_refuses_missing_slides_and_damaged_files() -> None:
    deck = make_pptx([FakeSlide(image=True)])

    with pytest.raises(RenderError, match="no such slide"):
        render_slide_images(deck, 2)
    with pytest.raises(RenderError, match="not a readable PowerPoint"):
        render_slide_images(b"not a deck", 1)


def fake_soffice(folder: Path) -> tuple[str, ...]:
    script = folder / "fake_soffice.py"
    script.write_text(FAKE_SOFFICE)
    return (sys.executable, str(script), str(folder))


def test_conversion_past_the_time_limit_is_killed_with_its_children(
    tmp_path: Path,
) -> None:
    deck = make_pptx([FakeSlide(title="Fake")])
    started = time.monotonic()

    with pytest.raises(ConversionTimeout) as raised:
        convert_pptx_to_pdf(deck, timeout=3, soffice=fake_soffice(tmp_path))

    assert time.monotonic() - started < 15
    assert str(raised.value) == CONVERSION_TIMEOUT
    assert "2-minute" in CONVERSION_TIMEOUT and CONVERT_TIMEOUT_SECONDS == 120
    # The process LibreOffice started was killed too: it never got to finish.
    assert (tmp_path / "child-started").exists()
    time.sleep(5)
    assert not (tmp_path / "child-survived").exists()
    args = (tmp_path / "args.txt").read_text().splitlines()
    assert args[0].startswith("-env:UserInstallation=file:")
    assert "--headless" in args
    assert any('"ExportHiddenSlides"' in arg for arg in args)


@pytest.mark.parametrize(("exit_code", "interrupted"), [(0, False), (137, True)])
def test_conversion_without_a_pdf_fails(
    tmp_path: Path, exit_code: int, interrupted: bool
) -> None:
    # 137: LibreOffice was killed, as the container does when its memory is used up.
    (tmp_path / "exit-now").write_text(str(exit_code))
    deck = make_pptx([FakeSlide(title="Fake")])

    with pytest.raises(ConversionError, match=CONVERSION_FAILED) as raised:
        convert_pptx_to_pdf(deck, soffice=fake_soffice(tmp_path))
    assert isinstance(raised.value, ConversionInterrupted) is interrupted
    with pytest.raises(ConversionError, match=CONVERSION_FAILED):
        convert_pptx_to_pdf(deck, soffice=(str(tmp_path / "no-such-soffice"),))


def linked(deck: bytes) -> bytes:
    """`deck` with its first slide linking a picture by URL and an object by path."""
    presentation = pptx.Presentation(BytesIO(deck))
    part = presentation.slides[0].part
    part.relate_to("https://fake.example/picture.png", RT.IMAGE, is_external=True)
    part.relate_to("file:///etc/fake-secret", RT.OLE_OBJECT, is_external=True)
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def test_the_deck_libreoffice_converts_links_to_nothing_outside_itself(
    tmp_path: Path,
) -> None:
    (tmp_path / "exit-now").touch()
    (tmp_path / "keep-deck").touch()
    deck = linked(make_pptx([FakeSlide(title="Fake", image=True)]))

    with pytest.raises(ConversionError):
        convert_pptx_to_pdf(deck, soffice=fake_soffice(tmp_path))

    converted = tmp_path / "converted.pptx"
    with (
        zipfile.ZipFile(BytesIO(deck)) as original,
        zipfile.ZipFile(converted) as cleaned,
    ):
        assert cleaned.namelist() == original.namelist()
        rels = cleaned.read("ppt/slides/_rels/slide1.xml.rels")
        assert b"fake.example" not in rels and b"fake-secret" not in rels
        assert b"External" not in rels and b"../media/" in rels
        for name in original.namelist():
            if name != "ppt/slides/_rels/slide1.xml.rels":
                assert cleaned.read(name) == original.read(name)
    assert len(pptx.Presentation(str(converted)).slides) == 1
    assert render_slide_images(converted.read_bytes(), 1).startswith(b"\x89PNG")


@pytest.mark.usefixtures("libreoffice")
def test_a_deck_with_outside_links_still_converts_with_libreoffice() -> None:
    deck = linked(make_pptx([FakeSlide(title="Fake linked deck", image=True)]))

    pdf = convert_pptx_to_pdf(deck)

    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        assert document.page_count == 1
        assert "Fake linked deck" in document[0].get_text()


def test_a_deck_without_outside_links_is_converted_as_it_is(tmp_path: Path) -> None:
    deck = make_pptx([FakeSlide(title="Fake", image=True)])

    write_without_external_links(deck, tmp_path / "slides.pptx")

    assert (tmp_path / "slides.pptx").read_bytes() == deck


@pytest.mark.parametrize(
    "target",
    ['Target="file:///etc/fake" ', 'Target="HTTP://fake.example/" ', ""],
)
def test_a_target_with_a_url_scheme_is_dropped_even_when_marked_internal(
    target: str,
) -> None:
    mode = "" if target else 'Target="https://fake.example/" TargetMode="External" '
    xml = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
        'relationships"><Relationship Id="rId1" Type="fake" Target="../a.png"/>'
        f'<Relationship Id="rId2" Type="fake" {target}{mode}/></Relationships>'
    ).encode()

    cleaned = without_external_relationships(xml)

    assert cleaned is not None
    assert b'Id="rId1"' in cleaned and b"rId2" not in cleaned


def test_a_damaged_deck_is_not_converted(tmp_path: Path) -> None:
    with pytest.raises(ConversionError, match=CONVERSION_FAILED):
        write_without_external_links(b"not a deck", tmp_path / "slides.pptx")
