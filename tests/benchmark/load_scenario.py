"""The load test's scenario (T102): fake courses, files, students and their calls.

Everything comes from the seed and the sizes, so the same arguments give the same
calls in the same order. Names, titles and file text are synthetic. `fake_for`
puts a student's pages and files on their own `FakeCms`; the CMS host is never
contacted.
"""

import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

import pymupdf
from fake_cms import FakeCms, Page
from generated_files import (
    FakeHeading,
    FakePage,
    FakeSheet,
    FakeSlide,
    make_docx,
    make_pdf,
    make_pptx,
    make_xlsx,
    make_zip,
)
from tool_harness import HTML, fixture

from giu_cms_mcp.cms.nt_hash import md4
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.course_page import course_page_path
from giu_cms_mcp.parsers.home import HOME_PATH

SEASON = 70
FIRST_COURSE = 3001
COURSES_PER_STUDENT = 2
FILES_PER_WEEK = 3
SCANNED_PER_COURSE = 2
CACHED_PER_COURSE = 4
FIRST_WEEK = date(2026, 9, 7)
WARMUP_NUMBER = 0

Kind = Literal["scanned", "pdf", "long_pdf", "pptx", "docx", "xlsx", "zip"]
ReadKind = Literal["cached", "first"]
# After the 2 scanned PDFs, a course's files cycle through these kinds.
KIND_CYCLE: tuple[Kind, ...] = ("pdf", "pptx", "docx", "long_pdf", "xlsx", "zip")
# First-time reads take scanned PDFs first, then Office files, then the rest.
FIRST_TIME_ORDER: tuple[Kind, ...] = (
    "scanned",
    "pptx",
    "docx",
    "xlsx",
    "long_pdf",
    "pdf",
    "zip",
)
EXTENSIONS: Mapping[Kind, str] = {
    "scanned": "pdf",
    "pdf": "pdf",
    "long_pdf": "pdf",
    "pptx": "pptx",
    "docx": "docx",
    "xlsx": "xlsx",
    "zip": "zip",
}
TYPE_LABELS: Mapping[Kind, str] = {
    "scanned": "Lecture slides",
    "pdf": "Lecture slides",
    "long_pdf": "Lecture notes",
    "pptx": "Lecture slides",
    "docx": "Assignment",
    "xlsx": "Grades",
    "zip": "Project",
}


@dataclass(frozen=True)
class Sizes:
    """How big the scenario is. The defaults are the owner's (T102 Q1)."""

    students: int = 20
    courses: int = 4
    files_per_course: int = 18
    reads: int = 3
    spread: float = 240.0
    seed: int = 102
    scanned_pages: int = 6
    long_pages: int = 45

    def __post_init__(self) -> None:
        if self.students < 1 or self.reads < 1:
            raise ValueError("Need at least one student and one read each.")
        if self.courses < COURSES_PER_STUDENT:
            raise ValueError(f"Need at least {COURSES_PER_STUDENT} courses.")
        if self.files_per_course < SCANNED_PER_COURSE + CACHED_PER_COURSE + 1:
            raise ValueError("Too few files per course for the scenario.")


@dataclass(frozen=True)
class CourseFile:
    course: int
    index: int
    kind: Kind
    week_id: int
    week: date

    @property
    def content_id(self) -> int:
        return self.course * 100 + self.index

    @property
    def ext(self) -> str:
        return EXTENSIONS[self.kind]

    @property
    def path(self) -> str:
        stamp = f"{self.week:%Y%m%d}{self.index:02d}0000"
        name = f"GIU_{self.course}_{SEASON}_{self.week_id}_{stamp}"
        return f"/Uploads/{SEASON}/{self.course}/{self.week_id}/{name}.{self.ext}"

    @property
    def title(self) -> str:
        """The item's synthetic title, which the report must never show."""
        return f"Loaditem {self.course} {self.index}"

    @property
    def marker(self) -> str:
        """A word only in this file's text, which the report must never show."""
        return f"loadword{self.course}x{self.index}"


@dataclass(frozen=True)
class Call:
    """One planned tool call. `read` says whether a `read_file` is cached or first."""

    tool: str
    arguments: Mapping[str, int | str]
    read: ReadKind | None = None


@dataclass(frozen=True)
class Student:
    number: int
    courses: tuple[int, ...]
    arrival: float
    """Seconds after the start of the run when the student connects."""
    calls: tuple[Call, ...]
    pauses: tuple[float, ...]
    """Seconds to wait before each call (thinking time)."""


@dataclass(frozen=True)
class Plan:
    sizes: Sizes
    courses: tuple[int, ...]
    files: tuple[CourseFile, ...]
    students: tuple[Student, ...]
    warm: tuple[CourseFile, ...]
    """The files read before the measured run, so that later reads are cached."""
    first_time: tuple[CourseFile, ...]

    def file(self, content_id: int) -> CourseFile:
        for item in self.files:
            if item.content_id == content_id:
                return item
        raise KeyError(content_id)


def password_for(number: int) -> str:
    return f"Fake-Load-{number:02d}!"


def nt_hash_for(number: int) -> bytes:
    return md4(password_for(number).encode("utf-16-le"))


def username_for(number: int) -> str:
    """Student `number`'s fake CMS username; number 0 is the warm-up account."""
    return "fake.warmup" if number == WARMUP_NUMBER else f"fake.student{number:02d}"


def course_files(sizes: Sizes, course: int) -> tuple[CourseFile, ...]:
    """The course's files: 2 scanned PDFs, then `KIND_CYCLE` repeated, 3 a week."""
    weeks = -(-sizes.files_per_course // FILES_PER_WEEK)
    found = []
    for index in range(sizes.files_per_course):
        kind: Kind
        if index < SCANNED_PER_COURSE:
            kind = "scanned"
        else:
            kind = KIND_CYCLE[(index - SCANNED_PER_COURSE) % len(KIND_CYCLE)]
        week_number = index // FILES_PER_WEEK
        found.append(
            CourseFile(
                course=course,
                index=index + 1,
                kind=kind,
                week_id=course * 10 + week_number,
                week=FIRST_WEEK + timedelta(weeks=weeks - 1 - week_number),
            )
        )
    return tuple(found)


def make_plan(sizes: Sizes) -> Plan:
    """The scenario for `sizes`, the same for the same seed.

    Each student takes 2 courses: one by their number, so every course has
    students, and one at random, so courses are shared. Even-numbered students
    round their reads towards cached reads and odd ones towards first-time reads,
    so the run is about half and half. Cached reads pick from the last 4 files of
    a course, which the warm-up reads first; first-time reads take each course's
    other files once each, scanned PDFs first, then Office files.
    """
    rng = random.Random(sizes.seed)
    courses = tuple(FIRST_COURSE + n for n in range(sizes.courses))
    by_course = {course: course_files(sizes, course) for course in courses}
    cached_pool = {course: by_course[course][-CACHED_PER_COURSE:] for course in courses}
    fresh = {
        course: sorted(
            by_course[course][:-CACHED_PER_COURSE],
            key=lambda item: (FIRST_TIME_ORDER.index(item.kind), item.index),
        )
        for course in courses
    }

    arrivals = sorted(rng.uniform(0, sizes.spread) for _ in range(sizes.students))
    order = list(range(1, sizes.students + 1))
    rng.shuffle(order)
    students = []
    first_time: list[CourseFile] = []
    for slot, number in enumerate(order):
        home = courses[(number - 1) % len(courses)]
        other = rng.choice([course for course in courses if course != home])
        taken = (min(home, other), max(home, other))
        cached = sizes.reads // 2 + (sizes.reads % 2 if number % 2 == 0 else 0)
        reads: list[Call] = []
        for _ in range(cached):
            item = rng.choice([f for course in taken for f in cached_pool[course]])
            reads.append(read_call(item, "cached"))
        for _ in range(sizes.reads - cached):
            course = max(taken, key=lambda c: (len(fresh[c]), rng.random()))
            if not fresh[course]:
                raise ValueError("Too few files for the first-time reads.")
            item = fresh[course].pop(0)
            first_time.append(item)
            reads.append(read_call(item, "first"))
        rng.shuffle(reads)
        calls = (
            Call("list_courses", {}),
            *(Call("get_course", {"course": c, "season": SEASON}) for c in taken),
            *reads,
        )
        pauses = (0.0, *(round(rng.uniform(1, 5), 2) for _ in calls[1:]))
        students.append(
            Student(
                number=number,
                courses=taken,
                arrival=round(arrivals[slot], 2),
                calls=calls,
                pauses=pauses,
            )
        )
    students.sort(key=lambda student: student.number)
    return Plan(
        sizes=sizes,
        courses=courses,
        files=tuple(item for course in courses for item in by_course[course]),
        students=tuple(students),
        warm=tuple(item for course in courses for item in cached_pool[course]),
        first_time=tuple(first_time),
    )


def read_call(item: CourseFile, read: ReadKind) -> Call:
    arguments = {"contentId": item.content_id, "course": item.course, "season": SEASON}
    return Call("read_file", arguments, read)


# The CMS pages and files ----------------------------------------------------


def file_bytes(sizes: Sizes, item: CourseFile) -> bytes:
    """The file's content: synthetic text holding its marker word."""
    rng = random.Random(f"{sizes.seed}:{item.course}:{item.index}")
    words = ("alpha", "beta", "gamma", "delta", "sigma", "omega", "kappa", "theta")

    def line(n: int) -> str:
        return " ".join(rng.choice(words) for _ in range(n))

    mark = item.marker
    match item.kind:
        case "scanned":
            raw = make_pdf(
                [
                    FakePage(f"{mark} scan {page} {line(4)}", scanned=True)
                    for page in range(1, sizes.scanned_pages + 1)
                ]
            )
            # The generator stores page images raw (6.5 MB a page); compressing
            # them gives a scan-sized file without holding 300 MB in memory.
            with pymupdf.open(stream=raw, filetype="pdf") as document:
                compressed: bytes = document.tobytes(garbage=3, deflate=True)
            return compressed
        case "pdf":
            return make_pdf([FakePage(f"{mark} {n} {line(12)}") for n in range(1, 9)])
        case "long_pdf":
            return make_pdf(
                [
                    FakePage(f"{mark} {page} {line(12)}")
                    for page in range(1, sizes.long_pages + 1)
                ]
            )
        case "pptx":
            return make_pptx(
                [
                    FakeSlide(f"{mark} {slide}", texts=[line(10), line(8)])
                    for slide in range(1, 13)
                ]
            )
        case "docx":
            return make_docx(
                [FakeHeading(f"{mark} task"), *(line(20) for _ in range(12))]
            )
        case "xlsx":
            rows: list[list[str | int]] = [["Item", "Score"]]
            rows += [[f"{mark} {n}", n * 3] for n in range(1, 31)]
            return make_xlsx([FakeSheet("Sheet1", rows)])
        case "zip":
            return make_zip(
                [
                    ("README.txt", f"{mark} {line(30)}".encode()),
                    ("src/main.py", f"# {mark}\nprint({line(3)!r})\n".encode()),
                ]
            )


def course_name(course: int) -> tuple[str, str]:
    """The course's synthetic code and name, which the report must never show."""
    n = course - FIRST_COURSE + 1
    return f"LOAD {n:03d}", f"Loadcourse Number {n}"


def home_page(courses: Sequence[int]) -> str:
    """The home page fixture listing `courses` as the current ones."""
    rows = "".join(
        '\n        <tr><td><input type="submit" value="View" /></td>'
        f"<td>(|{code}|) {name} ({course})</td><td>Active</td>"
        f"<td>Example Season 2026</td><td>{course}</td><td>{SEASON}</td></tr>"
        for course in courses
        for code, name in [course_name(course)]
    )
    body = _with_sidebar(fixture("normal", page="home"), courses)
    return _with_rows(body, "GridViewcourses", rows)


def all_courses_page(courses: Sequence[int]) -> str:
    """The all-courses fixture with `courses` as season 70's."""
    rows = "".join(
        '\n            <tr><td><input type="submit" value="View" /></td>'
        f"<td>(|{code}|) {name} ({course})</td><td>Active</td>"
        f"<td>{course}</td><td>{SEASON}</td></tr>"
        for course in courses
        for code, name in [course_name(course)]
    )
    body = _with_sidebar(fixture("normal", page="all_courses"), courses)
    return _with_rows(body, "GridView1_1", rows)


def _with_sidebar(body: str, courses: Sequence[int]) -> str:
    links = "".join(
        f'\n          <li><a href="/apps/student/CourseViewStn.aspx?id={course}'
        f'&amp;sid={SEASON}"><i class="metismenu-icon"></i>(|{code}|) {name}</a></li>'
        for course in courses
        for code, name in [course_name(course)]
    )
    return _replace_once(r"(Courses</a>\s*<ul>).*?(\s*</ul>)", links, body)


def _with_rows(body: str, table_id: str, rows: str) -> str:
    return _replace_once(
        rf'({table_id}">\s*<tr><th.*?</tr>).*?(\s*</table>)', rows, body
    )


def _replace_once(pattern: str, inner: str, body: str) -> str:
    replaced, count = re.subn(
        pattern, lambda m: m[1] + inner + m[2], body, count=1, flags=re.DOTALL
    )
    if count != 1:
        raise ValueError(f"The fixture has changed: no match for {pattern!r}")
    return replaced


def course_page(course: int, files: Sequence[CourseFile]) -> str:
    """The normal course page fixture as `course`, its weeks holding `files`."""
    body = fixture("normal", page="course_page")
    start = body.index('<div class="card mb-5 weeksdata"')
    end = body.rindex("\n            </div>\n          </div>\n        </div>")
    head, tail = body[:start], body[end:]
    code, name = course_name(course)
    weeks: dict[date, list[CourseFile]] = {}
    for item in files:
        weeks.setdefault(item.week, []).append(item)
    cards = "\n".join(
        _week_card(week, items) for week, items in sorted(weeks.items(), reverse=True)
    )
    head = head.replace("CSEN 401", code).replace("Example Programming Lab", name)
    head = head.replace("2617", str(course))
    head = _replace_once(r'(Labeltotalweeks">)[0-9]+(<)', str(len(weeks)), head)
    return head + cards + tail


def _week_card(week: date, items: Sequence[CourseFile]) -> str:
    contents = "\n".join(
        _content_card(number, item) for number, item in enumerate(items, start=1)
    )
    return f"""<div class="card mb-5 weeksdata" data-id="" data-username="">
                <div class="card-header" style="height:100%">
                  <div class="col-lg-6 col-md-6 col-sm-12">
                    <h2 class="text-big">Week: {week:%Y-%m-%d}</h2>
                  </div>
                </div>
                <div class="p-3">
                  <div style="display:none;">
                    <div><strong>Announcement</strong></div>
                    <p class="m-2 p2"></p>
                  </div>
                  <div>
                    <div><strong>Description</strong></div>
                    <p class="m-2 p2">Synthetic week</p>
                  </div>
                  <div>
                    <strong><span>Content</span></strong>
{contents}
                  </div>
                </div>
              </div>
"""


def _content_card(number: int, item: CourseFile) -> str:
    cid = item.content_id
    label = TYPE_LABELS[item.kind]
    link = (
        f'<a href="{item.path}" id="download" download '
        f'class="btn btn-primary contentbtn" data-contentid="{cid}" '
        'data-seen="yes">Download Content</a>'
    )
    video = (
        '<input id="" type="button" value="Watch Video" '
        f'class="btn btn-primary vodbutton contentbtn" data-url="{item.path}" '
        'data-toggle="modal" data-target="#vod" style="display:none;" '
        f'data-contentid="{cid}" data-seen="yes" />'
    )
    return f"""                    <div class="card mb-2"><div class="card-body">
                      <div id="content{cid}"><strong>{number} - {item.title}</strong> ({label})</div>
                      <div></div>
                      <div><div>
                        {link}
                        {video}
                      </div></div>
                    </div></div>"""


@dataclass(frozen=True)
class Site:
    """Every page and file of the scenario, built once and shared by all fakes."""

    homes: Mapping[int, Page]
    all_courses: Mapping[int, Page]
    course_pages: Mapping[int, Page]
    files: Mapping[CourseFile, Page]


def enrolment(plan: Plan) -> dict[int, tuple[int, ...]]:
    """Each account's courses; the warm-up account takes them all."""
    taken = {student.number: student.courses for student in plan.students}
    taken[WARMUP_NUMBER] = plan.courses
    return taken


def build_site(plan: Plan) -> Site:
    taken = enrolment(plan)
    return Site(
        homes={n: Page(body=home_page(c), headers=HTML) for n, c in taken.items()},
        all_courses={
            n: Page(body=all_courses_page(c), headers=HTML) for n, c in taken.items()
        },
        course_pages={
            course: Page(
                body=course_page(
                    course, [item for item in plan.files if item.course == course]
                ),
                headers=HTML,
            )
            for course in plan.courses
        },
        files={item: Page(body=file_bytes(plan.sizes, item)) for item in plan.files},
    )


def fake_for(
    site: Site,
    number: int,
    courses: Sequence[int],
    *,
    response_delay: float,
    login_delay: float,
) -> FakeCms:
    """Account `number`'s fake CMS, serving its home page and `courses`."""
    cms = FakeCms(
        nt_hash_for(number),
        username_for(number),
        response_delay=response_delay,
        login_delay=login_delay,
    )
    cms.pages[HOME_PATH] = site.homes[number]
    cms.pages[ALL_COURSES_PATH] = site.all_courses[number]
    for course in courses:
        cms.pages[course_page_path(course, SEASON)] = site.course_pages[course]
    for item, page in site.files.items():
        if item.course in courses:
            cms.pages[item.path] = page
    return cms
