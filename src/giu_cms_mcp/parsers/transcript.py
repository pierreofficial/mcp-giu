"""Parse the portal's transcript page (`Transcript_m.aspx`, T099).

The page has one dropdown, `ctl00$ContentPlaceHolder1$stdYrLst`: a placeholder
option with an empty value, then one option per study year (a 2-digit value and
a `YYYY-YYYY` label). Choosing a year is a read-only postback (T096). While the
student has staff evaluations pending, the dropdown is disabled and nothing can
be chosen; the portal client raises `PortalSelectionLocked` then.

The answer to a year choice is NOT live-verified: the supervised check of
2026-12-21 only saw the locked page. This parser follows the PLACEHOLDER layout
of `tests/fake_portal.py` and docs/engineering/cms-reference.md: the dropdown
with the chosen year selected, a `ContentPlaceHolder1_transcriptGrid` table
whose header row has **Course**, **Grade** and **Credit Hours** (found by text),
and the GPA as `... GPA: <number>` in a `ContentPlaceHolder1_*` label, read only
when the page shows it. Anything else raises `LayoutChanged`, so the live
re-check (open in T099) is prompted by the first unlocked transcript.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

from giu_cms_mcp.parsers.course_table import text
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.portal.forms import Option

PAGE = "portal transcript"
STUDY_YEAR_TARGET = "ctl00$ContentPlaceHolder1$stdYrLst"

_TABLE_ID = "ContentPlaceHolder1_transcriptGrid"
_LABEL_ID = re.compile(r"^ContentPlaceHolder1_")
_COURSE = "Course"
_GRADE = "Grade"
_CREDIT_HOURS = "Credit Hours"
_YEAR = re.compile(r"^(\d{4})-(\d{4})$")
_SHORT_YEAR = re.compile(r"^(\d{2})(\d{2})-(\d{2})$")
_GPA = re.compile(r"((?:[A-Za-z]+\s+)?GPA)\s*:?\s*(\d+(?:\.\d+)?)(?![\d.])")
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")


@dataclass(frozen=True)
class TranscriptCourse:
    """One course row of a study year, as the portal shows it."""

    course: str
    grade: str
    """"" when the cell is empty."""
    credit_hours: str
    """A number as shown, or ""."""


@dataclass(frozen=True)
class Gpa:
    """A GPA the page shows, for example `Cumulative GPA` and `1.7`."""

    label: str
    value: str


@dataclass(frozen=True)
class TranscriptPage:
    """The chosen study year's courses and the GPAs the page shows."""

    courses: tuple[TranscriptCourse, ...]
    gpas: tuple[Gpa, ...]


def study_years(options: Iterable[Option]) -> list[Option]:
    """The dropdown's study years, without the placeholder, in the portal's order.

    Raises `LayoutChanged` when a label isn't a `YYYY-YYYY` year.
    """
    years = [option for option in options if option.value.strip()]
    for option in years:
        match = _YEAR.match(option.text)
        if match is None or int(match[2]) != int(match[1]) + 1:
            raise LayoutChanged(PAGE)
    return years


def latest_year(options: Sequence[Option]) -> Option | None:
    """The latest study year of the dropdown, or None if it lists none (T099 Q1)."""
    years = study_years(options)
    return max(years, key=lambda option: option.text, default=None)


def find_year(options: Sequence[Option], year: str) -> Option | None:
    """The study year the student asked for: `2024-2025`, `2024/2025` or `2024-25`."""
    wanted = normalize_year(year)
    return next((o for o in study_years(options) if o.text == wanted), None)


def normalize_year(year: str) -> str:
    """`2024 / 25` → `2024-2025`; anything else is returned folded, unmatched."""
    folded = re.sub(r"\s+", "", year).replace("/", "-")
    folded = folded.replace("\N{EN DASH}", "-").replace("\N{EM DASH}", "-")
    short = _SHORT_YEAR.match(folded)
    if short is not None:
        folded = f"{short[1]}{short[2]}-{short[1]}{short[3]}"
    return folded


def parse_transcript(html: str, *, year_value: str) -> TranscriptPage:
    """The page the portal answers with after `year_value` was chosen.

    Raises `LayoutChanged` when the page doesn't have the expected structure,
    including when the dropdown doesn't show `year_value` as chosen.
    """
    soup = BeautifulSoup(html, "lxml")
    if _selected_year(soup) != year_value:
        raise LayoutChanged(PAGE)
    table = soup.find("table", id=_TABLE_ID)
    if not isinstance(table, Tag):
        raise LayoutChanged(PAGE)
    return TranscriptPage(courses=tuple(_courses(table)), gpas=tuple(_gpas(soup)))


def _selected_year(soup: BeautifulSoup) -> str | None:
    dropdown = soup.find("select", attrs={"name": STUDY_YEAR_TARGET})
    if not isinstance(dropdown, Tag):
        return None
    selected = [
        option for option in dropdown.find_all("option") if option.has_attr("selected")
    ]
    if len(selected) != 1:
        return None
    value = selected[0].get("value")
    return value if isinstance(value, str) else None


def _courses(table: Tag) -> list[TranscriptCourse]:
    rows = table.find_all("tr")
    if not rows:
        raise LayoutChanged(PAGE)
    headers = [text(cell) for cell in rows[0].find_all(["th", "td"])]
    if any(headers.count(name) != 1 for name in (_COURSE, _GRADE, _CREDIT_HOURS)):
        raise LayoutChanged(PAGE)
    course = headers.index(_COURSE)
    grade = headers.index(_GRADE)
    hours = headers.index(_CREDIT_HOURS)
    courses = []
    for row in rows[1:]:
        cells = [text(cell) for cell in row.find_all(["th", "td"])]
        if len(cells) != len(headers) or not cells[course]:
            raise LayoutChanged(PAGE)
        if cells[hours] and not (
            cells[hours].isascii() and _NUMBER.match(cells[hours])
        ):
            raise LayoutChanged(PAGE)
        courses.append(TranscriptCourse(cells[course], cells[grade], cells[hours]))
    return courses


def _gpas(soup: BeautifulSoup) -> list[Gpa]:
    """Every `... GPA: <number>` in the page's labels; a GPA without a number is a change."""
    gpas: list[Gpa] = []
    for label in soup.find_all(["span", "label"], id=_LABEL_ID):
        content = text(label)
        if "GPA" not in content.upper():
            continue
        found = [
            Gpa(" ".join(match[1].split()), match[2])
            for match in _GPA.finditer(content)
            if match[2].isascii()
        ]
        if not found:
            raise LayoutChanged(PAGE)
        gpas.extend(found)
    return gpas
