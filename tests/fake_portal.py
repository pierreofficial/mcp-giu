"""A fake student portal transport for tests (T088, T096).

`FakePortal` is the fake CMS's NTLM server with the portal's pages: `GET /`
redirects through `/GIUb/Default.aspx` to the student home page. All values are
fake.

`serve_detail_pages()` adds the four pages with a dropdown postback (T096):
course grades, attendance detail, transcript and previous-semester grades. They
follow the structure recorded in `docs/engineering/cms-reference.md` (the
supervised layout check of 2026-12-21) with invented values from
`FakeDetailData`. Each answer carries fresh fake `__VIEWSTATE` /
`__EVENTVALIDATION` values, and a POST is answered only when it is exactly what
a browser's dropdown postback of the page it last served would be: the three
state fields as served, `__EVENTTARGET`, an empty `__EVENTARGUMENT` and the one
dropdown with one of its options. Anything else gets a 500 and is listed in
`rejected_postbacks`.

The transcript page's answer to a study-year choice is a PLACEHOLDER: the live
check only saw the locked page (the dropdown disabled until staff evaluations
are done). T099 must re-check the unlocked layout live and update it.
"""

import base64
import itertools
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from html import escape
from urllib.parse import parse_qsl, urlsplit

import requests
from fake_cms import FAKE_USERNAME, FakeCms, Page, redirect

from giu_cms_mcp.portal.allow_list import STATE_FIELDS, PostbackGrant, normalize_path

PORTAL_DEFAULT_PATH = "/GIUb/Default.aspx"
PORTAL_HOME_PATH = "/GIUb/EXTStudent/Home.aspx"
PORTAL_HOME_HTML = "<html><body><h1>Fake portal home</h1></body></html>"
SCHEDULE_PATH = "/GIUb/EXTStudent/GroupSchedule_m.aspx"
SCHEDULE_HTML = "<html><body><table id='fake-schedule'></table></body></html>"

COURSE_GRADES_PATH = "/GIUb/EXTStudent/CheckGrade_m.aspx"
ATTENDANCE_DETAIL_PATH = "/GIUb/EXTStudent/ClassAttendance_ViewStudentAttendance_b.aspx"
TRANSCRIPT_PATH = "/GIUb/EXTStudent/Transcript_m.aspx"
PREVIOUS_SEMESTER_PATH = "/GIUb/EXTStudent/CheckGradePreviousSemester_m.aspx"

COURSE_TARGET = "ctl00$ContentPlaceHolder1$smCrsLst"
"""The course dropdown of CheckGrade_m.aspx, and step 2 on the previous-semester page."""
ATTENDANCE_TARGET = "DDL_Courses"
STUDY_YEAR_TARGET = "ctl00$ContentPlaceHolder1$stdYrLst"
SEASON_TARGET = "ctl00$ContentPlaceHolder1$ddl_season"

COURSE_PLACEHOLDER = ("", "Choose a Course")
ATTENDANCE_PLACEHOLDER = ("0", "[Choose Course]")
STUDY_YEAR_PLACEHOLDER = ("", "Choose a study year")
SEASON_PLACEHOLDER = ("", "Choose Season")

TRANSCRIPT_LOCKED_MESSAGE = (
    "You have not evaluated the following staff members, to evaluate these Staff "
    "kindly access the 'Evaluate Staff' item from the Home Page or click here: "
    "Fake Lecturer One.Fake Lecturer Two"
)


@dataclass
class FakeGradeRow:
    """One row of a course's grade table: Quiz/Assignment, Element Name, Grade, Prof./Lecturer/TA."""

    kind: str
    element: str
    grade: str
    staff: str


@dataclass
class FakeGradeCourse:
    """A course on CheckGrade_m.aspx (or a past season's course).

    `value` is the 4-digit option value, `label` the option text (shaped like
    the portal's `XXX-XXXXX.Course Name`), `percentage` its midterm row in
    `ContentPlaceHolder1_midDg` (None: no row) and `rows` its grade table.
    """

    value: str
    label: str
    percentage: str | None = None
    rows: list[FakeGradeRow] = field(default_factory=list)


@dataclass
class FakeSession:
    """One row of `DG_StudentCourseAttendance`: Attended or Absent, and the session."""

    attendance: str
    description: str


@dataclass
class FakeAttendanceCourse:
    """A course on the attendance page: 6-digit value, `Season YYYY - CODE NNN - Name` label."""

    value: str
    label: str
    sessions: list[FakeSession] = field(default_factory=list)


@dataclass
class FakeStudyYear:
    """A study year on the transcript page: 2-digit value, `YYYY-YYYY` label.

    `rows` fill the PLACEHOLDER result table (Course, Grade, Credit Hours):
    the real layout is unknown until T099's live re-check.
    """

    value: str
    label: str
    rows: list[tuple[str, str, str]] = field(default_factory=list)
    gpa: str | None = None
    """Shown as `Cumulative GPA: {gpa}` under the table (also a placeholder)."""


@dataclass
class FakeSeason:
    """A season on the previous-semester page: 2-digit value, `Winter YYYY` label."""

    value: str
    label: str
    courses: list[FakeGradeCourse] = field(default_factory=list)


def _default_grade_courses() -> list[FakeGradeCourse]:
    return [
        FakeGradeCourse(
            "9001",
            "FAK-FAKE1.Introduction to Fake Studies",
            "87.5000",
            [
                FakeGradeRow("Quiz", "Quiz 1", "8.5 / 10", "Fake Lecturer One"),
                FakeGradeRow("Assignment", "Assignment 1", "18 / 20", "Fake TA One"),
            ],
        ),
        FakeGradeCourse("9002", "FAK-FAKE2.Applied Make-Believe", "92.125", []),
    ]


def _default_attendance_courses() -> list[FakeAttendanceCourse]:
    return [
        FakeAttendanceCourse(
            "900001",
            "Winter 2026 - FAKE 101 - Introduction to Fake Studies",
            [
                FakeSession(
                    "Attended",
                    "L01 - FAKE 101 - Introduction to Fake Studies L - 1FS P001 "
                    "Practical @2026.10.05 - Regular - Slot1 - 1h",
                ),
                FakeSession(
                    "Absent",
                    "L02 - FAKE 101 - Introduction to Fake Studies L - 1FS P001 "
                    "Practical @2026.10.12 - Regular - Slot1 - 1h",
                ),
            ],
        ),
        FakeAttendanceCourse(
            "900002", "Winter 2026 - FAKE 202 - Applied Make-Believe", []
        ),
    ]


def _default_study_years() -> list[FakeStudyYear]:
    return [
        FakeStudyYear("11", "2024-2025", [("FAKE 101 Fake Course One", "A", "6")]),
        FakeStudyYear("12", "2025-2026", [("FAKE 202 Fake Course Two", "B+", "4")]),
    ]


def _default_seasons() -> list[FakeSeason]:
    return [
        FakeSeason(
            "61",
            "Winter 2025",
            [
                FakeGradeCourse(
                    "8001",
                    "FAK-OLD01.Fake History",
                    None,
                    [FakeGradeRow("Quiz", "Quiz 1", "7 / 10", "Fake Lecturer Two")],
                )
            ],
        ),
        FakeSeason("62", "Summer 2025", []),
    ]


@dataclass
class FakeDetailData:
    """What `serve_detail_pages` shows. Change it before (or between) requests.

    `transcript_locked` serves the transcript dropdown disabled with the
    "evaluate staff first" message (what the live check saw).
    """

    grade_courses: list[FakeGradeCourse] = field(default_factory=_default_grade_courses)
    attendance_courses: list[FakeAttendanceCourse] = field(
        default_factory=_default_attendance_courses
    )
    study_years: list[FakeStudyYear] = field(default_factory=_default_study_years)
    transcript_locked: bool = True
    seasons: list[FakeSeason] = field(default_factory=_default_seasons)
    attendance_warnings: list[tuple[str, str, str, int]] = field(default_factory=list)
    """`DG_AbsenceReport` rows: season label, course code, course name, level."""


@dataclass(frozen=True)
class AcceptedPostback:
    path: str
    target: str
    value: str


@dataclass(frozen=True)
class _ServedForm:
    """The postback form of the last answer for a page."""

    after: str | None
    state: Mapping[str, str]
    options: Mapping[str, frozenset[str]]
    """The enabled dropdowns with a postback, and their option values."""


@dataclass
class _Form:
    state: dict[str, str]
    dropdowns: dict[str, tuple[list[tuple[str, str]], bool]] = field(
        default_factory=dict
    )
    """Each postback dropdown's `(value, text)` options and whether it is disabled."""


class FakePortal(FakeCms):
    """Fake portal transport. Mount it through `PortalClient(transport=...)`."""

    def __init__(self, nt_hash: bytes, username: str = FAKE_USERNAME) -> None:
        super().__init__(nt_hash, username)
        self.pages = {
            "/": redirect(PORTAL_DEFAULT_PATH),
            PORTAL_DEFAULT_PATH: redirect(PORTAL_HOME_PATH),
            PORTAL_HOME_PATH: Page(body=PORTAL_HOME_HTML),
            SCHEDULE_PATH: Page(body=SCHEDULE_HTML),
        }
        self.detail = FakeDetailData()
        self.accepted_postbacks: list[AcceptedPostback] = []
        self.rejected_postbacks: list[str] = []
        """Why each refused POST was refused."""
        self.viewstate_prefix = "/wEPDwUKLTE2"
        """Starts each fake `__VIEWSTATE`; a test can make it look like a button name."""
        self.only_last_form = False
        """Refuse a postback from any form but the page's last one. Off, a form a
        GET served earlier is accepted too, as by a portal whose page state is
        all in the page (T143)."""
        self._served: dict[str, _ServedForm] = {}
        self._get_forms: dict[tuple[str, str], _ServedForm] = {}
        """The form of every GET answer, by path and `__VIEWSTATE`."""
        self._grants: dict[int, PostbackGrant] = {}
        self._counter = itertools.count(1)

    def paths(self) -> list[str]:
        """The path of each request the client sent, without the NTLM handshake legs.

        The first leg of a login carries no NTLM message, like every request
        sent on an authenticated connection, so each request counts once.
        """
        return [
            urlsplit(request.url).path
            for request in self.requests
            if request.ntlm_message_type is None
        ]

    def methods(self) -> list[tuple[str, str]]:
        """`(method, path)` of each request, without the NTLM handshake legs."""
        return [
            (request.method, urlsplit(request.url).path)
            for request in self.requests
            if request.ntlm_message_type is None
        ]

    def serve_detail_pages(self, data: FakeDetailData | None = None) -> FakeDetailData:
        """Answer GETs and dropdown postbacks on the four detail pages from `data`.

        Replaces any `pages` entry for them. Returns the data in use.
        """
        if data is not None:
            self.detail = data
        for path, render in (
            (COURSE_GRADES_PATH, self._course_grades),
            (ATTENDANCE_DETAIL_PATH, self._attendance),
            (TRANSCRIPT_PATH, self._transcript),
            (PREVIOUS_SEMESTER_PATH, self._previous_semester),
        ):
            self.handlers[path] = self._handler(path, render)
        return self.detail

    def grant_for(self, index: int) -> PostbackGrant | None:
        """The postback grant matching the form served before `requests[index]`.

        Built from what this fake served, not by the client's form reader: the
        `fake_portal` fixture checks each recorded POST against it.
        """
        return self._grants.get(index)

    # -- pages --------------------------------------------------------------

    def _handler(
        self,
        path: str,
        render: Callable[[str | None, str | None, str | None], tuple[str, _Form]],
    ) -> Callable[[requests.PreparedRequest], Page]:
        def handle(request: requests.PreparedRequest) -> Page:
            if request.method == "GET":
                body, form = render(None, None, None)
                return self._answer(path, body, form, None)
            if request.method != "POST":
                return Page(status=405)
            served = self._form_posted(path, request)
            index = len(self.requests) - 1
            if served is not None:
                self._grants[index] = PostbackGrant(
                    page=normalize_path(path) or "",
                    after=served.after,
                    state=dict(served.state),
                    options=dict(served.options),
                )
            problem, target, value = self._check_postback(served, request)
            if self.only_last_form and served is not self._served.get(path):
                problem = "not the last form served"
            if problem is not None:
                self.rejected_postbacks.append(problem)
                return Page(status=500, body="Fake portal: unexpected postback")
            assert target is not None and value is not None
            self.accepted_postbacks.append(AcceptedPostback(path, target, value))
            body, form = render(target, value, self._previous_choice(path))
            return self._answer(path, body, form, target)

        return handle

    def _form_posted(
        self, path: str, request: requests.PreparedRequest
    ) -> _ServedForm | None:
        """The served form `request` posts back: an earlier GET's, or the last one."""
        raw = request.body
        text = raw.decode() if isinstance(raw, bytes) else (raw or "")
        state = dict(parse_qsl(text)).get("__VIEWSTATE", "")
        return self._get_forms.get((path, state)) or self._served.get(path)

    def _check_postback(
        self, served: _ServedForm | None, request: requests.PreparedRequest
    ) -> tuple[str | None, str | None, str | None]:
        if served is None:
            return "no page served before the POST", None, None
        if request.headers.get("Content-Type") != "application/x-www-form-urlencoded":
            return "not a form body", None, None
        raw = request.body
        text = raw.decode() if isinstance(raw, bytes) else (raw or "")
        try:
            pairs = parse_qsl(text, keep_blank_values=True, strict_parsing=True)
        except ValueError:
            return "unreadable body", None, None
        fields = dict(pairs)
        target = fields.get("__EVENTTARGET", "")
        if len(fields) != len(pairs):
            return "a field sent twice", None, None
        if target not in served.options:
            return f"no enabled dropdown {target!r}", None, None
        expected = {*STATE_FIELDS, "__EVENTTARGET", "__EVENTARGUMENT", target}
        if set(fields) != expected:
            extra = sorted(set(fields) ^ expected)
            return f"fields other than a dropdown postback: {extra}", None, None
        if fields["__EVENTARGUMENT"] != "":
            return "non-empty __EVENTARGUMENT", None, None
        if any(fields[name] != served.state[name] for name in STATE_FIELDS):
            return "state fields not as served", None, None
        if fields[target] not in served.options[target]:
            return f"{fields[target]!r} is not an option", None, None
        return None, target, fields[target]

    def _previous_choice(self, path: str) -> str | None:
        """The season chosen by the last step-1 postback on `path`, for step 2."""
        for postback in reversed(self.accepted_postbacks):
            if postback.path == path and postback.target == SEASON_TARGET:
                return postback.value
        return None

    def _answer(self, path: str, body: str, form: _Form, after: str | None) -> Page:
        self._served[path] = _ServedForm(
            after=after,
            state=form.state,
            options={
                name: frozenset(value for value, _ in options)
                for name, (options, disabled) in form.dropdowns.items()
                if not disabled
            },
        )
        if after is None:
            self._get_forms[path, form.state["__VIEWSTATE"]] = self._served[path]
        return Page(body=body, headers={"Content-Type": "text/html; charset=utf-8"})

    def _new_state(self) -> dict[str, str]:
        n = next(self._counter)
        viewstate = (
            self.viewstate_prefix
            + base64.b64encode(f"fake-viewstate-{n}".encode()).decode()
        )
        validation = (
            "/wEdAA" + base64.b64encode(f"fake-validation-{n}".encode()).decode()
        )
        return {
            "__VIEWSTATE": viewstate,
            "__VIEWSTATEGENERATOR": "FA4E0001",
            "__EVENTVALIDATION": validation,
        }

    def _course_grades(
        self, target: str | None, value: str | None, _previous: str | None
    ) -> tuple[str, _Form]:
        courses = self.detail.grade_courses
        form = _Form(self._new_state())
        options = [COURSE_PLACEHOLDER, *((c.value, c.label) for c in courses)]
        form.dropdowns[COURSE_TARGET] = (options, False)
        chosen = next((c for c in courses if c.value == value), None)
        body = (
            "<table id='Table2'><tr><td colspan='2'><table><tbody><tr><td>"
            "<p></p><h4>Course:</h4>"
            + _select(COURSE_TARGET, "ContentPlaceHolder1_smCrsLst", options, value)
            + "</td></tr>"
            + (_grade_table(chosen) if chosen is not None else "")
            + "</tbody></table></td></tr></table>"
            + "<p></p><h4>Mid-Term Results</h4>"
            + _midterm_table(courses)
            + "<span id='ContentPlaceHolder1_countLbl'></span>"
        )
        return _document("CheckGrade_m.aspx", form, body, last_focus=True), form

    def _attendance(
        self, target: str | None, value: str | None, _previous: str | None
    ) -> tuple[str, _Form]:
        courses = self.detail.attendance_courses
        form = _Form(self._new_state())
        options = [ATTENDANCE_PLACEHOLDER, *((c.value, c.label) for c in courses)]
        form.dropdowns[ATTENDANCE_TARGET] = (options, False)
        chosen = next((c for c in courses if c.value == value), None)
        detail = ""
        if chosen is not None:
            rows = "".join(
                "<tr style='color:Black;background-color:#DEDFDE;'>"
                f"<td>{number}</td><td>{escape(s.attendance)}</td>"
                f"<td>{escape(s.description)}</td></tr>"
                for number, s in enumerate(chosen.sessions, start=1)
            )
            detail = (
                "<table cellspacing='1' cellpadding='3' id='DG_StudentCourseAttendance'>"
                "<tr style='color:#E7E7FF;background-color:#4A3C8C;font-weight:bold;'>"
                "<td>RowNumber</td><td>Attendance</td><td>SessionDsc</td></tr>"
                + rows
                + "</table>"
            )
        body = (
            "<span id='lbl_title'>Class Attendance</span>"
            "<input type='hidden' name='H_AlertText' id='H_AlertText' value='' />"
            "<table cellspacing='1' cellpadding='3' id='DG_AbsenceReport'>"
            "<tr style='color:#E7E7FF;background-color:#4A3C8C;font-weight:bold;'>"
            "<td>SettingsTitle</td><td>Code</td><td>Name</td><td>AbsenceLevel</td></tr>"
            + "".join(
                f"<tr><td>{escape(season)}</td><td>{escape(code)}</td>"
                f"<td>{escape(name)}</td><td>{level}</td></tr>"
                for season, code, name, level in self.detail.attendance_warnings
            )
            + "</table>"
            + _select(ATTENDANCE_TARGET, "DDL_Courses", options, value)
            + detail
        )
        return (
            _document("ClassAttendance_ViewStudentAttendance_b.aspx", form, body, True),
            form,
        )

    def _transcript(
        self, target: str | None, value: str | None, _previous: str | None
    ) -> tuple[str, _Form]:
        years = self.detail.study_years
        locked = self.detail.transcript_locked
        form = _Form(self._new_state())
        options = [STUDY_YEAR_PLACEHOLDER, *((y.value, y.label) for y in years)]
        form.dropdowns[STUDY_YEAR_TARGET] = (options, locked)
        chosen = next((y for y in years if y.value == value), None)
        result = ""
        if chosen is not None and not locked:
            # PLACEHOLDER layout (T099 re-checks it live).
            rows = "".join(
                f"<tr><td>{escape(course)}</td><td>{escape(grade)}</td>"
                f"<td>{escape(hours)}</td></tr>"
                for course, grade, hours in chosen.rows
            )
            result = (
                "<table id='ContentPlaceHolder1_transcriptGrid'>"
                "<tr><td>Course</td><td>Grade</td><td>Credit Hours</td></tr>"
                + rows
                + "</table>"
            )
            if chosen.gpa is not None:
                result += (
                    "<span id='ContentPlaceHolder1_gpaLbl'>"
                    f"Cumulative GPA: {escape(chosen.gpa)}</span>"
                )
        message = escape(TRANSCRIPT_LOCKED_MESSAGE) if locked else ""
        body = (
            "<input type='hidden' name='ctl00$ContentPlaceHolder1$hdnStdAppSsnId' "
            "id='ContentPlaceHolder1_hdnStdAppSsnId' value='424242' />"
            "<input type='hidden' name='ctl00$ContentPlaceHolder1$hdnFirstChecks' "
            "id='ContentPlaceHolder1_hdnFirstChecks' value='0' />"
            "<table id='ContentPlaceHolder1_choiceTbl'><tr><td>"
            + _select(
                STUDY_YEAR_TARGET,
                "ContentPlaceHolder1_stdYrLst",
                options,
                value,
                disabled=locked,
            )
            + "</td></tr><tr id='ContentPlaceHolder1_declareTR'><td>"
            "<span id='ContentPlaceHolder1_lblAction'></span></td></tr></table>"
            f"<span id='ContentPlaceHolder1_msgLbl'>{message}</span>"
            "<span id='ContentPlaceHolder1_msgLbl2'></span>"
            "<span id='ContentPlaceHolder1_Label1'></span>" + result
        )
        return _document("Transcript_m.aspx", form, body, last_focus=False), form

    def _previous_semester(
        self, target: str | None, value: str | None, previous: str | None
    ) -> tuple[str, _Form]:
        seasons = self.detail.seasons
        form = _Form(self._new_state())
        season_value = value if target == SEASON_TARGET else None
        if target == COURSE_TARGET:
            season_value = previous
        season = next((s for s in seasons if s.value == season_value), None)
        season_options = [SEASON_PLACEHOLDER, *((s.value, s.label) for s in seasons)]
        form.dropdowns[SEASON_TARGET] = (season_options, False)
        course_options: list[tuple[str, str]] = []
        if season is not None:
            course_options = [
                COURSE_PLACEHOLDER,
                *((c.value, c.label) for c in season.courses),
            ]
            form.dropdowns[COURSE_TARGET] = (course_options, False)
        course_value = value if target == COURSE_TARGET else None
        chosen = None
        if season is not None:
            chosen = next((c for c in season.courses if c.value == course_value), None)
        after_season = ""
        if season is not None:
            after_season = (
                "<span id='ContentPlaceHolder1_stdNmLbl'>Fake Student</span>"
                "<span id='ContentPlaceHolder1_countLbl'></span>"
                + _midterm_table(season.courses)
            )
        body = (
            "<table id='Table2'><tr><td colspan='2'><table><tbody><tr><td>"
            "<h4>Season:</h4>"
            + _select(
                SEASON_TARGET,
                "ContentPlaceHolder1_ddl_season",
                season_options,
                season_value,
            )
            + "<h4>Course:</h4>"
            + _select(
                COURSE_TARGET,
                "ContentPlaceHolder1_smCrsLst",
                course_options,
                course_value,
            )
            + "</td></tr>"
            + (_grade_table(chosen) if chosen is not None else "")
            + "</tbody></table></td></tr></table>"
            + after_season
        )
        return (
            _document("CheckGradePreviousSemester_m.aspx", form, body, last_focus=True),
            form,
        )


def _document(page: str, form: _Form, body: str, last_focus: bool) -> str:
    """A page in the portal's WebForms shell, with every hidden field a real one has."""
    state = form.state
    hidden = [
        ("__EVENTTARGET", ""),
        ("__EVENTARGUMENT", ""),
        *([("__LASTFOCUS", "")] if last_focus else []),
        ("__VIEWSTATE", state["__VIEWSTATE"]),
        ("__VIEWSTATEGENERATOR", state["__VIEWSTATEGENERATOR"]),
        ("__PREVIOUSPAGE", "fake-previous-page"),
        ("__EVENTVALIDATION", state["__EVENTVALIDATION"]),
    ]
    inputs = "".join(
        f"<input type='hidden' name='{name}' id='{name}' value='{escape(value)}' />"
        for name, value in hidden
    )
    return (
        "<!DOCTYPE html><html><head><title>GIU</title></head><body>"
        "<!-- Synthetic page: the portal's structure with invented values. -->"
        f"<form method='post' action='./{page}' id='form1'>{inputs}"
        "<div id='navbar'>Fake Student [FAKE0001]</div>"
        f"{body}"
        "<input type='submit' name='ctl00$ContentPlaceHolder1$fakeBtn' value='Fake button' />"
        "</form></body></html>"
    )


def _select(
    name: str,
    element_id: str,
    options: list[tuple[str, str]],
    selected: str | None,
    *,
    disabled: bool = False,
) -> str:
    chosen = selected if selected is not None else (options[0][0] if options else None)
    selected_attribute = ' selected="selected"'
    items = "".join(
        f"<option{selected_attribute if value == chosen else ''} "
        f"value='{escape(value)}'>{escape(text)}</option>"
        for value, text in options
    )
    lock = " disabled='disabled' class='aspNetDisabled'" if disabled else ""
    onchange = (
        f"javascript:setTimeout('__doPostBack(\\'{name}\\',\\'\\')', 0)"
        if not disabled
        else ""
    )
    return (
        f"<select name='{name}' onchange=\"{onchange}\" id='{element_id}'{lock}>"
        f"{items}</select>"
    )


def _grade_table(course: FakeGradeCourse) -> str:
    rows = "".join(
        f"<tr><td>{escape(r.kind)}</td><td>{escape(r.element)}</td>"
        f"<td>{escape(r.grade)}</td><td>{escape(r.staff)}</td></tr>"
        for r in course.rows
    )
    return (
        "<tr id='ContentPlaceHolder1_nttTr'><td colspan='2'><table border='1'>"
        "<tr><td><strong>Quiz/Assignment</strong></td><td><strong>Element Name</strong></td>"
        "<td><strong>Grade</strong></td><td><strong>Prof./Lecturer/TA</strong></td></tr>"
        + rows
        + "</table></td></tr>"
    )


def _midterm_table(courses: list[FakeGradeCourse]) -> str:
    rows = "".join(
        f"<tr><td>{escape(c.label)} - Fake Faculty</td>"
        f"<td style='font-weight:bold;'>{escape(c.percentage)}</td></tr>"
        for c in courses
        if c.percentage is not None
    )
    return (
        "<table id='ContentPlaceHolder1_midDg'>"
        "<tr style='color:White;background-color:DimGray;font-weight:bold;'>"
        "<td>Course</td><td>Percentage</td></tr>" + rows + "</table>"
    )
