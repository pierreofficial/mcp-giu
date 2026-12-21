"""The reading benchmark's lossless check and output parsing (T083)."""

from benchmark.lossless import coverage, header_footer_lines
from benchmark.measure import parse_call, zip_listing_paths

HEADER = "CSEN 000 – Example Course"
TOPICS = ("Arrays", "Loops", "Recursion", "Sorting", "Graphs")


def _pages(count: int) -> list[str]:
    return [
        f"{HEADER}\n{TOPICS[page - 1]} in Java\nDr. Example · Page {page} of {count}"
        for page in range(1, count + 1)
    ]


def test_every_line_found_is_complete() -> None:
    pages = _pages(3)
    result = coverage([pages], "\n\n".join(pages))
    assert result.complete
    assert (result.lines, result.lines_found) == (9, 9)


def test_one_dropped_line_is_not_complete() -> None:
    pages = _pages(3)
    output = "\n\n".join(pages).replace("Loops in Java\n", "")
    result = coverage([pages], output)
    assert not result.complete
    assert result.missing == ("Loops in Java",)


def test_whitespace_and_trailing_empty_cells_do_not_count() -> None:
    stored = ["A  line\twith   spaces\n| a | b |  |  |"]
    result = coverage([stored], "A line with spaces | a | b |")
    assert result.complete


def test_a_grouped_footer_matches_with_its_digits_masked() -> None:
    pages = _pages(5)
    output = "\n".join(
        [HEADER, *(f"{topic} in Java" for topic in TOPICS)]
        + ["Dr. Example · Page 1 of 5"]
    )
    assert coverage([pages], output).complete


def test_a_repeated_body_line_is_never_masked() -> None:
    pages = [
        f"{HEADER}\nIntro {page}\nExample: sort the list\nMore {page}\nEnd {page}"
        for page in range(1, 6)
    ]
    assert not any(line == 2 for _, line in header_footer_lines(pages))
    output = "\n".join(pages).replace("Example: sort the list", "Example: sort #")
    assert not coverage([pages], output).complete


def test_markers_count_only_those_stored() -> None:
    result = coverage(
        [["fact0001 and fact0002"]], "fact0001", ["fact0001", "fact0002", "fact0003"]
    )
    assert (result.markers, result.markers_found) == (2, 1)


def test_next_call_and_zip_listing_are_parsed() -> None:
    footer = (
        "Showing pages 1–20 of 40. Next: "
        '`read_file(course=2617, season=70, contentId=6001, pages="21-40")`'
    )
    assert parse_call(footer) == {
        "course": 2617,
        "season": 70,
        "contentId": 6001,
        "pages": "21-40",
    }
    listing = (
        "# ZIP listing: 3 files\n"
        "| Path | Size | Pages | Status |\n"
        "|---|---|---|---|\n"
        "| lab/a\\|b.py | 1 KB | 1 | read |\n"
        "| lab/image.png | 2 KB | - | skipped |\n"
        "| lab/sheet.pdf | 9 KB | 2 | read |"
    )
    assert zip_listing_paths(listing) == ["lab/a|b.py", "lab/sheet.pdf"]
