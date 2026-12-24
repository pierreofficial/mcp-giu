"""Reusing a portal page for several choices (T143): when, and when not."""

import asyncio
import logging
import threading
from collections.abc import Callable

import pytest
import requests
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, Page
from fake_cms import redirect as redirect_to
from fake_portal import (
    ATTENDANCE_DETAIL_PATH,
    ATTENDANCE_TARGET,
    COURSE_GRADES_PATH,
    COURSE_TARGET,
    PORTAL_DEFAULT_PATH,
    PORTAL_HOME_PATH,
    PREVIOUS_SEMESTER_PATH,
    SEASON_TARGET,
    STUDY_YEAR_TARGET,
    TRANSCRIPT_PATH,
    FakeDetailData,
    FakeGradeCourse,
    FakeGradeRow,
    FakePortal,
)

from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.nt_hash import md4, nt_hash_from_password
from giu_cms_mcp.cms.rate_limiter import RateLimitedError
from giu_cms_mcp.cms.session_pool import CmsCredentials, SessionPool
from giu_cms_mcp.config import Secret
from giu_cms_mcp.parsers.course_grades import parse_course_grades
from giu_cms_mcp.portal.client import (
    PAGE_REUSE_SECONDS,
    PortalClient,
    PortalSelectionError,
    PortalUnavailableError,
    Selection,
)
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

COURSES = ["9001", "9002", "9003"]
GET = ("GET", COURSE_GRADES_PATH)
POST = ("POST", COURSE_GRADES_PATH)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def grades(student: str = "") -> FakeDetailData:
    """Three courses, each with one grade that names the course and the student."""
    return FakeDetailData(
        grade_courses=[
            FakeGradeCourse(
                value,
                f"FAK-FAKE{value}.Fake Course {value}",
                None,
                [FakeGradeRow("Quiz", f"Quiz of {value}{student}", "5 / 10", "Fake")],
            )
            for value in COURSES
        ]
    )


def client(
    transport: FakePortal, clock: Callable[[], float] | None = None
) -> PortalClient:
    return PortalClient(
        Secret(FAKE_USERNAME),
        nt_hash_from_password(Secret(FAKE_PASSWORD)),
        transport=transport,
        kill_switch=KillSwitch(),
        portal_kill_switch=PortalKillSwitch(),
        clock=clock or Clock(),
    )


def choose(portal: PortalClient, value: str) -> list[str]:
    """The graded elements the portal answers for the course `value`."""
    response = portal.select_steps(
        COURSE_GRADES_PATH, [(COURSE_TARGET, value)], reuse=True
    )
    return [item.element for item in parse_course_grades(response.text, value)]


def on_page(portal: FakePortal) -> list[tuple[str, str]]:
    """The requests for the grades page, in order."""
    return [m for m in portal.methods() if m[1] == COURSE_GRADES_PATH]


def answer_posts(
    portal: FakePortal, answer: Callable[[requests.PreparedRequest], Page | None]
) -> None:
    """Let `answer` replace what the grades page answers to a POST."""
    page = portal.handlers[COURSE_GRADES_PATH]

    def handle(request: requests.PreparedRequest) -> Page:
        served = page(request)
        return (request.method == "POST" and answer(request)) or served

    portal.handlers[COURSE_GRADES_PATH] = handle


def test_several_choices_cost_one_get_and_each_shows_its_own_course(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages(grades())
    portal = client(fake_portal)

    shown = [choose(portal, value) for value in [*COURSES, COURSES[0]]]

    assert shown == [[f"Quiz of {value}"] for value in [*COURSES, COURSES[0]]]
    assert on_page(fake_portal) == [GET, POST, POST, POST, POST]
    assert fake_portal.rejected_postbacks == []


def test_a_portal_that_refuses_the_older_page_is_asked_again_with_a_fresh_one(
    fake_portal: FakePortal, caplog: pytest.LogCaptureFixture
) -> None:
    fake_portal.serve_detail_pages(grades())
    fake_portal.only_last_form = True
    portal = client(fake_portal)

    with caplog.at_level(logging.INFO, logger="giu_cms_mcp.portal.client"):
        shown = [choose(portal, value) for value in COURSES]

    assert shown == [[f"Quiz of {value}"] for value in COURSES]
    # One refused POST, then never tried again in this session.
    assert on_page(fake_portal) == [GET, POST, POST, GET, POST, GET, POST]
    [refused] = [r for r in caplog.records if r.message == "portal_page_reuse_refused"]
    assert refused.__dict__["path"] == COURSE_GRADES_PATH


@pytest.mark.parametrize("chosen", ["", "9001"])
def test_an_answer_that_does_not_show_the_choice_is_not_used(
    fake_portal: FakePortal, chosen: str
) -> None:
    """The portal answers 200, but with no course chosen, or with another one."""
    fake_portal.serve_detail_pages(grades())
    portal = client(fake_portal)
    if chosen:
        wrong = [portal.select(COURSE_GRADES_PATH, COURSE_TARGET, chosen).text]
    else:
        wrong = [portal.get(COURSE_GRADES_PATH).text]
    choose(portal, "9001")
    answer_posts(fake_portal, lambda request: Page(body=wrong.pop()) if wrong else None)
    before = len(on_page(fake_portal))

    assert choose(portal, "9002") == ["Quiz of 9002"]
    assert on_page(fake_portal)[before:] == [POST, GET, POST]


def test_an_expired_session_is_started_again_with_a_fresh_page(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages(grades())
    portal = client(fake_portal)
    choose(portal, "9001")
    expired = [redirect_to(PORTAL_DEFAULT_PATH)]
    answer_posts(fake_portal, lambda request: expired.pop() if expired else None)
    before = len(fake_portal.methods())

    assert choose(portal, "9002") == ["Quiz of 9002"]
    assert fake_portal.methods()[before:] == [
        POST,
        ("GET", "/"),
        ("GET", PORTAL_DEFAULT_PATH),
        ("GET", PORTAL_HOME_PATH),
        GET,
        POST,
    ]


def test_no_answer_is_not_asked_again_but_the_page_is_forgotten(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages(grades())
    portal = client(fake_portal)
    choose(portal, "9001")
    down = [True]

    def fail(request: requests.PreparedRequest) -> Page | None:
        if down.pop() if down else False:
            raise requests.ConnectionError()
        return None

    answer_posts(fake_portal, fail)

    with pytest.raises(PortalUnavailableError):
        choose(portal, "9002")
    assert on_page(fake_portal) == [GET, POST, POST]
    assert choose(portal, "9002") == ["Quiz of 9002"]
    assert on_page(fake_portal)[3:] == [GET, POST]


def test_a_page_is_reused_for_a_minute_only(fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages(grades())
    clock = Clock()
    portal = client(fake_portal, clock)

    choose(portal, "9001")
    clock.now += PAGE_REUSE_SECONDS - 1
    choose(portal, "9002")
    clock.now += 1
    choose(portal, "9003")

    assert on_page(fake_portal) == [GET, POST, POST, GET, POST]


def test_new_credentials_forget_the_page(fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages(grades())
    portal = client(fake_portal)
    choose(portal, "9001")

    portal.use_credentials(
        Secret(FAKE_USERNAME), nt_hash_from_password(Secret(FAKE_PASSWORD))
    )
    choose(portal, "9002")

    assert on_page(fake_portal) == [GET, POST, GET, POST]


def test_a_course_not_offered_or_a_refused_request_keeps_the_page(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages(grades())
    portal = client(fake_portal)
    choose(portal, "9001")

    def refuse() -> None:
        raise RateLimitedError(1)

    with pytest.raises(PortalSelectionError):
        choose(portal, "7777")
    with pytest.raises(RateLimitedError):
        portal.select_steps(
            COURSE_GRADES_PATH,
            [(COURSE_TARGET, "9002")],
            on_request=refuse,
            reuse=True,
        )
    choose(portal, "9003")

    assert on_page(fake_portal) == [GET, POST, POST]


@pytest.mark.parametrize(
    ("path", "steps", "reuse"),
    [
        # The notifier's path: a client used directly doesn't reuse a page.
        (COURSE_GRADES_PATH, [(COURSE_TARGET, "9001")], False),
        (TRANSCRIPT_PATH, [(STUDY_YEAR_TARGET, "11")], True),
        (
            PREVIOUS_SEMESTER_PATH,
            [(SEASON_TARGET, "61"), (COURSE_TARGET, "8001")],
            True,
        ),
    ],
)
def test_everything_else_reads_the_page_each_time(
    fake_portal: FakePortal, path: str, steps: list[Selection], reuse: bool
) -> None:
    fake_portal.serve_detail_pages().transcript_locked = False
    portal = client(fake_portal)

    for _ in range(2):
        portal.select_steps(path, steps, reuse=reuse)

    once = [("GET", path)] + [("POST", path)] * len(steps)
    assert [m for m in fake_portal.methods() if m[1] == path] == once * 2
    assert portal.least_requests(path, steps) == 1 + len(steps)


def test_the_cost_of_a_choice_is_known_without_waiting_for_the_session(
    fake_portal: FakePortal,
) -> None:
    """The event loop asks while a worker thread holds the session."""
    fake_portal.serve_detail_pages(grades())
    portal = client(fake_portal)
    steps: list[Selection] = [(COURSE_TARGET, "9002")]
    assert portal.least_requests(COURSE_GRADES_PATH, steps) == 2
    choose(portal, "9001")
    asked, answers = threading.Event(), list[int]()

    def ask() -> None:
        answers.append(portal.least_requests(COURSE_GRADES_PATH, steps))
        asked.set()

    def busy() -> None:
        threading.Thread(target=ask).start()
        assert asked.wait(5)

    portal.select_steps(COURSE_GRADES_PATH, steps, on_request=busy, reuse=True)

    assert answers == [1]


def test_two_students_never_share_a_page() -> None:
    portals = {
        name: FakePortal(md4(FAKE_PASSWORD.encode("utf-16-le")))
        for name in ("user-a", "user-b")
    }
    for name, portal in portals.items():
        portal.serve_detail_pages(grades(f" for {name}"))
        portal.viewstate_prefix = f"/wEP{name}"

    class Source:
        async def credentials(self, user_id: str) -> CmsCredentials:
            return CmsCredentials(
                Secret(user_id), nt_hash_from_password(Secret(FAKE_PASSWORD))
            )

        async def mark_invalid(self, user_id: str) -> None:
            raise AssertionError("not expected")

    sessions = SessionPool(
        Source(),
        client_factory=lambda credentials: None,  # type: ignore[arg-type,return-value]
        portal_client_factory=lambda credentials: client(
            portals[credentials.username.get_secret_value()]
        ),
    )

    async def ask(name: str, value: str) -> list[str]:
        response = await sessions.portal_select(
            name, COURSE_GRADES_PATH, [(COURSE_TARGET, value)]
        )
        return [item.element for item in parse_course_grades(response.text, value)]

    async def run() -> list[list[str]]:
        return await asyncio.gather(
            *(ask(name, value) for value in COURSES[:2] for name in portals)
        )

    assert asyncio.run(run()) == [
        [f"Quiz of {value} for {name}"] for value in COURSES[:2] for name in portals
    ]
    for portal in portals.values():
        assert on_page(portal) == [GET, POST, POST]
        assert portal.rejected_postbacks == []


def test_the_attendance_page_is_reused_too(fake_portal: FakePortal) -> None:
    fake_portal.serve_detail_pages()
    portal = client(fake_portal)

    for value in ("900001", "900002"):
        portal.select_steps(
            ATTENDANCE_DETAIL_PATH, [(ATTENDANCE_TARGET, value)], reuse=True
        )

    sent = [
        method
        for method, path in fake_portal.methods()
        if path == ATTENDANCE_DETAIL_PATH
    ]
    assert sent == ["GET", "POST", "POST"]
