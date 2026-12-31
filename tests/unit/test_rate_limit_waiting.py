"""Requests over the per-user limit wait for their allowance in a tool call (T143).

The limits are the real ones on a fake clock that a waiting request moves forward, so
"seconds" here are what a student would wait. Tests that stop a wait freeze the clock,
so the wait can only end by being stopped.
"""

import asyncio
import re
import threading
import time
from collections.abc import Callable, Coroutine
from typing import Any, cast

import pytest
import requests
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from fake_portal import (
    ATTENDANCE_DETAIL_PATH,
    PORTAL_DEFAULT_PATH,
    PORTAL_HOME_PATH,
    SCHEDULE_PATH,
    FakeAttendanceCourse,
    FakeDetailData,
    FakeGradeCourse,
    FakeGradeRow,
    FakePortal,
    FakeSession,
)
from mcp.client import Client
from mcp.types import CallToolResult
from tool_harness import (
    CMS,
    FakeCredentialSource,
    dev_server,
    fixture,
    page_requests,
    text,
)

from giu_cms_mcp.cms import rate_limiter
from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.rate_limiter import (
    CALL_MAX_WAIT_SECONDS,
    GlobalLimiter,
    GlobalRateLimiter,
    RateLimitedError,
    RateLimiter,
    WaitBudget,
    WaitStopped,
    waiting_allowed,
)
from giu_cms_mcp.cms.session_pool import (
    CmsCredentials,
    CredentialSource,
    SessionPool,
)
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.dev import DEV_USER_ID, create_dev_server
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.parsers.attendance_detail import COURSE_DROPDOWN
from giu_cms_mcp.portal.client import PortalClient, PortalUnavailableError
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.user_context import UserContext

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

A = "user-a"
B = "user-b"
BOOTSTRAP = ["/", PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH]


class WaitingClock:
    """A clock that a waiting request moves past its pause; `frozen`, only a test does."""

    def __init__(self, *, frozen: bool = False) -> None:
        self.now = 1000.0
        self.frozen = frozen
        self.waiting = threading.Event()
        """Set once a request paused."""
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds

    def _pause(self, seconds: float) -> None:
        if not self.frozen:
            self.advance(seconds)
        self.waiting.set()

    async def async_sleep(self, seconds: float) -> None:
        self._pause(seconds)
        await asyncio.sleep(0.001 if self.frozen else 0)

    def thread_sleep(self, stop: threading.Event, seconds: float) -> bool:
        self._pause(seconds)
        return stop.wait(0.001 if self.frozen else 0)

    def limiter(self) -> RateLimiter:
        return RateLimiter(
            clock=self, async_sleep=self.async_sleep, thread_sleep=self.thread_sleep
        )


class StubCms:
    """Stands in for `CmsClient` where only the order and number of requests matter."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    async def aget(self, path: str, **_: object) -> requests.Response:
        self.sent.append(path)
        return requests.Response()

    def close(self) -> None:
        pass


def no_cap() -> GlobalRateLimiter:
    """The global caps have their own tests; here they never matter."""
    return GlobalRateLimiter(per_second=1000)


def make_pool(
    limiter: RateLimiter,
    *,
    cms: StubCms | None = None,
    portal: FakePortal | None = None,
    source: CredentialSource | None = None,
    cap: GlobalLimiter | None = None,
) -> SessionPool:
    def portal_client(credentials: CmsCredentials) -> PortalClient:
        assert portal is not None
        return PortalClient(
            credentials.username,
            credentials.nt_hash,
            transport=portal,
            kill_switch=KillSwitch(),
            portal_kill_switch=PortalKillSwitch(),
        )

    return SessionPool(
        source or FakeCredentialSource(),
        client_factory=lambda _: cast(CmsClient, cms or StubCms()),
        portal_client_factory=portal_client,
        rate_limiter=limiter,
        global_limiter=cap or no_cap(),
        portal_global_limiter=no_cap(),
    )


def use_up(limiter: RateLimiter, user_id: str = A) -> None:
    while limiter.available(user_id):
        limiter.acquire(user_id)


async def in_call[T](work: Coroutine[Any, Any, T]) -> T:
    """Run `work` like one tool call: with its own budget."""
    with waiting_allowed():
        return await work


async def until(condition: Callable[[], object]) -> None:
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, "nothing happened in 10 s"
        await asyncio.sleep(0.001)


# The limiter ------------------------------------------------------------------


def test_waiting_requests_go_in_the_order_they_arrived() -> None:
    clock = WaitingClock()
    limiter = clock.limiter()
    use_up(limiter)
    order: list[int] = []
    started = clock()

    async def one(number: int) -> None:
        await limiter.wait(A, WaitBudget())
        order.append(number)

    async def run() -> None:
        await asyncio.gather(*(one(number) for number in range(6)))

    asyncio.run(run())

    assert order == list(range(6))
    # One every 2 seconds, exactly as fast as the limit of 30 a minute allows.
    assert clock() - started == pytest.approx(12, abs=1)


def test_a_thread_and_the_event_loop_stand_in_one_queue() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)
    order: list[str] = []

    def in_thread() -> None:
        limiter.wait_in_thread(A, WaitBudget(), threading.Event())
        order.append("thread")

    async def on_loop() -> None:
        await limiter.wait(A, WaitBudget())
        order.append("loop")

    async def run() -> None:
        first = asyncio.create_task(asyncio.to_thread(in_thread))
        await until(clock.waiting.is_set)
        second = asyncio.create_task(on_loop())
        await asyncio.sleep(0.01)
        clock.advance(2)
        await first
        await asyncio.sleep(0.01)
        assert order == ["thread"]
        clock.advance(2)
        await second

    asyncio.run(run())

    assert order == ["thread", "loop"]


def test_waiting_never_lets_more_than_30_out_in_a_minute() -> None:
    clock = WaitingClock()
    limiter = clock.limiter()
    sent: list[float] = []

    async def run() -> None:
        for _ in range(70):
            await limiter.wait(A, WaitBudget(60))
            sent.append(clock())

    asyncio.run(run())

    for start in sent:
        assert sum(1 for at in sent if start <= at < start + 60) <= 30


def test_the_budget_is_shared_by_all_requests_of_a_call() -> None:
    clock = WaitingClock()
    limiter = clock.limiter()
    use_up(limiter)
    started = clock()

    async def run() -> int:
        done = 0
        with waiting_allowed() as budget, pytest.raises(RateLimitedError) as refused:
            while True:
                await limiter.wait(A, budget)
                done += 1
        assert refused.value.retry_after == pytest.approx(2, abs=0.1)
        assert not refused.value.server_wide
        return done

    # 7 requests at one every 2 seconds; the 8th would need 16 seconds, so it is
    # refused at once instead of after the last second of the budget.
    assert asyncio.run(run()) == 7
    assert clock() - started == pytest.approx(14, abs=0.1)
    assert limiter.available(A) == 0


def test_side_by_side_waits_of_one_call_count_once_and_other_calls_have_their_own() -> (
    None
):
    clock = WaitingClock()
    limiter = clock.limiter()
    use_up(limiter)

    async def run() -> None:
        with waiting_allowed() as first:
            await asyncio.gather(*(limiter.wait(A, first) for _ in range(6)))
        with waiting_allowed() as second:
            await asyncio.gather(*(limiter.wait(A, second) for _ in range(6)))

    # 12 seconds each: the waits of one call add up to far more than its budget.
    asyncio.run(run())


def test_a_request_that_cannot_make_it_in_time_is_refused_without_waiting() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)

    async def run() -> None:
        ahead = [asyncio.create_task(limiter.wait(A, WaitBudget())) for _ in range(7)]
        await asyncio.sleep(0.01)
        with pytest.raises(RateLimitedError) as refused:
            await limiter.wait(A, WaitBudget())
        assert refused.value.retry_after == pytest.approx(16)
        for task in ahead:
            task.cancel()
        await asyncio.gather(*ahead, return_exceptions=True)

    asyncio.run(run())


def test_without_a_budget_a_request_is_refused_at_once() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()

    async def run() -> None:
        assert not await limiter.wait(A, None)
        use_up(limiter)
        with pytest.raises(RateLimitedError):
            await limiter.wait(A, None)
        with pytest.raises(RateLimitedError):
            limiter.wait_in_thread(A, None, threading.Event())

    asyncio.run(run())

    assert not clock.waiting.is_set()


def test_a_cancelled_wait_uses_up_nothing_and_the_next_one_moves_up() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)

    async def run() -> None:
        gone = asyncio.create_task(limiter.wait(A, WaitBudget()))
        await asyncio.sleep(0.01)
        behind = asyncio.create_task(limiter.wait(A, WaitBudget()))
        await asyncio.sleep(0.01)
        gone.cancel()
        with pytest.raises(asyncio.CancelledError):
            await gone
        clock.advance(2)
        await asyncio.wait_for(behind, 10)

    asyncio.run(run())

    assert limiter.available(A) == 0
    clock.advance(20)
    assert limiter.available(A) == 10


def test_a_stopped_thread_wait_uses_up_nothing() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)
    stop = threading.Event()
    ended: list[type[Exception]] = []

    def wait() -> None:
        try:
            limiter.wait_in_thread(A, WaitBudget(), stop)
        except WaitStopped as error:
            ended.append(type(error))

    thread = threading.Thread(target=wait)
    thread.start()
    assert clock.waiting.wait(10)
    stop.set()
    thread.join(10)

    assert ended == [WaitStopped]
    clock.advance(2)
    assert limiter.available(A) == 1


def test_waiting_requests_are_not_available_to_sync() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)

    async def run() -> None:
        waiting = asyncio.create_task(limiter.wait(A, WaitBudget()))
        await asyncio.sleep(0.01)
        # Before the waiting request looks again, its allowance is already there.
        clock.advance(4)
        assert limiter.available(A) == 1
        with pytest.raises(RateLimitedError):
            limiter.acquire(A)
        await waiting

    asyncio.run(run())


# CMS requests: the event loop ---------------------------------------------------


def test_several_cms_pages_at_once_all_arrive() -> None:
    clock = WaitingClock()
    cms = StubCms()
    pool = make_pool(clock.limiter(), cms=cms)
    started = clock()

    async def run() -> None:
        await asyncio.gather(
            *(in_call(pool.get(A, f"/page/{number}")) for number in range(16))
        )

    asyncio.run(run())

    assert cms.sent == [f"/page/{number}" for number in range(16)]
    assert clock() - started == pytest.approx(12, abs=1)


def test_several_cms_tool_calls_at_once_all_answer(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(body=fixture("normal", page="all_courses"))
    limiter = WaitingClock().limiter()
    use_up(limiter, DEV_USER_ID)

    results = run_calls(
        dev_server(fake_cms, rate_limiter=limiter), [("list_courses", {})] * 4
    )

    assert not any(result.is_error for result in results)
    assert page_requests(fake_cms) == [f"{CMS}{ALL_COURSES_PATH}"] * 4


def test_a_student_who_leaves_while_a_cms_request_waits_sends_nothing() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)
    cms = StubCms()
    pool = make_pool(limiter, cms=cms)

    async def run() -> None:
        call = asyncio.create_task(in_call(pool.get(A, "/left")))
        await until(clock.waiting.is_set)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call

    asyncio.run(run())

    assert cms.sent == []
    clock.advance(2)
    assert limiter.available(A) == 1


def test_one_student_waiting_does_not_slow_another() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)
    cms = StubCms()
    pool = make_pool(limiter, cms=cms)

    async def run() -> None:
        waiting = asyncio.create_task(in_call(pool.get(A, "/a")))
        await until(clock.waiting.is_set)
        for number in range(10):
            await asyncio.wait_for(in_call(pool.get(B, f"/b/{number}")), 10)
        assert not waiting.done()
        clock.advance(2)
        await waiting

    asyncio.run(run())

    assert cms.sent == [*(f"/b/{number}" for number in range(10)), "/a"]


def test_a_student_disconnected_during_the_wait_sends_nothing() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)
    cms = StubCms()

    class Revoked(FakeCredentialSource):
        revoked = False

        async def credentials(self, user_id: str) -> CmsCredentials:
            if self.revoked:
                raise CmsAuthError()
            return await super().credentials(user_id)

    source = Revoked()
    pool = make_pool(limiter, cms=cms, source=source)

    async def run() -> None:
        call = asyncio.create_task(in_call(pool.get(A, "/revoked")))
        await until(clock.waiting.is_set)
        source.revoked = True
        clock.advance(2)
        with pytest.raises(CmsAuthError):
            await call

    asyncio.run(run())

    assert cms.sent == []
    assert limiter.available(A) == 1


def many(pool: SessionPool, count: int) -> list[Coroutine[Any, Any, requests.Response]]:
    """One request each for `count` students."""
    return [pool.get(f"user-{number}", "/page") for number in range(count)]


def test_a_tool_call_waits_for_the_cms_cap_until_its_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rate_limiter, "CALL_MAX_CAP_WAIT_SECONDS", 3.9)
    waits: list[float] = []

    async def record(seconds: float) -> None:
        waits.append(seconds)

    cms = StubCms()
    cap = GlobalRateLimiter(clock=lambda: 1000.0, async_sleep=record)
    pool = make_pool(RateLimiter(), cms=cms, cap=cap)

    async def run() -> list[requests.Response | BaseException]:
        return await asyncio.gather(*many(pool, 21), return_exceptions=True)

    results = asyncio.run(in_call(run()))

    # The first 5 go now, then 5 a second for 3 seconds. The next would wait 4.
    assert [type(result) for result in results] == [requests.Response] * 20 + [
        RateLimitedError
    ]
    assert waits == [1] * 5 + [2] * 5 + [3] * 5
    assert len(cms.sent) == 20
    # Outside a tool call (`sync`, the notifier's process) it stays 2 seconds.
    with pytest.raises(RateLimitedError):
        asyncio.run(pool.get(A, "/page"))


def test_the_cap_limit_counts_from_the_start_of_the_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [1000.0]
    monkeypatch.setattr("giu_cms_mcp.cms.rate_limiter.time.monotonic", lambda: now[0])
    budget = WaitBudget()

    assert budget.cap_wait() == 40
    now[0] += 30
    assert budget.cap_wait() == 10
    # Never less than any other request may wait.
    now[0] += 9
    assert budget.cap_wait() == 2
    now[0] -= 39
    budget.close()
    assert budget.cap_wait() == 2


def test_a_student_disconnected_during_the_cap_wait_sends_nothing() -> None:
    source = FakeCredentialSource()

    async def disconnect(_: float) -> None:
        async def refuse(user_id: str) -> CmsCredentials:
            raise CmsAuthError()

        source.credentials = refuse  # type: ignore[method-assign]

    cms = StubCms()
    cap = GlobalRateLimiter(clock=lambda: 1000.0, async_sleep=disconnect)
    for _ in range(5):
        cap.reserve()
    pool = make_pool(RateLimiter(), cms=cms, source=source, cap=cap)

    with pytest.raises(CmsAuthError):
        asyncio.run(in_call(pool.get(A, "/page")))

    assert cms.sent == []


def test_an_allowance_taken_ahead_is_used_once_or_given_back() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    cms = StubCms()
    pool = make_pool(limiter, cms=cms)

    async def run() -> None:
        async with pool.allowance(A):
            assert limiter.available(A) == 9
        assert limiter.available(A) == 10
        async with pool.allowance(A) as allowance:
            await pool.get(A, "/file", allowance=allowance)
            assert limiter.available(A) == 9
            await pool.get(A, "/file", allowance=allowance)
        assert limiter.available(A) == 8

    asyncio.run(run())

    assert cms.sent == ["/file", "/file"]


# Portal requests: the worker thread ---------------------------------------------


def detail_data(courses: int) -> FakeDetailData:
    numbers = range(1, courses + 1)
    return FakeDetailData(
        grade_courses=[
            FakeGradeCourse(
                str(9000 + n),
                f"FAK-FAKE{n:02}.Fake Course {n:02}",
                "80",
                [FakeGradeRow("Quiz", f"Quiz of {n:02}", f"{n} / 20", "Fake TA")],
            )
            for n in numbers
        ],
        attendance_courses=[
            FakeAttendanceCourse(
                str(900000 + n),
                f"Winter 2026 - FAKE {100 + n} - Fake Course {n:02}",
                [
                    FakeSession(
                        "Attended",
                        f"L01 - FAKE {100 + n} - Fake Course {n:02} L - 1FS P001 "
                        f"Practical @2026.10.{n:02} - Regular - Slot1 - 1h",
                    )
                ],
            )
            for n in numbers
        ],
    )


def portal_server(
    fake_cms: FakeCms, fake_portal: FakePortal, limiter: RateLimiter
) -> GiuServer:
    settings = load_settings(
        {
            "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": FAKE_PASSWORD,
        }
    )

    class GradesOn:
        def has_grade_access(self, user_id: str) -> bool:
            return True

    def pool_factory(source: CredentialSource) -> SessionPool:
        return SessionPool(
            source,
            client_factory=lambda c: CmsClient(
                c.username, c.nt_hash, transport=fake_cms
            ),
            portal_client_factory=lambda c: PortalClient(
                c.username,
                c.nt_hash,
                transport=fake_portal,
                kill_switch=KillSwitch(),
                portal_kill_switch=PortalKillSwitch(),
            ),
            rate_limiter=limiter,
            global_limiter=no_cap(),
            portal_global_limiter=no_cap(),
        )

    return create_dev_server(
        settings, pool_factory=pool_factory, grade_access=GradesOn()
    )


def run_calls(
    server: GiuServer, calls: list[tuple[str, dict[str, Any]]]
) -> list[CallToolResult]:
    """Every call at once, as an AI app does for one question."""

    async def run() -> list[CallToolResult]:
        async with Client(server) as client:
            return await asyncio.gather(
                *(client.call_tool(tool, arguments) for tool, arguments in calls)
            )

    return asyncio.run(run())


ATTENDANCE_6 = [
    ("get_attendance_detail", {"course": f"FAKE {100 + n}"}) for n in range(1, 7)
]
GRADES_6 = [
    ("get_course_grades", {"course": f"Fake Course {n:02}"}) for n in range(1, 7)
]


def own_mark(call: tuple[str, dict[str, Any]]) -> str:
    """What only the answer to `call` shows."""
    match = re.search(r"\d\d$", call[1]["course"])
    assert match is not None
    if call[0] == "get_course_grades":
        return f"Quiz of {match.group()}"
    return f"2026-10-{match.group()}"


def check_answers(
    calls: list[tuple[str, dict[str, Any]]], results: list[CallToolResult]
) -> None:
    marks = {own_mark(call) for call in calls}
    for call, result in zip(calls, results, strict=True):
        assert not result.is_error, text(result)
        shown = {mark for mark in marks if mark in text(result)}
        assert shown == {own_mark(call)}


@pytest.mark.parametrize(
    "calls", [ATTENDANCE_6, GRADES_6], ids=["attendance", "grades"]
)
def test_six_courses_at_once_all_answer_within_the_limit(
    fake_cms: FakeCms, fake_portal: FakePortal, calls: list[tuple[str, dict[str, Any]]]
) -> None:
    fake_portal.serve_detail_pages(detail_data(6))
    clock = WaitingClock()
    started = clock()

    results = run_calls(portal_server(fake_cms, fake_portal, clock.limiter()), calls)

    check_answers(calls, results)
    assert clock() - started <= CALL_MAX_WAIT_SECONDS


def test_calls_that_cannot_fit_say_so_without_sending_a_part(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    fake_portal.serve_detail_pages(detail_data(12))
    clock = WaitingClock()
    limiter = clock.limiter()
    use_up(limiter, DEV_USER_ID)
    clock.advance(6)  # 3 requests: the session's bootstrap.
    calls = [
        ("get_attendance_detail", {"course": f"FAKE {100 + n}"}) for n in range(1, 13)
    ]
    started = clock()

    results = run_calls(portal_server(fake_cms, fake_portal, limiter), calls)

    failed = [text(r) for r in results if r.is_error]
    assert failed and len(failed) < len(calls)
    assert all("**Error `rate_limited`:**" in error for error in failed)
    assert clock() - started <= CALL_MAX_WAIT_SECONDS
    # A refused call sent nothing: every page request belongs to an answer.
    pages = [p for p in fake_portal.paths() if p == ATTENDANCE_DETAIL_PATH]
    assert len(pages) <= 2 * (len(calls) - len(failed))


def test_a_cms_and_portal_burst_shares_the_allowance(fake_portal: FakePortal) -> None:
    clock = WaitingClock()
    cms = StubCms()
    pool = make_pool(clock.limiter(), cms=cms, portal=fake_portal)
    started = clock()

    async def run() -> None:
        await asyncio.gather(
            *(in_call(pool.get(A, f"/cms/{number}")) for number in range(6)),
            *(in_call(pool.portal_get(A, SCHEDULE_PATH)) for _ in range(6)),
        )

    asyncio.run(run())

    assert len(cms.sent) == 6
    assert fake_portal.paths() == [*BOOTSTRAP, *[SCHEDULE_PATH] * 6]
    # 15 requests: a burst of 10, then one every 2 seconds.
    assert clock() - started == pytest.approx(10, abs=1)


def test_a_student_who_leaves_while_a_portal_request_waits_stops_the_thread(
    fake_portal: FakePortal,
) -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)
    pool = make_pool(limiter, portal=fake_portal)

    async def run() -> None:
        call = asyncio.create_task(in_call(pool.portal_get(A, SCHEDULE_PATH)))
        await until(clock.waiting.is_set)
        behind = asyncio.create_task(in_call(pool.portal_get(A, SCHEDULE_PATH)))
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        # Nothing was sent, and the whole allowance is there for the next one, which
        # can only run once the thread has stopped.
        assert fake_portal.requests == []
        clock.advance(8)
        await asyncio.wait_for(behind, 10)

    asyncio.run(run())

    assert fake_portal.paths() == [*BOOTSTRAP, SCHEDULE_PATH]
    assert limiter.available(A) == 0


def test_a_student_who_leaves_while_queued_behind_a_portal_request(
    fake_portal: FakePortal,
) -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)
    pool = make_pool(limiter, portal=fake_portal)

    async def run() -> None:
        first = asyncio.create_task(in_call(pool.portal_get(A, SCHEDULE_PATH)))
        await until(clock.waiting.is_set)
        queued = asyncio.create_task(in_call(pool.portal_get(A, SCHEDULE_PATH)))
        await asyncio.sleep(0.01)
        queued.cancel()
        with pytest.raises(asyncio.CancelledError):
            await queued
        clock.advance(10)
        await asyncio.wait_for(first, 10)
        await asyncio.wait_for(in_call(pool.portal_get(A, SCHEDULE_PATH)), 10)

    asyncio.run(run())

    assert fake_portal.paths() == [*BOOTSTRAP, SCHEDULE_PATH, SCHEDULE_PATH]


def test_a_waiting_portal_request_does_not_slow_another_student(
    fake_portal: FakePortal,
) -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)
    pool = make_pool(limiter, portal=fake_portal)

    async def run() -> None:
        waiting = asyncio.create_task(in_call(pool.portal_get(A, SCHEDULE_PATH)))
        await until(clock.waiting.is_set)
        await asyncio.wait_for(in_call(pool.portal_get(B, SCHEDULE_PATH)), 10)
        # The threads that serve everyone's database calls are all free.
        await asyncio.wait_for(asyncio.to_thread(lambda: None), 10)
        assert not waiting.done()
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)

    asyncio.run(run())

    assert fake_portal.paths() == [*BOOTSTRAP, SCHEDULE_PATH]


def test_signing_in_again_restarts_a_waiting_choice_with_the_new_session(
    fake_portal: FakePortal,
) -> None:
    fake_portal.serve_detail_pages(detail_data(2))
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    pool = make_pool(limiter, portal=fake_portal)
    choices: list[str] = []

    def choose(options: Any) -> str:
        choices.append("called")
        return str(options[1].value)

    async def run() -> str:
        for _ in range(6):
            limiter.acquire(A)
        # Three requests of the four left are the bootstrap, one the page: the wait
        # is for the POST, after the course was chosen.
        call = asyncio.create_task(
            in_call(
                pool.portal_select(
                    A, ATTENDANCE_DETAIL_PATH, [(COURSE_DROPDOWN, choose)]
                )
            )
        )
        await until(clock.waiting.is_set)
        await asyncio.wait_for(pool.reset(A), 10)
        clock.advance(10)
        response = await asyncio.wait_for(call, 10)
        return response.text

    html = asyncio.run(run())

    assert choices == ["called", "called"]
    assert "2026.10.01" in html
    assert fake_portal.paths() == [
        *BOOTSTRAP,
        ATTENDANCE_DETAIL_PATH,
        *BOOTSTRAP,
        ATTENDANCE_DETAIL_PATH,
        ATTENDANCE_DETAIL_PATH,
    ]


def test_closing_the_pool_ends_a_waiting_portal_request(
    fake_portal: FakePortal,
) -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    use_up(limiter)
    pool = make_pool(limiter, portal=fake_portal)

    async def run() -> None:
        call = asyncio.create_task(in_call(pool.portal_get(A, SCHEDULE_PATH)))
        await until(clock.waiting.is_set)
        await asyncio.to_thread(pool.close)
        with pytest.raises(PortalUnavailableError):
            await asyncio.wait_for(call, 10)

    asyncio.run(run())

    assert fake_portal.requests == []


# Tools --------------------------------------------------------------------------


def test_every_tool_waits_except_those_that_give_a_partial_result(
    fake_cms: FakeCms, fake_portal: FakePortal
) -> None:
    clock = WaitingClock()
    limiter = clock.limiter()
    tools = portal_server(fake_cms, fake_portal, limiter)

    use_up(limiter, DEV_USER_ID)
    (status,) = run_calls(tools, [("get_portal_service_status", {})])
    assert "**Error `rate_limited`:**" in text(status)
    assert not clock.waiting.is_set()
    assert fake_portal.requests == []

    (schedule,) = run_calls(tools, [("get_my_schedule", {})])
    assert "rate_limited" not in text(schedule)
    assert clock.waiting.is_set()
    assert fake_portal.paths() == [*BOOTSTRAP, SCHEDULE_PATH]


def test_the_limiter_state_survives_a_context_outside_a_tool_call() -> None:
    clock = WaitingClock(frozen=True)
    limiter = clock.limiter()
    user = UserContext(A, make_pool(limiter))

    async def run() -> None:
        with waiting_allowed():
            pass
        use_up(limiter)
        with pytest.raises(RateLimitedError):
            await user.cms_get("/background")

    asyncio.run(run())

    assert not clock.waiting.is_set()
