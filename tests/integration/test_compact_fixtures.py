"""Compact page text (T084) on the T083 reading fixtures: what each rule does to a
real lecture, slide deck and spreadsheet. `test_reading_benchmark` proves the
same reads lose no line."""

import asyncio
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from benchmark.fixture_mode import run_fixtures
from benchmark.measure import Tokenizer
from sqlalchemy import Engine, text

from giu_cms_mcp.store.volume import FileStore

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FIXTURES = ("lecture_builds.pdf", "lecture_builds.pptx", "grades_sheet.xlsx")


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE archive_entries, jobs, file_pages, files, file_access "
                "RESTART IDENTITY CASCADE"
            )
        )
    yield migrated_engine


@pytest.fixture
def outputs(engine: Engine, tmp_path: Path) -> dict[str, str]:
    """The full read of each fixture once it is `ready`. The first read can be
    partial while its OCR batches run (T101), so each is read a second time."""
    for _ in range(2):
        results = asyncio.run(
            run_fixtures(
                engine,
                FileStore(tmp_path / "files"),
                Tokenizer(enabled=False),
                only=FIXTURES,
            )
        )
        assert all(result.final.complete for result in results)
    return {result.fixture.name: "\n".join(result.read.outputs) for result in results}


def test_lectures_slides_and_sheets_drop_only_noise(outputs: dict[str, str]) -> None:
    pdf, slides, sheet = (outputs[name] for name in FIXTURES)

    # F1 fits in one chunk (T085): the header and footer once, not on each of the 40
    # pages.
    assert pdf.count("CSEN 000") == 1
    assert (
        pdf.count(
            "_On every page (shown once, # = page number):_ CSEN 000 \N{MIDDLE DOT} "
            "Example Course \N{MIDDLE DOT} Dr. Example \N{MIDDLE DOT} Page # of 40"
        )
        == 1
    )
    assert pdf.count("Example:\n") == 8
    assert "### Pages 2\N{EN DASH}5 (build steps, fullest shown)" in pdf
    # Page 9 has an image page 10 keeps, so it folds; the formula page is marked.
    assert "### Pages 8\N{EN DASH}10 (build steps, fullest shown)" in pdf
    assert re.findall(r"view_page\([^)]*page=(\d+)\)` for the exact form", pdf) == [
        "11"
    ]
    assert '_Pages 7, 19: no text. Page 40: "Questions?" only._' in pdf

    # F2: footers above speaker notes stay; build steps fold; notes and tables stay.
    assert "### Slides 2\N{EN DASH}5 (build steps, fullest shown)" in slides
    assert slides.count("[Speaker notes]") == 5
    assert "| Merge" in slides
    assert "Formula" not in slides

    # F6: one heading and header row per chunk; no empty row or trailing cell.
    assert sheet.count("# Sheet: Grades\n") == 1
    assert sheet.count("| Student | Quiz 1 |") == 1
    assert not re.search(r"^\|(?: *\|)+$|\| *\| *$", sheet, re.MULTILINE)
    assert "_Pages 2, 3 joined above:_ # Sheet: Grades (continued)" in sheet
