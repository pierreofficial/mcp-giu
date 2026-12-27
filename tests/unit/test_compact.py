"""Compact page text for `read_file` (T084): only noise is removed, and every stored
line still reaches the reader."""

import itertools
import re
from collections.abc import Sequence

import pytest

from giu_cms_mcp.store.reader import StoredPage, Visual
from giu_cms_mcp.tools.compact import (
    TOKEN_BUDGET,
    Kind,
    chunk_units,
    compact,
    ends_with_questions,
    estimate_tokens,
    fits_budget,
    is_closing_slide,
    plan_chunk,
    plan_chunks,
    render_chunk,
    tidy,
)
from giu_cms_mcp.tools.output import compose

SHOWN_ONCE = re.compile(r"^_On every page \(shown once[^)]*\):_ ")


def view_call(page_no: int) -> str:
    return f"view_page(contentId=1, page={page_no})"


def read(
    pages: Sequence[StoredPage], kind: Kind, first: int = 1, last: int | None = None
) -> str:
    file = compact(pages, kind)
    last = last if last is not None else len(pages)
    blocks = render_chunk(file, first, last, view_call, kind == "slides")
    return compose(*(block.text for block in blocks))


def pdf(*texts: str, images: Sequence[int] = ()) -> list[StoredPage]:
    return [
        StoredPage(number, text, ocr=False, has_images=number in images)
        for number, text in enumerate(texts, start=1)
    ]


def normal(line: str) -> str:
    line = " ".join(line.split())
    return re.sub(r"(?:\s*\|)+$", " |", line) if line.startswith("|") else line


def masked(line: str) -> str:
    return re.sub(r"\d+", "#", normal(line))


def unescaped(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def uncovered(pages: Sequence[StoredPage], output: str) -> list[str]:
    """The stored lines that don't reach the reader: not in the output (whitespace
    collapsed, as T083's check matches), not a shown-once line (the page number as
    `#`), and not a quoted closing phrase."""
    shown = {normal(line) for line in output.split("\n")}
    flat = " ".join(output.split())
    once = [
        masked(line[label.end() :])
        for line in output.split("\n")
        if (label := SHOWN_ONCE.match(line))
    ]
    plain = unescaped(output)
    missing = []
    for page in pages:
        for line in page.text.split("\n"):
            if not line.strip():
                continue
            if normal(line) in shown or normal(line) in flat:
                continue
            if any(masked(line) in items for items in once):
                continue
            if f'"{normal(line)}"' in plain:
                continue
            missing.append(line)
    return missing


def lecture(pages: int) -> list[StoredPage]:
    return pdf(
        *(
            f"CSEN  401 Data Structures\nTopic {number * 7}\nPoint {number * number}\n"
            f"Page {number} of {pages}"
            for number in range(1, pages + 1)
        )
    )


def test_repeated_headers_and_footers_are_shown_once_per_chunk() -> None:
    pages = lecture(5)
    output = read(pages, "pdf")
    assert output.startswith(
        "_On every page (shown once, # = page number):_ CSEN 401 Data Structures"
        " \N{MIDDLE DOT} Page # of 5\n"
    )
    assert output.count("CSEN 401") == 1
    assert "### Page 3\n\nTopic 21\nPoint 9" in output
    assert uncovered(pages, output) == []


def test_a_line_on_too_few_pages_is_kept() -> None:
    # On 3 of 6 pages: under 60%.
    texts = [f"Topic {n * 7}\nBody {n * n}" for n in range(1, 7)]
    texts[:3] = [f"Draft\n{text}" for text in texts[:3]]
    pages = pdf(*texts)
    output = read(pages, "pdf")
    assert "shown once" not in output
    assert output.count("Draft") == 3


def test_a_repeated_line_in_the_middle_of_a_page_is_kept() -> None:
    pages = pdf(
        *(
            f"Title {n * 7}\nIntro {n * n}\nRecap\nBody {n * 3}\nEnd {n * 5}"
            for n in range(1, 5)
        )
    )
    output = read(pages, "pdf")
    assert output.count("Recap") == 4
    assert uncovered(pages, output) == []


def test_a_page_that_is_only_its_header_keeps_it() -> None:
    pages = pdf(*(f"Fake page {n}" for n in range(1, 6)))
    output = read(pages, "pdf")
    assert "no text" not in output
    assert "### Page 4\n\nFake page 4" in output


def test_speaker_notes_image_text_and_table_rows_are_never_headers() -> None:
    texts = [
        f"Slide title {n * 7}\n| a | b |\n|---|---|\n| 1 | 2 |\n\n"
        "[Speaker notes]\nSame note"
        for n in range(1, 5)
    ]
    pages = pdf(*texts)
    output = read(pages, "slides")
    assert "shown once" not in output
    assert output.count("Same note") == 4
    assert output.count("| 1 | 2 |") == 4


def test_a_footer_out_of_the_whole_page_zone_is_kept() -> None:
    # The zone is the first or last 2 lines of the whole page, notes included, and a
    # line in both is a first line: so slides 2 and 5 keep their footer.
    texts = [
        f"Topic {n * 7}\nDetail {n * n}\nCSEN 000 \N{MIDDLE DOT} {n}"
        for n in range(1, 6)
    ]
    texts[1] += "\n\n[Speaker notes]\nSay more"
    texts[4] = "Questions?\nCSEN 000 \N{MIDDLE DOT} 5"
    pages = pdf(*texts)
    output = read(pages, "slides")
    assert output.startswith(
        "_On every page (shown once, # = page number):_ CSEN 000 \N{MIDDLE DOT} #\n"
    )
    assert output.count("CSEN 000") == 3
    assert "Detail 4\nCSEN 000 \N{MIDDLE DOT} 2\n\n[Speaker notes]" in output
    assert "Questions?\nCSEN 000 \N{MIDDLE DOT} 5" in output
    assert uncovered(pages, output) == []


def test_build_steps_fold_into_the_fullest_page() -> None:
    pages = pdf("Stack\n- push", "Stack\n- push\n- pop", "Queue", images=[2])
    output = read(pages, "slides")
    assert output.startswith(
        "### Slides 1\N{EN DASH}2 (build steps, fullest shown)\n\nStack\n- push\n- pop"
    )
    assert "`view_page(contentId=1, page=2)`" in output
    assert "### Slide 3\n\nQueue" in output
    assert uncovered(pages, output) == []


def test_a_page_with_an_image_the_next_lacks_is_not_folded() -> None:
    pages = pdf("Stack\n- push", "Stack\n- push\n- pop", images=[1])
    output = read(pages, "pdf")
    assert "build steps" not in output
    assert "### Page 1\n\nStack\n- push" in output


@pytest.mark.parametrize("visual", ["unchecked", "maybe", "important", "off"])
@pytest.mark.parametrize("words", ["", "\n\n[Image text, page {}]\nA B"])
def test_pages_with_a_picture_never_fold_even_with_the_same_words(
    visual: Visual, words: str
) -> None:
    # Two diagrams can hold the same words, or none that OCR can read.
    pages = [
        StoredPage(n, "Graph" + words.format(n), False, has_images=True, visual=visual)
        for n in (1, 2, 3)
    ]
    output = read(pages, "pdf")
    assert "build steps" not in output
    assert re.findall(r"^### Page (\d)$", output, re.MULTILINE) == ["1", "2", "3"]
    assert chunk_units(compact(pages, "pdf"), 1, 3) == [(1, 1), (2, 2), (3, 3)]


def test_build_steps_fold_when_their_picture_is_not_worth_showing() -> None:
    pages = [
        StoredPage(1, "Stack\n- push", False, has_images=True, visual="none"),
        StoredPage(2, "Stack\n- push\n- pop", False, has_images=True, visual="none"),
    ]
    output = read(pages, "pdf")
    assert output.startswith("### Pages 1\N{EN DASH}2 (build steps, fullest shown)")


def test_empty_and_closing_pages_are_listed_on_one_line() -> None:
    pages = pdf("Intro", "", "Body", "Any  questions?", "  ", images=[])
    output = read(pages, "pdf")
    assert output == (
        "### Page 1\n\nIntro\n\n### Page 3\n\nBody\n\n"
        '_Pages 2, 5: no text. Page 4: "Any questions?" only._'
    )
    assert uncovered(pages, output) == []


def test_a_page_with_only_images_keeps_its_heading() -> None:
    output = read(pdf("Intro", "", images=[2]), "pdf")
    assert "### Page 2\n\n_(no text on this page)_" in output
    assert "`view_page(contentId=1, page=2)`" in output


def test_broken_math_gets_a_view_page_pointer_and_keeps_its_text() -> None:
    formula = (
        "f ( x ) = \N{N-ARY SUMMATION} i = 1 n a i x i + b "
        "\N{GREEK SMALL LETTER ALPHA} 2 \N{GREEK SMALL LETTER BETA}"
    )
    prose = "- " + " ".join(["algorithm"] * 25)
    output = read(pdf(formula + " " + formula, prose), "pdf")
    assert (
        "### Page 1\n\n_Formula \N{EM DASH} use `view_page(contentId=1, page=1)` "
        "for the exact form._\n\nf ( x )"
    ) in output
    assert output.count("Formula") == 1


def test_a_page_stored_with_a_formula_gets_the_pointer_in_any_kind_of_file() -> None:
    page = StoredPage(1, "E = mc2", ocr=False, has_images=False, has_formula=True)
    pointer = "_Formula \N{EM DASH} use `view_page(contentId=1, page=1)`"
    for kind in ("pdf", "plain"):
        assert pointer in read([page], kind)


def test_whitespace_collapses_inside_lines_and_keeps_indentation() -> None:
    text = "Title  \n\n\n\n    indented   words\t here\n"
    assert tidy(text, "pdf") == "Title\n\n    indented words here"
    assert tidy(text, "text") == "Title\n\n    indented   words\t here"


def test_text_files_keep_repeated_lines() -> None:
    pages = pdf(*("import os\ncode()\n# end" for _ in range(4)))
    output = read(pages, "text")
    assert output.count("import os") == 4


def test_word_pages_only_lose_empty_pages_and_whitespace() -> None:
    pages = pdf("# Title\n\nText   here", "", "Footer\nMore", "Footer\nMore")
    output = read(pages, "word")
    assert output == (
        "### Page 1\n\n# Title\n\nText here\n\n### Page 3\n\nFooter\nMore\n\n"
        "### Page 4\n\nFooter\nMore\n\n_Page 2: no text._"
    )


def test_one_sheet_is_joined_with_its_header_once() -> None:
    pages = pdf(
        "# Sheet: Grades\n\n| Name | Mark | Note |\n| --- | --- | --- |\n"
        "| Ali | 9 |  |",
        "# Sheet: Grades (continued)\n\n| Name | Mark | Note |\n| --- | --- | --- |\n"
        "| Mona | 8 | late |",
        "# Sheet: Other\n\n| A |\n| --- |\n| 1 |",
    )
    output = read(pages, "sheet")
    assert output == (
        "### Pages 1\N{EN DASH}2\n\n# Sheet: Grades\n\n| Name | Mark | Note |\n"
        "| --- | --- | --- |\n| Ali | 9 |\n| Mona | 8 | late |\n\n"
        "_Page 2 joined above:_ # Sheet: Grades (continued)\n\n### Page 3\n\n# Sheet: Other\n\n| A |\n| --- |\n| 1 |"
    )
    assert uncovered(pages, output) == []


def test_a_chunk_starting_mid_sheet_keeps_its_own_heading() -> None:
    pages = pdf(
        "# Sheet: S\n\n| A |\n| --- |\n| 1 |",
        "# Sheet: S (continued)\n\n| A |\n| --- |\n| 2 |",
        "# Sheet: S (continued)\n\n| A |\n| --- |\n| 3 |",
    )
    output = read(pages, "sheet", first=2, last=3)
    assert output.startswith("### Pages 2\N{EN DASH}3\n\n# Sheet: S (continued)")
    assert output.endswith("| 2 |\n| 3 |")


def test_other_kinds_are_unchanged() -> None:
    pages = pdf("# ZIP  listing\n\n| a |", "")
    assert read(pages, "plain") == (
        "### Page 1\n\n# ZIP  listing\n\n| a |\n\n### Page 2\n\n"
        "_(no text on this page)_"
    )


def test_a_long_lecture_stays_lossless() -> None:
    pages = lecture(200)
    for first in range(1, 201, 20):
        chunk = pages[first - 1 : first + 19]
        output = read(pages, "pdf", first, first + 19)
        assert uncovered(chunk, output) == []


# Token budget (T085) ----------------------------------------------------------


def test_tokens_are_estimated_as_characters_over_four() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2
    assert fits_budget("x" * TOKEN_BUDGET * 4)
    assert not fits_budget("x" * (TOKEN_BUDGET * 4 + 1))


def test_a_chunk_never_splits_a_build_group() -> None:
    pages = pdf("Stack\n- push", "Stack\n- push\n- pop", "Queue", "", "Heap")
    file = compact(pages, "slides")
    assert chunk_units(file, 1, 5) == [(1, 2), (3, 3), (4, 4), (5, 5)]
    # Starting inside a group groups only the asked pages, as `render_chunk` does.
    assert chunk_units(file, 2, 3) == [(2, 2), (3, 3)]
    # Word, Excel and text pages are never grouped.
    assert chunk_units(compact(pages, "text"), 1, 3) == [(1, 1), (2, 2), (3, 3)]


def test_plan_chunk_takes_the_longest_run_that_fits() -> None:
    units = [(number, number) for number in range(1, 101)]
    for limit in (1, 2, 3, 7, 64, 99, 100):

        def up_to(first: int, last: int, limit: int = limit) -> bool:
            return last <= limit

        assert plan_chunk(units, up_to) == limit
    assert plan_chunk(units[40:], lambda first, last: last - first < 10) == 50


def test_plan_chunk_returns_an_oversize_first_unit_alone() -> None:
    assert plan_chunk([(1, 3), (4, 4)], lambda first, last: False) == 3


def test_plan_chunks_cover_every_page_once_within_the_budget() -> None:
    pages = pdf(*(f"Topic {n}\n" + f"word{n} " * 100 for n in range(1, 301)))
    file = compact(pages, "pdf")

    def output(first: int, last: int) -> str:
        blocks = render_chunk(file, first, last, view_call, False)
        return compose(*(block.text for block in blocks))

    chunks = plan_chunks(file, 1, 300, lambda f, la: fits_budget(output(f, la)))
    assert len(chunks) > 1
    assert chunks[0][0] == 1
    assert chunks[-1][1] == 300
    for (_, end), (start, _) in itertools.pairwise(chunks):
        assert start == end + 1
    for first, last in chunks:
        assert fits_budget(output(first, last))
    # Each chunk is as long as fits: one more page would not.
    for first, last in chunks[:-1]:
        assert not fits_budget(output(first, last + 1))


@pytest.mark.parametrize(
    ("text", "closing"),
    [
        ("THANK YOU", True),
        ("Questions?", True),
        ("Thank you! Any questions?", True),
        ("Thank you!\nDr. Fake Name\nfake@example.com\n32", True),
        ("Questions\nWhich gate is this?", False),
        ("Question 3: thank you notes", False),
        ("Summary\nThank you for the current through R1", False),
        ("", False),
    ],
)
def test_only_a_slide_that_says_goodbye_is_a_closing_slide(
    text: str, closing: bool
) -> None:
    assert is_closing_slide(text) is closing


OPENING = "Fake Course\nDr. Fake Name\nEng. O. Other"


@pytest.mark.parametrize(
    ("text", "near_end", "closing"),
    [
        ("Questions?\nDr. Fake Name\nEng. O. Other", True, True),
        ("Any Questions?\nDr. Fake Name\nfake@example.com", False, True),
        # Names that aren't on the first page, in the middle: could be a figure's labels.
        ("Questions?\nOther Person", False, False),
        ("Questions?\nOther Person", True, True),
        ("Questions?\nWhich gate is this?", True, False),
        ("Questions?\nCircuit A\nCircuit B", True, False),
        ("Questions?\nR1 = 5 kOhm", True, False),
        ("Dr. Fake Name", True, False),
        ("Questions?\n" + "Fake Name\n" * 30, True, False),
    ],
)
def test_a_page_that_asks_for_questions_beside_names_only_is_a_closing_slide(
    text: str, near_end: bool, closing: bool
) -> None:
    assert ends_with_questions(text, OPENING, near_end) is closing
