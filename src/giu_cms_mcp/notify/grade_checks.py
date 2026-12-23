"""Grade notifications: midterms, transcript, course grades (T121, P13 R13-R16).

Each check reads the same portal pages as the grade tools (T093, T097, T099)
through their parsers and read-only postbacks, and says only that something is
out: a grade, percentage, GPA or rank is never put in a message or a log (R16).
The one exception (T136): a student who sent `/grades on` gets the new midterm
or course grade (`Item.value`) after the message, as a spoiler; it is still
never logged or stored. The transcript always says only that it was updated.
What was seen is kept only as an HMAC fingerprint (`NotifyHasher`, D18), keyed
per student and category, so two students with the same grade store different
values.

- Midterms: one GET of `CheckGrade_m.aspx`; a course whose percentage appears
  is news.
- Course grades: every course in one portal session, a GET and a postback per
  course; a grade row whose grade appears or changes is news. A row not graded
  yet shows only the maximum ("/ 40") and is skipped (`is_grade`, T141). Above
  `COURSE_GRADES_SLOW_AFTER` students the cadence slows to 12 hours.
- Transcript: the latest study year; a change anywhere in its result table is
  news. While evaluations lock it, one message per lock says how many are
  pending.

The round runs these only for students with grade access (`notify.round`).
"""

import asyncio
import re
from collections import Counter
from collections.abc import Mapping, MutableMapping, Sequence
from datetime import timedelta
from typing import Final

from bs4 import BeautifulSoup, Tag
from sqlalchemy import Engine, func, select

from giu_cms_mcp.notify.checks import Check, Item, Sessions
from giu_cms_mcp.notify.messages import course_title, render
from giu_cms_mcp.notify.settings import Cadence
from giu_cms_mcp.parsers.course_grades import (
    COURSE_GRADES_PATH,
    COURSE_LIST_TARGET,
    parse_course_grades,
)
from giu_cms_mcp.parsers.midterm_results import (
    MIDTERM_RESULTS_PATH,
    parse_midterm_results,
)
from giu_cms_mcp.parsers.transcript import (
    STUDY_YEAR_TARGET,
    latest_year,
    parse_transcript,
)
from giu_cms_mcp.portal.client import (
    TRANSCRIPT_PATH,
    Chooser,
    PortalClient,
    PortalSelectionLocked,
)
from giu_cms_mcp.portal.forms import Option, read_postback_form
from giu_cms_mcp.store.notifications import Category, Upstream, notify_schedule

# Values a name could carry: "17.25/20", "8 / 10", "93%", "93 %", "1.37" (R16, T121 step 8).
_VALUE = re.compile(r"\d+(?:\.\d+)?\s*(?:/\s*(?:\d+(?:\.\d+)?)?|%)|\d+\.\d+")
_EMPTY_BRACKETS = re.compile(r"\(\s*\)|\[\s*\]")
_LOOSE_PUNCTUATION = re.compile(r"\s*[-:,;/|]\s*$|^\s*[-:,;/|]\s*")
_SPACES = re.compile(r"\s+")

# The start of the label part that names the course: "ICS501 Software Project I",
# "CSEN 401 Lab", "CSE-40100.Lab". Upper case only, so "Fall 2026" isn't a code; a
# number that is part of a value ("CSEN 8/10") isn't one either.
_COURSE_CODE = re.compile(
    r"([A-Z]{2,}[ -]?\d{2,}[A-Za-z]?)\b(?!\s*[/%]|\.\d)[\s.:]*(.*)", re.DOTALL
)
# "Question1", as the portal writes it.
_JOINED_NUMBER = re.compile(r"(?<=[A-Za-z]{3})(?=\d)")
_GENERIC_ELEMENTS = frozenset({"total grade", "total", "grade"})

LOCK_MESSAGE_ID: Final = "ContentPlaceHolder1_msgLbl"
# The lock message lists the staff to evaluate after "click here:", joined by "."
# with no space ("Name One.Name Two"); "Dr. Name" keeps its dot.
_NAME_SEPARATOR = re.compile(r"\.(?=\S)|[\n,;]")

COURSE_GRADES_SLOW_AFTER = 1800
"""Above this many students with course grades on, the cadence slows (T121 step 3)."""
SLOW_COURSE_GRADES = timedelta(hours=12)


def without_values(text: str) -> str:
    """`text` with anything shaped like a grade cut out, e.g. "Quiz 3 (17.25/20)"
    becomes "Quiz 3"."""
    cut = _VALUE.sub(" ", text)
    cut = _EMPTY_BRACKETS.sub(" ", cut)
    cut = _SPACES.sub(" ", cut).strip()
    previous = None
    while previous != cut:
        previous = cut
        cut = _LOOSE_PUNCTUATION.sub("", cut).strip()
    return cut


def course_name(label: str) -> str:
    """The course in the portal's label, as `course_title` shows it, with values
    cut: "GIU-Cairo.Faculty - Program 5th - ICS501 Software Project I" is
    "Software Project I (ICS501)". A label with no course code gives its last
    part."""
    parts = [part.strip() for part in label.split(" - ")]
    for number, part in enumerate(parts):
        match = _COURSE_CODE.match(part)
        if match is None:
            continue
        code, name = match.groups()
        if not name and number + 1 < len(parts):
            name = parts[number + 1]
        return course_title(without_values(name), code)
    return course_title(without_values(parts[-1]), "")


def is_grade(cell: str) -> bool:
    """Whether a Grade cell holds a grade: a number before the slash ("0 / 20"),
    or, with no slash, a number or a letter grade. "/ 40" is an item that isn't
    graded yet."""
    grade, slash, _ = cell.partition("/")
    if slash:
        return any(char.isdigit() for char in grade)
    return any(char.isalnum() for char in grade)


def item_name(kind: str, element: str) -> str:
    """What a grade row is for, e.g. "Quiz 3" or "Quiz 3, Question 1", with values
    cut; "" when the row says nothing useful. `kind` is the Quiz/Assignment cell,
    carried down from the group's first row."""
    kind, element = (
        _JOINED_NUMBER.sub(" ", without_values(cell)) for cell in (kind, element)
    )
    if element.lower() in _GENERIC_ELEMENTS:
        return kind
    if not kind or _has_words(element, kind):
        return element
    if not element or _has_words(kind, element):
        return kind
    return f"{kind}, {element}"


def _has_words(text: str, words: str) -> bool:
    """Whether `text` contains `words` whole: "Quiz 10" doesn't contain "Quiz 1"."""
    return bool(re.search(rf"(?<!\w){re.escape(words)}(?!\w)", text, re.IGNORECASE))


class _Nothing(Exception):
    """The dropdown offers nothing to choose: nothing to read."""


class MidtermsCheck:
    """P13 R13: "📝 Midterm grade is out" and the course."""

    category: str = Category.MIDTERMS
    upstream = Upstream.PORTAL

    async def fetch(self, sessions: Sessions) -> Sequence[Item]:
        client = await sessions.portal()
        html = await _get(client, MIDTERM_RESULTS_PATH)
        items = []
        for result in parse_midterm_results(html):
            if result.percentage is None:
                continue
            course = course_name(result.course)
            percentage = format(result.percentage.normalize(), "f")
            items.append(
                Item(
                    key=(result.course,),
                    seen=(percentage,),
                    message=render("midterm_out", course=course),
                    course=course,
                    label="Midterm grade is out",
                    value=f"{percentage}%",
                    value_name="Midterm",
                )
            )
        return items


class CourseGradesCheck:
    """P13 R15: "📝 New grade", the course and the item, for every course in one
    session."""

    category: str = Category.COURSE_GRADES
    upstream = Upstream.PORTAL

    async def fetch(self, sessions: Sessions) -> Sequence[Item]:
        client = await sessions.portal()
        courses: list[Option] = []

        def first(options: Sequence[Option]) -> str:
            courses.extend(o for o in options if o.value.strip() and o.text)
            if not courses:
                raise _Nothing
            return courses[0].value

        try:
            html = await _select(client, COURSE_GRADES_PATH, COURSE_LIST_TARGET, first)
        except _Nothing:
            return []
        items = self._items(courses[0], html)
        for option in courses[1:]:
            html = await _select(
                client, COURSE_GRADES_PATH, COURSE_LIST_TARGET, option.value
            )
            items.extend(self._items(option, html))
        return items

    @staticmethod
    def _items(option: Option, html: str) -> list[Item]:
        course = course_name(option.text)
        seen: Counter[tuple[str, str]] = Counter()
        items = []
        kind = ""
        for row in parse_course_grades(html, option.value):
            # Only the first row of a group names the quiz; the rest are blank.
            kind = row.kind.strip() or kind
            occurrence = seen[(row.kind, row.element)]
            seen[(row.kind, row.element)] += 1
            if not is_grade(row.grade):
                continue
            name = item_name(kind, row.element)
            message = (
                render("course_grade_new", course=course, item=name)
                if name
                else render("course_grade_out", course=course)
            )
            items.append(
                Item(
                    key=(option.text, row.kind, row.element, str(occurrence)),
                    seen=(row.grade,),
                    message=message,
                    course=course,
                    label=(
                        render("course_grade_line", item=name) if name else "New grade"
                    ),
                    value=row.grade,
                    value_name=name or "Grade",
                )
            )
        return items


class TranscriptCheck:
    """P13 R14: "🎓 Your transcript was updated.", and one message per lock:
    "🔒 Your transcript is locked until you finish 2 evaluations"."""

    category: str = Category.TRANSCRIPT
    upstream = Upstream.PORTAL

    async def fetch(self, sessions: Sessions) -> Sequence[Item]:
        client = await sessions.portal()
        chosen: list[Option] = []

        def latest(options: Sequence[Option]) -> str:
            option = latest_year(options)
            if option is None:
                raise _Nothing
            chosen.append(option)
            return option.value

        try:
            html = await _select(client, TRANSCRIPT_PATH, STUDY_YEAR_TARGET, latest)
        except PortalSelectionLocked:
            return [await self._locked(client)]
        except _Nothing:
            return [_open_item()]
        (year,) = chosen
        page = parse_transcript(html, year_value=year.value)
        items = [_open_item()]
        if page.courses or page.gpas:
            seen = (
                year.text,
                *(f"{c.course}|{c.grade}|{c.credit_hours}" for c in page.courses),
                *(f"{g.label}|{g.value}" for g in page.gpas),
            )
            items.append(
                Item(
                    key=("result",),
                    seen=seen,
                    message=render("transcript_updated"),
                    label="Your transcript was updated",
                )
            )
        return items

    @staticmethod
    async def _locked(client: PortalClient) -> Item:
        html = await _get(client, TRANSCRIPT_PATH)
        names = pending_evaluations(html)
        form = read_postback_form(TRANSCRIPT_PATH, html, after=None)
        latest = latest_year(form.dropdowns.get(STUDY_YEAR_TARGET, ()))
        count = len(names)
        if count == 0:
            evaluations = "your pending evaluations"
        else:
            evaluations = f"{count} evaluation{'s' if count != 1 else ''}"
        return Item(
            key=("lock",),
            seen=("locked",),
            message=render("transcript_locked", evaluations=evaluations),
            label=render("transcript_locked_line", evaluations=evaluations),
            # One message per lock: a later lock (another year, other staff) is
            # another event; the count going down while locked is not news.
            event=("lock", latest.text if latest else "", *sorted(names)),
        )


def _open_item() -> Item:
    """The transcript is open: recorded, never sent, so the next lock is news."""
    return Item(key=("lock",), seen=("open",), message="", silent=True)


def pending_evaluations(html: str) -> list[str]:
    """The staff names the transcript's lock message lists ([] if none can be read)."""
    soup = BeautifulSoup(html, "lxml")
    label = soup.find(id=LOCK_MESSAGE_ID)
    if not isinstance(label, Tag):
        return []
    text = label.get_text("\n").strip()
    if ":" not in text:
        return []
    listed = text.rsplit(":", 1)[1]
    return [name for part in _NAME_SEPARATOR.split(listed) if (name := part.strip())]


async def _get(client: PortalClient, path: str) -> str:
    response = await client.aget(path)
    try:
        return response.text
    finally:
        response.close()


async def _select(
    client: PortalClient, path: str, target: str, value: str | Chooser
) -> str:
    response = await client.aselect(path, target, value)
    try:
        return response.text
    finally:
        response.close()


def grade_checks() -> dict[str, Check]:
    """The three grade categories' checks, for `registered_checks`."""
    return {
        Category.MIDTERMS: MidtermsCheck(),
        Category.TRANSCRIPT: TranscriptCheck(),
        Category.COURSE_GRADES: CourseGradesCheck(),
    }


def course_grades_cadence(students: int, base: Cadence) -> Cadence:
    """`base`, or 12 hours above `COURSE_GRADES_SLOW_AFTER` students (step 3)."""
    if students > COURSE_GRADES_SLOW_AFTER:
        return Cadence(max(base.normal, SLOW_COURSE_GRADES), base.fast)
    return base


def count_course_grades_students(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(
            connection.execute(
                select(func.count()).where(
                    notify_schedule.c.category == Category.COURSE_GRADES
                )
            ).scalar_one()
        )


async def adjust_course_grades_cadence(
    engine: Engine, cadences: MutableMapping[str, Cadence], base: Mapping[str, Cadence]
) -> None:
    """Set the course-grades cadence in `cadences` from how many students have it."""
    if Category.COURSE_GRADES not in base:
        return
    students = await asyncio.to_thread(count_course_grades_students, engine)
    cadences[Category.COURSE_GRADES] = course_grades_cadence(
        students, base[Category.COURSE_GRADES]
    )
