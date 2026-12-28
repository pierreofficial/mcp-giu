"""Isolation between students (T050, P08, D06): two students on one hosted server,
each with their own fake CMS account, call every tool. Neither may ever see the
other's cache, announcement history, search results, files or sync state.

Both students take course 2617 in season 70, so their cache keys, history rows and
sync scopes are the same and only the user ID tells them apart. Each account's
pages say its own marker word where the fixtures say "Example", and item 5001
links a different PDF. Student A also takes course 2618; student B takes 2620
instead. In each case one student calls a tool, then the other calls it with the
same arguments: the answer must be the caller's own, read from their own account.
The student archive is shared, so `search_archive` must find only the archive
files of the caller's own courses. Each student links their own Telegram chat, and
the Telegram tools only ever show or change the caller's own link and settings.

The tools are those `create_server` registers: a tool without a case here fails
`test_every_registered_tool_has_an_isolation_case`.
"""

import asyncio
import json
import re
import secrets
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus
from uuid import UUID, uuid4

import pytest
from archive_rows import add_archive_file
from cryptography.hazmat.primitives.asymmetric import rsa
from fake_cms import FakeCms, Page
from fake_cms import redirect as redirect_to
from fake_portal import (
    COURSE_GRADES_PATH,
    PREVIOUS_SEMESTER_PATH,
    SCHEDULE_PATH,
    TRANSCRIPT_PATH,
    FakeDetailData,
    FakeGradeCourse,
    FakeGradeRow,
    FakePortal,
    FakeSeason,
    FakeStudyYear,
)
from file_reading import PDF_URL, FakeClock, reader
from generated_files import FakePage, make_pdf
from mcp.types import CallToolResult
from sqlalchemy import Engine, insert, select, text, update
from tool_harness import (
    CMS,
    HTML,
    FakeCredentialSource,
    call,
    call_and_load,
    fixture,
    page_requests,
)
from tool_harness import text as result_text

from giu_cms_mcp.auth.notifier_vault import NotifierPublicKey
from giu_cms_mcp.auth.telegram_link import TelegramNotifications
from giu_cms_mcp.cms.allow_list import check_request
from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.nt_hash import md4, nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, SessionPool
from giu_cms_mcp.config import Secret
from giu_cms_mcp.notify.bot import BotCommands, BotUpdate
from giu_cms_mcp.notify.copy_key import LocalKeyUnwrapper, open_copy
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.attendance_detail import ATTENDANCE_DETAIL_PATH
from giu_cms_mcp.parsers.attendance_warnings import ATTENDANCE_WARNINGS_PATH
from giu_cms_mcp.parsers.chat import (
    GET_ALL_POSTS_PATH,
    GET_OLDER_POSTS_PATH,
    chat_page_path,
)
from giu_cms_mcp.parsers.course_page import course_page_path
from giu_cms_mcp.parsers.home import HOME_PATH
from giu_cms_mcp.parsers.midterm_results import MIDTERM_RESULTS_PATH
from giu_cms_mcp.parsers.notification import notification_path
from giu_cms_mcp.parsers.notifications import NOTIFICATIONS_PATH
from giu_cms_mcp.parsers.portal_evaluations import COURSE_PATH as EVALUATE_COURSE_PATH
from giu_cms_mcp.parsers.portal_evaluations import STAFF_PATH as EVALUATE_STAFF_PATH
from giu_cms_mcp.portal import allow_list as portal_allow_list
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.server import GiuServer, create_server
from giu_cms_mcp.store.access import FileAccess, FileLink
from giu_cms_mcp.store.announcements import AnnouncementHistory
from giu_cms_mcp.store.archive_search import ArchiveSearch
from giu_cms_mcp.store.cache import UserCache
from giu_cms_mcp.store.grade_access import MIDTERM_RESULTS_KEY, GradeAccess
from giu_cms_mcp.store.notifications import (
    NotifyState,
    get_notification_settings,
    load_copy,
    telegram_link_codes,
    telegram_links,
)
from giu_cms_mcp.store.reader import FileReader
from giu_cms_mcp.store.search import SearchIndex
from giu_cms_mcp.store.sync import SyncStateStore, sync_state
from giu_cms_mcp.store.vault import users
from giu_cms_mcp.store.volume import FileStore
from giu_cms_mcp.tools import overview
from giu_cms_mcp.tools import sync as sync_tool
from giu_cms_mcp.tools.portal_service_status import SERVICES
from giu_cms_mcp.user_context import AccessStore

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)
JSON = {"Content-Type": "application/json; charset=utf-8"}
SHARED = 2617
SEASON = 70
COURSE = {"course": SHARED, "season": SEASON}
NOTIFICATION = 50123
B_PDF_URL = PDF_URL.replace("120000.pdf", "120001.pdf")
NOT_ON_PAGE = "**Error `not_found`:** That file link is not on"
CHANGED = "Changed since you last looked"
ARCHIVE_WORD = "archiveword"
PORTAL_FIXTURES = Path(__file__).parents[1] / "fixtures" / "portal"
NOTIFIER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)

COVERED: set[str] = set()


def covers[F: Callable[..., object]](*tools: str) -> Callable[[F], F]:
    """Mark a test as an isolation case of `tools`."""

    def mark(test: F) -> F:
        COVERED.update(tools)
        return test

    return mark


@dataclass
class Student:
    """A student's account on their own fake CMS. Every page they are served says
    `marker` where the fixtures say "Example"."""

    marker: str
    other_course: int
    pdf_url: str
    user_id: str = ""
    username: str = field(init=False)
    password: str = field(init=False)
    cms: FakeCms = field(init=False)
    portal: FakePortal = field(init=False)

    def __post_init__(self) -> None:
        self.username = f"{self.marker.lower()}.student"
        self.password = f"Fake-{secrets.token_hex(8)}!"
        self.cms = FakeCms(md4(self.password.encode("utf-16-le")), self.username)
        self.portal = FakePortal(md4(self.password.encode("utf-16-le")), self.username)

    @property
    def notes(self) -> str:
        """A word only in this student's PDF."""
        return f"{self.marker}notes"

    @property
    def lab(self) -> str:
        """Course 2617's row in this student's sync table, up to its page cell."""
        return f"| CSEN 401 \N{EN DASH} {self.marker} Programming Lab | 2617 | 70 |"

    def personal(self, body: str) -> str:
        body = body.replace("Example", self.marker)
        if self.other_course != 2618:
            body = body.replace("2618", str(self.other_course))
            body = body.replace("MATH 000", "ASTR 000")
        return body

    def serve(self, home: str = "normal") -> None:
        """Serve every page the tools read. `home` is the home page fixture:
        "normal" for list_courses, "unseen_normal" for overview."""
        pages = self.cms.pages
        for path, name, page in (
            (ALL_COURSES_PATH, "normal", "all_courses"),
            (HOME_PATH, home, "home"),
            (NOTIFICATIONS_PATH, "normal", "notifications"),
            (notification_path(NOTIFICATION), "normal", "notification"),
            (chat_page_path(SHARED, SEASON), "page", "chat"),
        ):
            pages[path] = html(self.personal(fixture(name, page=page)))
        for course_id in (SHARED, self.other_course):
            self.serve_course(course_id)
        pages[self.pdf_url] = Page(
            body=make_pdf([FakePage(f"Private lecture {self.notes}")])
        )
        message = f"{self.marker} private chat message"
        self.cms.handlers[GET_ALL_POSTS_PATH] = lambda _: answer(post_html(1, message))
        self.cms.handlers[GET_OLDER_POSTS_PATH] = lambda _: answer("End")
        self.serve_portal()

    def serve_portal(self) -> None:
        """Serve the portal pages the tools read, with this student's marker."""
        warnings = (PORTAL_FIXTURES / "attendance" / "levels.html").read_text(
            encoding="utf-8"
        )
        self.portal.pages[ATTENDANCE_WARNINGS_PATH] = html(
            warnings.replace("Fake Course One", f"{self.marker} Course One")
        )
        timetable = (PORTAL_FIXTURES / "schedule" / "week.html").read_text(
            encoding="utf-8"
        )
        self.portal.pages[SCHEDULE_PATH] = html(
            timetable.replace("Fake Programming", f"{self.marker} Programming")
        )
        results = (PORTAL_FIXTURES / "midterm_results" / "results.html").read_text(
            encoding="utf-8"
        )
        self.portal.pages[MIDTERM_RESULTS_PATH] = html(
            results.replace("Fake Studies", f"{self.marker} Studies")
        )
        for path, name in (
            (EVALUATE_STAFF_PATH, "staff_pending"),
            (EVALUATE_COURSE_PATH, "course_pending"),
        ):
            evaluations = (PORTAL_FIXTURES / "evaluations" / f"{name}.html").read_text(
                encoding="utf-8"
            )
            self.portal.pages[path] = html(evaluations.replace("Example", self.marker))

    def serve_course(
        self,
        course_id: int = SHARED,
        announcements: str = "normal",
        pdf_url: str | None = None,
    ) -> None:
        """Serve the normal course page as `course_id` in season 70, with the
        `announcements` fixture as its announcements block and item 5001 linking
        `pdf_url` (this student's PDF if not given)."""
        body = fixture("normal", page="course_page")
        old = re.search(r'HiddenFieldcourseid" value="([0-9]+)"', body)
        assert old is not None
        body = body.replace(f"({old[1]})", f"({course_id})")
        body = re.sub(
            r'(HiddenFieldcourseid" value=")[0-9]+"', rf'\g<1>{course_id}"', body
        )
        block = fixture(announcements, page="announcements")
        body = re.sub(
            r'(content_desc">).*?(\n\s*</div>)',
            lambda m: m[1] + block + m[2],
            body,
            count=1,
            flags=re.DOTALL,
        )
        body = body.replace(PDF_URL, pdf_url or self.pdf_url)
        self.cms.pages[course_page_path(course_id, SEASON)] = html(self.personal(body))

    def requests_to(self, path: str) -> int:
        return page_requests(self.cms).count(f"{CMS}{path}")


def html(body: str) -> Page:
    return Page(body=body, headers=HTML)


def answer(d: str) -> Page:
    return Page(body=json.dumps({"d": d}), headers=JSON)


def post_html(post_id: int, message: str) -> str:
    """One chat post, as `GetallPosts` returns it."""
    return (
        "<div class='chat-box-wrapper'>"
        f"<div class='maincardchat' data-id='{post_id}' id='M{post_id}'>"
        "<div class='chat-box-wrapper'><div>"
        f"<small class='opacity-6'>Student {post_id}</small>"
        f"<div class='chat-box' id='C{post_id}'>{message}</div>"
        "<small class='opacity-6'><i class='fa fa-calendar-alt mr-1'></i>"
        "12/2/2026 1:01:00 PM</small>"
        "</div></div></div></div>"
    )


class Students:
    """The hosted server's credential source: each student's own account."""

    def __init__(self, *students: Student) -> None:
        self._by_id = {s.user_id: s for s in students}

    async def credentials(self, user_id: str) -> CmsCredentials:
        student = self._by_id[user_id]
        return CmsCredentials(
            Secret(student.username), nt_hash_from_password(Secret(student.password))
        )

    async def mark_invalid(self, user_id: str) -> None:
        raise AssertionError(f"a fake password was rejected for {user_id}")


class NeverRecords(FileAccess):
    """File access whose course page fetches are never recorded."""

    def record(self, user_id: str, links: Sequence[FileLink]) -> None:
        pass


@dataclass
class World:
    """Students A and B on one server with the production Postgres stores."""

    a: Student
    b: Student
    engine: Engine
    file_reader: FileReader
    cache: UserCache
    history: AnnouncementHistory
    search_index: SearchIndex
    sync_state: SyncStateStore
    caller: list[str] = field(default_factory=lambda: [""])
    server: GiuServer = field(init=False)

    def __post_init__(self) -> None:
        self.server = self.make_server(FileAccess(self.engine))

    def make_server(self, file_access: AccessStore) -> GiuServer:
        transports = {s.username: s.cms for s in (self.a, self.b)}
        portals = {s.username: s.portal for s in (self.a, self.b)}

        def client(credentials: CmsCredentials) -> CmsClient:
            transport = transports[credentials.username.get_secret_value()]
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=transport
            )

        def portal(credentials: CmsCredentials) -> PortalClient:
            transport = portals[credentials.username.get_secret_value()]
            return PortalClient(
                credentials.username, credentials.nt_hash, transport=transport
            )

        return create_server(
            Students(self.a, self.b),
            lambda _: self.caller[0],
            pool_factory=lambda source: SessionPool(
                source, client_factory=client, portal_client_factory=portal
            ),
            file_reader=self.file_reader,
            cache=self.cache,
            file_access=file_access,
            history=self.history,
            search_index=self.search_index,
            sync_state=self.sync_state,
            load_courses=True,
            archive_search=ArchiveSearch(self.engine),
            grade_access=GradeAccess(self.engine),
            notifications=TelegramNotifications(
                self.engine,
                NotifierPublicKey(version="v1", key=NOTIFIER_KEY.public_key()),
                "@mcpuni_bot",
                clock=lambda: T0,
            ),
        )

    def call(self, student: Student, tool: str, **arguments: Any) -> CallToolResult:
        self.caller[0] = student.user_id
        return call(self.server, tool, **arguments)

    def own(self, student: Student, tool: str, **arguments: Any) -> str:
        """The tool's answer for `student`, which must be theirs and only theirs."""
        result = self.call(student, tool, **arguments)
        body = result_text(result)
        assert not result.is_error, body
        assert student.marker in body, body
        assert self.other(student).marker not in body, body
        return body

    def other(self, student: Student) -> Student:
        return self.b if student is self.a else self.a


def add_user(engine: Engine) -> str:
    user_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
            )
        )
    return str(user_id)


@pytest.fixture
def world(migrated_engine: Engine, tmp_path: Path) -> Iterator[World]:
    engine = migrated_engine
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
        connection.execute(
            text("TRUNCATE archive_entries, jobs, file_pages, files RESTART IDENTITY")
        )
    a = Student("Aldebaran", 2618, PDF_URL)
    b = Student("Betelgeuse", 2620, B_PDF_URL)
    for student in (a, b):
        student.user_id = add_user(engine)
        student.serve()
    store = FileStore(tmp_path / "files")
    yield World(
        a,
        b,
        engine,
        reader(engine, store, FakeClock(engine, store)),
        UserCache(engine),
        AnnouncementHistory(engine),
        SearchIndex(engine),
        SyncStateStore(engine),
    )
    # Every request either student's session sent is one the CMS allow-list permits.
    for student in (a, b):
        for recorded in student.cms.requests:
            check_request(
                recorded.method,
                recorded.url,
                body=recorded.body,
                headers=recorded.headers,
            )
        for index, recorded in enumerate(student.portal.requests):
            portal_allow_list.check_request(
                recorded.method,
                recorded.url,
                body=recorded.body,
                headers=recorded.headers,
                postback=student.portal.grant_for(index),
            )


@pytest.fixture(params=["A first", "B first"])
def pair(world: World, request: pytest.FixtureRequest) -> tuple[Student, Student]:
    """(first, second): who calls first, in each order."""
    if request.param == "A first":
        return world.a, world.b
    return world.b, world.a


def test_every_registered_tool_has_an_isolation_case() -> None:
    server = create_server(FakeCredentialSource(), lambda _: "unused")
    registered = {tool.name for tool in asyncio.run(server.list_tools())}

    assert registered == COVERED


@covers("list_courses")
def test_list_courses(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    world.own(first, "list_courses")

    body = world.own(second, "list_courses")

    # Read from the second student's own account, not the first one's cache.
    assert second.requests_to(HOME_PATH) == 1
    assert f"| {first.other_course} |" not in body
    assert f"| {second.other_course} |" in body


@covers("get_course")
def test_get_course(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    path = course_page_path(SHARED, SEASON)
    world.own(first, "get_course", **COURSE)

    body = world.own(second, "get_course", **COURSE)

    assert second.requests_to(path) == 1
    assert first.pdf_url.rsplit("/", 1)[1] not in body
    assert second.pdf_url.rsplit("/", 1)[1] in body


@covers("get_course")
def test_a_course_of_the_other_student_is_not_found(
    world: World, pair: tuple[Student, Student]
) -> None:
    first, second = pair
    world.own(first, "get_course", course=first.other_course, season=SEASON)

    result = world.call(second, "get_course", course=first.other_course, season=SEASON)

    assert result.is_error
    assert "**Error `not_found`:**" in result_text(result)
    assert first.marker not in result_text(result)
    assert second.requests_to(course_page_path(first.other_course, SEASON)) == 0


@covers("get_announcements")
def test_announcement_history(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    world.own(first, "get_announcements", **COURSE)
    # The first student's course page changes; their fresh read stores the edit.
    first.serve_course(announcements="edited")
    world.own(first, "get_course", refresh=True, **COURSE)

    # The second student reads the same course for the first time: there is
    # nothing of theirs to compare with, and nothing of the first one's history.
    one = world.own(second, "get_announcements", **COURSE)
    every = world.own(second, "get_announcements")
    second.serve_course(announcements="edited")
    second_changed = world.own(second, "get_announcements", refresh=True, **COURSE)
    first_changed = world.own(first, "get_announcements", **COURSE)

    assert "Change tracking starts now" in one
    assert CHANGED not in one
    assert CHANGED not in every
    assert f"- Dr. {second.marker} row: Monday → Wednesday\n" in second_changed
    assert f"- Dr. {first.marker} row: Monday → Wednesday\n" in first_changed


@covers("overview")
def test_overview(
    world: World, pair: tuple[Student, Student], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(overview, "today", lambda: date(2026, 12, 20))
    first, second = pair
    for student in (first, second):
        student.serve(home="unseen_normal")
    world.own(first, "overview")
    first.serve_course(announcements="edited")
    world.own(first, "get_course", refresh=True, **COURSE)

    second_first = world.own(second, "overview")
    first_changed = world.own(first, "overview", refresh=True)

    assert second.requests_to(NOTIFICATIONS_PATH) == 1
    assert second.requests_to(HOME_PATH) == 1
    assert "_Change tracking starts now:" in second_first
    assert CHANGED not in second_first
    assert f"`courseId: {first.other_course}`" not in second_first
    assert f"`courseId: {second.other_course}`" in second_first
    assert f"- Dr. {first.marker} row: Monday → Wednesday\n" in first_changed


@covers("get_notifications", "get_notification")
def test_notifications(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    world.own(first, "get_notifications")
    world.own(first, "get_notification", id=NOTIFICATION)

    listed = world.own(second, "get_notifications")
    world.own(second, "get_notification", id=NOTIFICATION)

    assert second.requests_to(NOTIFICATIONS_PATH) == 1
    assert second.requests_to(notification_path(NOTIFICATION)) == 1
    assert f"{first.other_course}" not in listed


@covers("get_group_chat")
def test_get_group_chat(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    world.own(first, "get_group_chat", **COURSE)

    body = world.own(second, "get_group_chat", **COURSE)

    assert f"{second.marker} private chat message" in body
    assert second.requests_to(chat_page_path(SHARED, SEASON)) == 1


@covers("read_file", "view_page")
def test_each_student_reads_their_own_file(
    world: World, pair: tuple[Student, Student]
) -> None:
    first, second = pair
    assert first.notes in world.own(first, "read_file", contentId=5001, **COURSE)

    body = world.own(second, "read_file", contentId=5001, **COURSE)
    page = world.call(second, "view_page", page=1, contentId=5001, **COURSE)

    assert second.notes in body
    assert not page.is_error, result_text(page)
    assert first.notes not in result_text(page)
    assert second.requests_to(second.pdf_url) == 1
    assert second.requests_to(first.pdf_url) == 0


@covers("read_file", "view_page")
def test_the_other_students_file_link_is_not_found(
    world: World, pair: tuple[Student, Student]
) -> None:
    first, second = pair
    assert first.notes in world.own(first, "read_file", contentId=5001, **COURSE)

    by_file = world.call(second, "read_file", url=first.pdf_url, **COURSE)
    by_page = world.call(second, "view_page", page=1, url=first.pdf_url, **COURSE)

    for result in (by_file, by_page):
        assert result.is_error
        assert NOT_ON_PAGE in result_text(result)
        assert first.notes not in result_text(result)
    assert second.requests_to(first.pdf_url) == 0


@covers("read_file", "view_page")
def test_a_stored_file_needs_the_callers_own_access_record(world: World) -> None:
    """B's cached course page links A's stored PDF but B has no access record for
    it (as for a page cached before T042): A's record must not let B read it."""
    a, b = world.a, world.b
    assert a.notes in world.own(a, "read_file", contentId=5001, **COURSE)
    server = world.server
    blind = world.make_server(NeverRecords(world.engine))

    for tool, arguments in (
        ("read_file", {"url": PDF_URL}),
        ("view_page", {"page": 1, "url": PDF_URL}),
    ):
        b.serve_course(pdf_url=PDF_URL)
        world.server = blind
        world.own(b, "get_course", refresh=True, **COURSE)
        world.server = server
        b.serve_course()

        result = world.call(b, tool, **COURSE, **arguments)

        assert result.is_error
        assert NOT_ON_PAGE in result_text(result)
        assert a.notes not in result_text(result)
    assert b.requests_to(PDF_URL) == 0


@covers("outline")
def test_outline_shows_only_the_callers_own_course_and_files(
    world: World, pair: tuple[Student, Student]
) -> None:
    first, second = pair
    assert first.notes in world.own(first, "read_file", contentId=5001, **COURSE)
    assert first.notes in world.own(first, "outline", contentId=5001, **COURSE)

    course = world.own(second, "outline", **COURSE)
    by_url = world.call(second, "outline", url=first.pdf_url, **COURSE)
    other_course = world.call(
        second, "outline", course=first.other_course, season=SEASON
    )

    # The first student's file is ready; the second student's own is not.
    assert "`contentId: 5001`): not downloaded" in course
    assert by_url.is_error
    assert NOT_ON_PAGE in result_text(by_url)
    assert first.notes not in result_text(by_url)
    assert other_course.is_error
    assert "**Error `not_found`:**" in result_text(other_course)
    assert first.marker not in result_text(other_course)
    assert second.requests_to(first.pdf_url) == 0
    assert second.requests_to(second.pdf_url) == 0


@covers("outline")
def test_grade_weights_come_only_from_files_the_caller_may_read(world: World) -> None:
    a, b = world.a, world.b
    weights = f"{a.notes}: quizzes 20%, midterm 30%, final 50%"
    a.cms.pages[a.pdf_url] = Page(body=make_pdf([FakePage(weights)]))
    grades = {"task": "grades", **COURSE}
    world.own(a, "read_file", contentId=5001, **COURSE)
    assert weights in world.own(a, "outline", **grades)

    # B takes the same course, with another file on the page.
    assert "Not known yet" in world.own(b, "outline", **grades)
    # B's page links A's stored file, but B has no access record for it.
    server = world.server
    world.server = world.make_server(NeverRecords(world.engine))
    b.serve_course(pdf_url=a.pdf_url)
    blind = world.own(b, "outline", refresh=True, **grades)
    assert "Not known yet" in blind
    assert "`contentId: 5001`" in blind
    world.server = server
    # A's other course isn't B's.
    other = world.call(
        b, "outline", course=a.other_course, season=SEASON, task="grades"
    )
    assert other.is_error
    assert b.requests_to(a.pdf_url) == 0


@covers("search")
def test_search_finds_only_the_callers_own_content(
    world: World, pair: tuple[Student, Student]
) -> None:
    first, second = pair
    for student in (first, second):
        world.own(student, "get_course", **COURSE)
        world.own(student, "get_course", course=student.other_course, season=SEASON)
        world.own(student, "get_notifications")
        world.own(student, "get_notification", id=NOTIFICATION)
        assert student.notes in world.own(
            student, "read_file", contentId=5001, **COURSE
        )

    for query in (first.marker, first.notes):
        body = result_text(world.call(second, "search", query=query))
        assert "No results" in body, body
    for query in (second.marker, second.notes):
        body = world.own(second, "search", query=query)
        assert "### 1. " in body, body


@covers("search_archive")
def test_search_archive_searches_only_the_callers_own_courses(
    world: World, pair: tuple[Student, Student]
) -> None:
    # The archive is shared; what each student finds comes from their own course
    # list (cached per student): A takes MATH 000 (2618), B takes ASTR 000 (2620).
    first, second = pair
    own_file = {2618: "math000.pdf", 2620: "astr000.pdf"}
    for name, course_code in [
        ("csen401.pdf", "CSEN 401"),
        ("math000.pdf", "MATH 000"),
        ("astr000.pdf", "ASTR 000"),
    ]:
        add_archive_file(
            world.engine, f"x/{name}", [ARCHIVE_WORD], course_code=course_code
        )
    add_archive_file(
        world.engine, "x/thesis.pdf", [ARCHIVE_WORD], course_code=None, kind="thesis"
    )

    for student in (first, second, first):
        found = archive_files(world, student, query=ARCHIVE_WORD)
        assert found == {"csen401.pdf", own_file[student.other_course], "thesis.pdf"}
    assert first.requests_to(ALL_COURSES_PATH) == 1
    assert second.requests_to(ALL_COURSES_PATH) == 1

    assert archive_files(
        world, first, query=ARCHIVE_WORD, course=first.other_course
    ) == {own_file[first.other_course]}
    other = world.call(
        second, "search_archive", query=ARCHIVE_WORD, course=first.other_course
    )
    assert other.is_error
    assert own_file[first.other_course] not in result_text(other)


def archive_files(world: World, student: Student, **arguments: Any) -> set[str]:
    """The archive file names `search_archive` finds for `student`."""
    result = world.call(student, "search_archive", **arguments)
    body = result_text(result)
    assert not result.is_error, body
    return {line.split("**")[1] for line in body.splitlines() if line.startswith("- ")}


@covers("read_file", "view_page")
def test_the_other_students_course_archive_file_is_not_found(
    world: World, pair: tuple[Student, Student]
) -> None:
    # A takes MATH 000 (2618) and B takes ASTR 000 (2620): each reads only the
    # archive file of their own course by archiveId (T082).
    first, second = pair
    course_code = {2618: "MATH 000", 2620: "ASTR 000"}
    archive_id = {
        student.other_course: add_archive_file(
            world.engine,
            f"x/{course_code[student.other_course]}.pdf",
            [f"{ARCHIVE_WORD} {course_code[student.other_course]}"],
            course_code=course_code[student.other_course],
        )
        for student in (first, second)
    }
    own = archive_id[first.other_course]
    others = archive_id[second.other_course]
    first_words = f"{ARCHIVE_WORD} {course_code[first.other_course]}"

    body = result_text(world.call(first, "read_file", archiveId=own))
    by_file = world.call(second, "read_file", archiveId=own)
    by_page = world.call(second, "view_page", page=1, archiveId=own)

    assert first_words in body, body
    for result in (by_file, by_page):
        assert result.is_error
        assert "**Error `not_found`:** " in result_text(result)
        assert first_words not in result_text(result)
    assert ARCHIVE_WORD in result_text(
        world.call(second, "read_file", archiveId=others)
    )


@covers("sync")
def test_sync_state_and_its_resume_are_per_student(
    world: World, pair: tuple[Student, Student], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each sync call does exactly one step.
    monkeypatch.setattr(sync_tool, "SYNC_SECONDS", 0.0)
    first, second = pair
    one_course = {**COURSE, "include_files": True}

    first_sync = world.own(first, "sync", **one_course)
    # The same scope: with another student's state, this would go on with it.
    second_sync = world.own(second, "sync", **one_course)
    before = sync_rows(world.engine)
    first_requests = len(first.cms.requests)

    # The second student's next tool call goes on with their paused sync only.
    world.caller[0] = second.user_id
    call_and_load(world.server, "list_courses")
    after = sync_rows(world.engine)
    first_requests_after = len(first.cms.requests)
    first_again = world.own(first, "sync", **one_course)

    for student, body in ((first, first_sync), (second, second_sync)):
        assert "## Sync: paused" in body, body
        # Only this student's three files of the course, not the other's too.
        assert f"{student.lab} fetched | 3: " in body, body
    assert set(after) == {first.user_id, second.user_id}
    assert after[first.user_id] == before[first.user_id]
    assert after[second.user_id] != before[second.user_id]
    assert first_requests_after == first_requests
    for student in (first, second):
        courses = after[student.user_id]["scope"]["courses"]
        assert [c["name"] for c in courses] == [f"{student.marker} Programming Lab"]
    assert f"{first.lab} fetched | 3: " in first_again, first_again


def sync_rows(engine: Engine) -> dict[str, dict[str, Any]]:
    """Each user's `sync_state` row, by user ID."""
    with engine.connect() as connection:
        found = connection.execute(select(sync_state)).all()
    return {str(row.user_id): dict(row._mapping) for row in found}


@covers("get_exam_seats")
def test_get_exam_seats_reads_only_the_callers_own_portal(
    world: World, pair: tuple[Student, Student]
) -> None:
    """Each student's exam seats come from their own portal session (T092), and the
    shared Postgres cache never hands one student's seats to the other."""
    # Imported here so this case stays self-contained in this shared file.
    from fake_portal import FakePortal

    from giu_cms_mcp.cms.kill_switch import KillSwitch
    from giu_cms_mcp.parsers.exam_seats import EXAM_SEATS_PATH
    from giu_cms_mcp.portal import allow_list as portal_allow_list
    from giu_cms_mcp.portal.client import PortalClient
    from giu_cms_mcp.portal.kill_switch import PortalKillSwitch

    seats = Path(__file__).parents[1] / "fixtures" / "portal" / "exam_seats"
    body = (seats / "several.html").read_text(encoding="utf-8")
    portals = {}
    for student in (world.a, world.b):
        portal = FakePortal(md4(student.password.encode("utf-16-le")), student.username)
        portal.pages[EXAM_SEATS_PATH] = html(body.replace("Example", student.marker))
        portals[student.username] = portal

    def client(credentials: CmsCredentials) -> CmsClient:
        student = (
            world.a
            if credentials.username.get_secret_value() == world.a.username
            else world.b
        )
        return CmsClient(
            credentials.username, credentials.nt_hash, transport=student.cms
        )

    def portal_client(credentials: CmsCredentials) -> PortalClient:
        return PortalClient(
            credentials.username,
            credentials.nt_hash,
            transport=portals[credentials.username.get_secret_value()],
            kill_switch=KillSwitch(),
            portal_kill_switch=PortalKillSwitch(),
        )

    world.server = create_server(
        Students(world.a, world.b),
        lambda _: world.caller[0],
        pool_factory=lambda source: SessionPool(
            source, client_factory=client, portal_client_factory=portal_client
        ),
        cache=world.cache,
    )
    first, second = pair

    world.own(first, "get_exam_seats")
    cached = world.own(second, "get_exam_seats")
    again = world.own(first, "get_exam_seats")

    assert "_Cached" not in cached
    assert "_Cached" in again
    for student in (first, second):
        portal = portals[student.username]
        assert portal.paths().count(EXAM_SEATS_PATH) == 1
        for recorded in portal.requests:
            portal_allow_list.check_request(
                recorded.method,
                recorded.url,
                body=recorded.body,
                headers=recorded.headers,
            )


@covers("get_attendance_warnings")
def test_get_attendance_warnings(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    world.own(first, "get_attendance_warnings")

    world.own(second, "get_attendance_warnings")

    # Read from the second student's own portal session, not the first one's cache.
    assert second.portal.paths().count(ATTENDANCE_WARNINGS_PATH) == 1


@covers("get_portal_service_status")
def test_get_portal_service_status(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    (change_group,) = (s for s in SERVICES if s.name == "change-group")
    for student in (first, second):
        reason = quote_plus(f"{student.marker} switching closed")
        student.portal.pages[change_group.path] = redirect_to(
            f"/WWW/SystemMessage.aspx?errt=SystemMessage&err={reason}"
        )
    world.own(first, "get_portal_service_status", service="change-group")

    body = world.own(second, "get_portal_service_status", service="change-group")

    # Read from the second student's own portal session, not the first one's cache.
    assert second.portal.paths().count(change_group.path) == 1
    assert f"{first.marker} switching closed" not in body
    assert f"{second.marker} switching closed" in body


@covers("get_my_schedule")
def test_get_my_schedule(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    world.own(first, "get_my_schedule")

    body = world.own(second, "get_my_schedule")

    # Read from the second student's own portal session, not the first one's cache.
    assert second.portal.paths().count(SCHEDULE_PATH) == 1
    assert f"CSEN 000 {first.marker} Programming" not in body
    assert f"CSEN 000 {second.marker} Programming" in body


@covers("get_midterm_results")
def test_get_midterm_results(world: World, pair: tuple[Student, Student]) -> None:
    """Grades are never shared (T093): each student's results come from their own
    portal session, and a student without grade access reads nothing, even with
    the other student's results cached."""
    first, second = pair
    with world.engine.begin() as connection:
        connection.execute(update(users).values(grade_access_at=T0))
    world.own(first, "get_midterm_results")

    body = world.own(second, "get_midterm_results")

    # Read from the second student's own portal session, not the first one's cache.
    assert second.portal.paths().count(MIDTERM_RESULTS_PATH) == 1
    assert f"{second.marker} Studies" in body
    assert world.cache.get(second.user_id, MIDTERM_RESULTS_KEY) is not None

    with world.engine.begin() as connection:
        connection.execute(
            update(users)
            .where(users.c.id == second.user_id)
            .values(grade_access_at=None)
        )
    requests = len(second.portal.requests)

    off = world.call(second, "get_midterm_results")

    body = result_text(off)
    assert not off.is_error, body
    assert "Grade access is off" in body
    assert first.marker not in body and second.marker not in body, body
    assert len(second.portal.requests) == requests
    assert f"{first.marker} Studies" in world.own(first, "get_midterm_results")


@covers("get_course_grades")
def test_get_course_grades(world: World, pair: tuple[Student, Student]) -> None:
    """One course's grades come from each student's own portal session (T097),
    behind their own grade access, like `get_midterm_results`."""
    first, second = pair
    with world.engine.begin() as connection:
        connection.execute(update(users).values(grade_access_at=T0))
    for student in pair:
        student.portal.serve_detail_pages(
            FakeDetailData(
                grade_courses=[
                    FakeGradeCourse(
                        "9001",
                        f"FAK-FAKE1.{student.marker} Studies",
                        None,
                        [
                            FakeGradeRow(
                                "Quiz", "Quiz 1", f"{student.marker} / 10", "TA"
                            )
                        ],
                    )
                ]
            )
        )
    world.own(first, "get_course_grades", course="fake1")

    body = world.own(second, "get_course_grades", course="fake1")

    # Read from the second student's own portal session, not the first one's cache.
    assert second.portal.methods().count(("POST", COURSE_GRADES_PATH)) == 1
    assert f"{second.marker} / 10" in body
    assert f"{first.marker} Studies" in world.own(
        first, "get_course_grades", course="fake1"
    )


@covers("get_previous_semester_grades")
def test_get_previous_semester_grades(
    world: World, pair: tuple[Student, Student]
) -> None:
    """A past course's grades come from each student's own portal session (T100),
    behind their own grade access, like `get_midterm_results`."""
    first, second = pair
    with world.engine.begin() as connection:
        connection.execute(update(users).values(grade_access_at=T0))
    for student in pair:
        student.portal.serve_detail_pages(
            FakeDetailData(
                seasons=[
                    FakeSeason(
                        "61",
                        "Winter 2025",
                        [
                            FakeGradeCourse(
                                "8001",
                                f"FAK-OLD01.{student.marker} History",
                                None,
                                [
                                    FakeGradeRow(
                                        "Quiz", "Quiz 1", f"{student.marker} / 10", "TA"
                                    )
                                ],
                            )
                        ],
                    )
                ]
            )
        )
    arguments = {"season": "winter 2025", "course": "old01"}
    world.own(first, "get_previous_semester_grades", **arguments)

    body = world.own(second, "get_previous_semester_grades", **arguments)

    # Read from the second student's own portal session, not the first one's cache.
    assert second.portal.methods().count(("POST", PREVIOUS_SEMESTER_PATH)) == 2
    assert f"{second.marker} / 10" in body
    assert first.marker not in body

    with world.engine.begin() as connection:
        connection.execute(
            update(users)
            .where(users.c.id == second.user_id)
            .values(grade_access_at=None)
        )
    requests = len(second.portal.requests)

    off = world.call(second, "get_previous_semester_grades", **arguments)

    body = result_text(off)
    assert not off.is_error, body
    assert "Grade access is off" in body
    assert first.marker not in body and second.marker not in body, body
    assert len(second.portal.requests) == requests
    assert f"{first.marker} / 10" in world.own(
        first, "get_previous_semester_grades", **arguments
    )


def link_telegram(world: World, student: Student, chat_id: int) -> None:
    """`student` asks for a link and presses Start in chat `chat_id`, which
    Telegram names after them."""
    result = world.call(student, "telegram_link")
    body = result_text(result)
    assert not result.is_error, body
    code = re.search(r"\?start=([A-Za-z0-9_-]+)", body)
    assert code is not None, body
    BotCommands(world.engine).handle(
        BotUpdate(chat_id, "private", f"/start {code[1]}", f"{student.marker} phone"),
        T0 + timedelta(minutes=1),
    )


@covers("telegram_link", "get_notification_settings", "set_notification_settings")
def test_telegram_notifications(world: World, pair: tuple[Student, Student]) -> None:
    """Each student's link code, sealed password copy, linked chat and settings are
    their own (T115): changing or turning off one's never touches the other's."""
    first, second = pair
    link_telegram(world, first, 1001)
    link_telegram(world, second, 1002)

    unwrapper = LocalKeyUnwrapper({"v1": NOTIFIER_KEY})
    with world.engine.connect() as connection:
        for student in pair:
            user_id = UUID(student.user_id)
            copy = load_copy(connection, user_id)
            assert copy is not None
            sealed = open_copy(copy, user_id, unwrapper)
            assert sealed.username.get_secret_value() == student.username
        chats = {
            row.user_id: row.chat_id
            for row in connection.execute(
                select(telegram_links.c.user_id, telegram_links.c.chat_id)
            )
        }
        codes_left = connection.execute(select(telegram_link_codes.c.user_id)).all()
    assert chats == {UUID(first.user_id): 1001, UUID(second.user_id): 1002}
    assert codes_left == []

    body = world.own(second, "get_notification_settings")
    assert f"{second.marker} phone" in body and "**Status:** on." in body

    body = world.own(
        second, "set_notification_settings", categories={"Exam seats": False}
    )
    assert "| Exam seats | `exam_seats` | off |" in body
    body = world.own(first, "get_notification_settings")
    assert "| Exam seats | `exam_seats` | on |" in body

    result = world.call(second, "set_notification_settings", turn_off=True)
    assert not result.is_error, result_text(result)
    assert first.marker not in result_text(result)
    with world.engine.connect() as connection:
        assert load_copy(connection, UUID(second.user_id)) is None
        assert load_copy(connection, UUID(first.user_id)) is not None
        settings = get_notification_settings(connection, UUID(first.user_id))
        states = {
            row.id: row.notify_state
            for row in connection.execute(select(users.c.id, users.c.notify_state))
        }
    assert settings is not None and "exam_seats" in settings.categories
    assert states[UUID(first.user_id)] == NotifyState.ON
    assert states[UUID(second.user_id)] == NotifyState.OFF
    assert "**Status:** on." in world.own(first, "get_notification_settings")


@covers("get_pending_evaluations")
def test_get_pending_evaluations(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    world.own(first, "get_pending_evaluations")

    body = world.own(second, "get_pending_evaluations")

    # Read from the second student's own portal session, not the first one's cache.
    assert second.portal.paths().count(EVALUATE_STAFF_PATH) == 1
    assert second.portal.paths().count(EVALUATE_COURSE_PATH) == 1
    assert first.marker not in body
    assert f"Dr. {second.marker} Lecturer" in body
    assert f"CSEN 401 {second.marker} Programming Lab" in body


@covers("get_transcript")
def test_get_transcript(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    with world.engine.begin() as connection:
        connection.execute(update(users).values(grade_access_at=T0))
    for student in pair:
        student.portal.serve_detail_pages(
            FakeDetailData(
                study_years=[
                    FakeStudyYear(
                        "12",
                        "2025-2026",
                        [(f"FAKE 202 {student.marker} Course", "B", "4")],
                    )
                ],
                transcript_locked=False,
            )
        )
    world.own(first, "get_transcript")

    body = world.own(second, "get_transcript")

    # Read from the second student's own portal session, not the first one's cache.
    assert second.portal.paths().count(TRANSCRIPT_PATH) == 2
    assert first.marker not in body
    assert f"FAKE 202 {second.marker} Course" in body


@covers("get_attendance_detail")
def test_get_attendance_detail(world: World, pair: tuple[Student, Student]) -> None:
    first, second = pair
    for student in (first, second):
        course = student.portal.serve_detail_pages().attendance_courses[0]
        course.label = f"Winter 2026 - FAKE 101 - {student.marker} Studies"
    world.own(first, "get_attendance_detail", course="FAKE 101")

    body = world.own(second, "get_attendance_detail", course="FAKE 101")

    # Chosen on the second student's own portal page, not the first one's cache.
    assert second.portal.methods().count(("POST", ATTENDANCE_DETAIL_PATH)) == 1
    assert f"FAKE 101 {second.marker} Studies" in body
