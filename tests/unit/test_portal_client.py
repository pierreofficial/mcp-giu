"""The student portal client and its session (T088): fake portal, fake clocks."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterator

import pytest
import requests
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_HTML, HOME_PATH, FakeCms, Page
from fake_cms import redirect as redirect_to
from fake_portal import (
    PORTAL_DEFAULT_PATH,
    PORTAL_HOME_PATH,
    SCHEDULE_HTML,
    SCHEDULE_PATH,
    FakePortal,
)
from mcp.server.mcpserver.exceptions import ToolError
from requests.adapters import BaseAdapter

from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.kill_switch import CmsPausedError, KillSwitch
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.rate_limiter import (
    GlobalRateLimiter,
    RateLimitedError,
    RateLimiter,
)
from giu_cms_mcp.cms.session_pool import (
    PORTAL_AUTH_PAUSE_SECONDS,
    CmsCredentials,
    SessionPool,
)
from giu_cms_mcp.config import DEFAULT_PORTAL_USER_AGENT, Secret
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.portal.allow_list import BlockedPortalRequestError
from giu_cms_mcp.portal.client import (
    MAX_REASON_LENGTH,
    MAX_REDIRECTS,
    PortalAuthError,
    PortalClient,
    PortalServiceClosed,
    PortalUnavailableError,
    closed_reason,
)
from giu_cms_mcp.portal.kill_switch import (
    PortalKillSwitch,
    PortalPausedError,
    configure_portal_kill_switch,
    current_portal_kill_switch,
)
from giu_cms_mcp.tools.output import portal_errors, portal_tool_error
from giu_cms_mcp.user_context import UserContext

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

USER = "user-a"
WRONG_PASSWORD = "Wrong-Passw0rd!"
CLOSED = "/WWW/SystemMessage.aspx?err=Change+group+is+closed%0Auntil+week+3."
BOOTSTRAP = ["/", PORTAL_DEFAULT_PATH, PORTAL_HOME_PATH]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Unreachable(BaseAdapter):
    """A transport whose every request fails, like a portal that doesn't answer."""

    def send(  # type: ignore[override]
        self, request: requests.PreparedRequest, **kwargs: object
    ) -> requests.Response:
        raise requests.ConnectionError("fake connection refused")

    def close(self) -> None:
        pass


class Source:
    """Credentials for one fake student; records invalidations."""

    def __init__(self) -> None:
        self.invalidated: list[str] = []

    async def credentials(self, user_id: str) -> CmsCredentials:
        return CmsCredentials(
            Secret(FAKE_USERNAME), nt_hash_from_password(Secret(FAKE_PASSWORD))
        )

    async def mark_invalid(self, user_id: str) -> None:
        self.invalidated.append(user_id)


def client(
    transport: BaseAdapter,
    *,
    kill_switch: KillSwitch | None = None,
    portal_kill_switch: PortalKillSwitch | None = None,
    user_agent: str = DEFAULT_PORTAL_USER_AGENT,
    password: str = FAKE_PASSWORD,
) -> PortalClient:
    return PortalClient(
        Secret(FAKE_USERNAME),
        nt_hash_from_password(Secret(password)),
        transport=transport,
        user_agent=user_agent,
        kill_switch=kill_switch or KillSwitch(),
        portal_kill_switch=portal_kill_switch or PortalKillSwitch(),
    )


def pool(
    fake_portal: FakePortal,
    fake_cms: FakeCms | None = None,
    *,
    clock: Clock | None = None,
    rate_limiter: RateLimiter | None = None,
    global_limiter: GlobalRateLimiter | None = None,
    portal_global_limiter: GlobalRateLimiter | None = None,
    on_portal_refused: Callable[[str], Awaitable[object]] | None = None,
) -> tuple[SessionPool, Source]:
    source = Source()

    def cms_factory(credentials: CmsCredentials) -> CmsClient:
        return CmsClient(
            credentials.username,
            credentials.nt_hash,
            transport=fake_cms or FakeCms(b""),
        )

    def portal_factory(credentials: CmsCredentials) -> PortalClient:
        return PortalClient(
            credentials.username,
            credentials.nt_hash,
            transport=fake_portal,
            kill_switch=KillSwitch(),
            portal_kill_switch=PortalKillSwitch(),
        )

    return (
        SessionPool(
            source,
            client_factory=cms_factory,
            portal_client_factory=portal_factory,
            rate_limiter=rate_limiter,
            global_limiter=global_limiter,
            portal_global_limiter=portal_global_limiter,
            clock=clock or Clock(),
            on_portal_refused=on_portal_refused,
        ),
        source,
    )


def wrong_password(portal: FakePortal) -> None:
    """The portal stops accepting the stored hash (or never did)."""
    portal._nt_hash = bytes.fromhex(
        nt_hash_from_password(Secret(WRONG_PASSWORD)).get_secret_value()
    )
    portal.authenticated = False


def test_first_get_bootstraps_the_session_then_reads_the_page(
    fake_portal: FakePortal,
) -> None:
    portal = client(fake_portal)
    hops: list[None] = []

    response = portal.get(SCHEDULE_PATH, on_request=lambda: hops.append(None))

    assert response.status_code == 200
    assert response.text == SCHEDULE_HTML
    assert fake_portal.paths() == [*BOOTSTRAP, SCHEDULE_PATH]
    # Each page request and redirect hop is counted; the NTLM legs are not.
    assert len(hops) == 4
    assert len(fake_portal.authenticate_messages()) == 1
    assert portal.warm


def test_a_warm_session_reads_the_page_directly(fake_portal: FakePortal) -> None:
    portal = client(fake_portal)
    portal.get(SCHEDULE_PATH)
    sent = len(fake_portal.requests)
    hops: list[None] = []

    portal.get(SCHEDULE_PATH, on_request=lambda: hops.append(None))

    assert fake_portal.paths()[len(BOOTSTRAP) + 1 :] == [SCHEDULE_PATH]
    assert len(fake_portal.requests) == sent + 1
    assert len(hops) == 1


def test_login_bootstraps_without_a_page(fake_portal: FakePortal) -> None:
    portal = client(fake_portal)

    portal.login()

    assert fake_portal.paths() == BOOTSTRAP
    assert portal.warm


@pytest.mark.parametrize("user_agent", [DEFAULT_PORTAL_USER_AGENT, "Fake Agent/1.0"])
def test_every_request_carries_the_configured_user_agent(
    fake_portal: FakePortal, user_agent: str
) -> None:
    portal = client(fake_portal, user_agent=user_agent)

    portal.get(SCHEDULE_PATH)

    assert len(fake_portal.requests) > 4  # the handshake legs too
    assert {r.headers["User-Agent"] for r in fake_portal.requests} == {user_agent}


def test_an_expired_session_is_bootstrapped_again_once(
    fake_portal: FakePortal, caplog: pytest.LogCaptureFixture
) -> None:
    portal = client(fake_portal)
    portal.get(SCHEDULE_PATH)
    answers = iter([redirect_to(PORTAL_DEFAULT_PATH), Page(body=SCHEDULE_HTML)])
    fake_portal.handlers[SCHEDULE_PATH] = lambda request: next(answers)

    with caplog.at_level(logging.INFO, logger="giu_cms_mcp.portal.client"):
        response = portal.get(SCHEDULE_PATH)

    assert response.text == SCHEDULE_HTML
    assert fake_portal.paths()[len(BOOTSTRAP) + 1 :] == [
        SCHEDULE_PATH,
        PORTAL_DEFAULT_PATH,
        PORTAL_HOME_PATH,
        SCHEDULE_PATH,
    ]
    assert "portal_session_restarted" in [r.getMessage() for r in caplog.records]


def test_a_session_that_keeps_expiring_is_not_retried_again(
    fake_portal: FakePortal,
) -> None:
    portal = client(fake_portal)
    portal.login()
    fake_portal.pages[SCHEDULE_PATH] = redirect_to(PORTAL_DEFAULT_PATH)

    response = portal.get(SCHEDULE_PATH)

    # Two tries, then the caller gets what the portal answered (its home page);
    # the tool's parser reports a layout change rather than looping.
    assert fake_portal.paths()[len(BOOTSTRAP) :].count(SCHEDULE_PATH) == 2
    assert response.text != SCHEDULE_HTML


@pytest.mark.parametrize(
    "location",
    [CLOSED, "https://portal.giu-uni.de" + CLOSED, "/www/systemmessage.aspx?err=x"],
)
def test_a_closed_service_is_reported_and_its_message_page_never_opened(
    fake_portal: FakePortal, location: str
) -> None:
    portal = client(fake_portal)
    fake_portal.pages[SCHEDULE_PATH] = redirect_to(location)

    with pytest.raises(PortalServiceClosed) as error:
        portal.get(SCHEDULE_PATH)

    assert error.value.path == SCHEDULE_PATH
    if location.endswith("x"):
        assert error.value.reason == "x"
    else:
        assert error.value.reason == "Change group is closed until week 3."
    assert "SystemMessage" not in " ".join(fake_portal.paths())
    assert error.value.code == "service_closed"


@pytest.mark.parametrize(
    ("location", "reason"),
    [
        ("/WWW/SystemMessage.aspx", ""),
        ("/WWW/SystemMessage.aspx?err=", ""),
        ("/WWW/SystemMessage.aspx?err=a%00b%1b%5B31m++c", "a b [31m c"),
        ("/WWW/SystemMessage.aspx?err=" + "x" * 500, "x" * MAX_REASON_LENGTH),
    ],
)
def test_closed_reason_is_cleaned_and_shortened(location: str, reason: str) -> None:
    assert closed_reason(location) == reason


def test_a_401_is_not_retried_and_stops_the_client(fake_portal: FakePortal) -> None:
    portal = client(fake_portal, password=WRONG_PASSWORD)

    with pytest.raises(PortalAuthError):
        portal.get(SCHEDULE_PATH)
    sent = len(fake_portal.requests)
    with pytest.raises(PortalAuthError):
        portal.get(SCHEDULE_PATH)

    assert len(fake_portal.authenticate_messages()) == 1
    assert len(fake_portal.requests) == sent
    assert portal.invalid


@pytest.mark.parametrize(
    "path",
    [
        "/GIUb/EXTStudent/BusReservation_m.aspx",
        "/GIUb/EXTStudent/AccountAccess.aspx",
        "/WWW/SystemMessage.aspx",
        "/apps/student/HomePageStn.aspx",
    ],
)
def test_a_page_off_the_allow_list_is_never_sent(
    fake_portal: FakePortal, path: str
) -> None:
    portal = client(fake_portal)
    portal.login()
    sent = len(fake_portal.requests)

    with pytest.raises(BlockedPortalRequestError):
        portal.get(path)

    assert len(fake_portal.requests) == sent


@pytest.mark.parametrize(
    "location",
    ["/GIUb/EXTStudent/BusReservation_m.aspx", "https://cms.giu-uni.de/apps/student/"],
)
def test_a_redirect_off_the_allow_list_is_never_followed(
    fake_portal: FakePortal, location: str
) -> None:
    portal = client(fake_portal)
    fake_portal.pages[SCHEDULE_PATH] = redirect_to(location)

    with pytest.raises(BlockedPortalRequestError):
        portal.get(SCHEDULE_PATH)

    assert fake_portal.paths()[-1] == SCHEDULE_PATH


def test_an_error_status_is_unavailable(fake_portal: FakePortal) -> None:
    portal = client(fake_portal)
    fake_portal.pages[SCHEDULE_PATH] = Page(status=500, body="Fake server error")

    with pytest.raises(PortalUnavailableError) as error:
        portal.get(SCHEDULE_PATH)

    assert error.value.status == 500


def test_a_redirect_loop_stops(fake_portal: FakePortal) -> None:
    portal = client(fake_portal)
    portal.login()
    fake_portal.pages[SCHEDULE_PATH] = redirect_to(SCHEDULE_PATH)

    with pytest.raises(PortalUnavailableError):
        portal.get(SCHEDULE_PATH)

    assert fake_portal.paths()[len(BOOTSTRAP) :] == [SCHEDULE_PATH] * (
        MAX_REDIRECTS + 1
    )


def test_a_network_failure_is_unavailable_and_names_no_url() -> None:
    portal = client(Unreachable())

    with pytest.raises(PortalUnavailableError) as error:
        portal.get(SCHEDULE_PATH)

    assert error.value.status is None
    assert error.value.__cause__ is None
    assert "portal.giu-uni.de" not in str(error.value)


@pytest.mark.parametrize("which", ["cms", "portal"])
def test_either_kill_switch_stops_every_request(
    fake_portal: FakePortal, which: str, caplog: pytest.LogCaptureFixture
) -> None:
    on = (lambda: True) if which == "cms" else (lambda: False)
    portal = client(
        fake_portal,
        kill_switch=KillSwitch(on, max_age=0),
        portal_kill_switch=PortalKillSwitch(lambda: which == "portal", max_age=0),
    )

    with caplog.at_level(logging.INFO), pytest.raises(CmsPausedError) as error:
        portal.get(SCHEDULE_PATH)

    assert fake_portal.requests == []
    events = [r.getMessage() for r in caplog.records]
    if which == "portal":
        assert isinstance(error.value, PortalPausedError)
        assert "portal_request_paused" in events
        assert "portal_switch_on" in events
    else:
        assert not isinstance(error.value, PortalPausedError)
        assert "cms_request_paused" in events


def test_the_process_portal_switch_is_used_by_default(fake_portal: FakePortal) -> None:
    previous = configure_portal_kill_switch(PortalKillSwitch(forced=True))
    try:
        assert current_portal_kill_switch().forced
        portal = PortalClient(
            Secret(FAKE_USERNAME),
            nt_hash_from_password(Secret(FAKE_PASSWORD)),
            transport=fake_portal,
            kill_switch=KillSwitch(),
        )
        with pytest.raises(PortalPausedError):
            portal.get(SCHEDULE_PATH)
    finally:
        configure_portal_kill_switch(previous)

    assert fake_portal.requests == []


def test_logs_name_the_path_only(
    fake_portal: FakePortal, caplog: pytest.LogCaptureFixture
) -> None:
    portal = client(fake_portal)
    fake_portal.pages[SCHEDULE_PATH + "?v=fake-query-secret"] = redirect_to(CLOSED)

    with caplog.at_level(logging.DEBUG), pytest.raises(PortalServiceClosed):
        portal.get(SCHEDULE_PATH + "?v=fake-query-secret")

    requests_logged = [r for r in caplog.records if r.getMessage() == "portal_request"]
    assert [r.__dict__["path"] for r in requests_logged][-1] == SCHEDULE_PATH
    everything = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "fake-query-secret" not in everything
    assert "Change group" not in everything
    assert FAKE_USERNAME not in everything
    hash_hex = nt_hash_from_password(Secret(FAKE_PASSWORD)).get_secret_value()
    assert hash_hex not in everything.lower()
    assert FAKE_PASSWORD not in everything
    assert FAKE_USERNAME not in repr(portal)


def test_pool_portal_get_reuses_one_session_per_user(fake_portal: FakePortal) -> None:
    sessions, _ = pool(fake_portal)
    ctx = UserContext(USER, sessions)

    async def run() -> None:
        first = await ctx.portal_get(SCHEDULE_PATH)
        second = await ctx.portal_get(SCHEDULE_PATH)
        assert first.text == second.text == SCHEDULE_HTML
        assert await sessions.portal_session(USER) is await sessions.portal_session(
            USER
        )

    asyncio.run(run())

    assert fake_portal.paths() == [*BOOTSTRAP, SCHEDULE_PATH, SCHEDULE_PATH]
    assert len(fake_portal.authenticate_messages()) == 1


def test_portal_and_cms_requests_share_one_rate_limit(
    fake_portal: FakePortal, fake_cms: FakeCms
) -> None:
    clock = Clock()
    sessions, _ = pool(
        fake_portal,
        fake_cms,
        rate_limiter=RateLimiter(clock=clock),
        global_limiter=GlobalRateLimiter(per_second=1000, clock=clock),
        portal_global_limiter=GlobalRateLimiter(per_second=1000, clock=clock),
        clock=clock,
    )
    ctx = UserContext(USER, sessions)
    start = clock.now

    async def run() -> None:
        # The bootstrap and the page are 4 portal requests; 6 more pages make
        # 10, the whole burst.
        (await ctx.portal_get(SCHEDULE_PATH)).close()
        for _ in range(6):
            (await ctx.portal_get(SCHEDULE_PATH)).close()
        assert sessions.available_requests(USER) == 0
        sent = len(fake_portal.requests)
        with pytest.raises(RateLimitedError):
            await ctx.portal_get(SCHEDULE_PATH)
        with pytest.raises(RateLimitedError):
            await ctx.cms_get(HOME_PATH)
        assert len(fake_portal.requests) == sent
        # 20 CMS requests in the same minute use up the 30.
        for _ in range(20):
            clock.now += 2
            (await ctx.cms_get(HOME_PATH)).close()
        clock.now += 2
        with pytest.raises(RateLimitedError):
            await ctx.portal_get(SCHEDULE_PATH)
        with pytest.raises(RateLimitedError):
            await ctx.cms_get(HOME_PATH)
        # Once the first ten leave the window, the portal works again.
        clock.now = start + 61
        (await ctx.portal_get(SCHEDULE_PATH)).close()

    asyncio.run(run())

    assert fake_cms.requests[-1].url.endswith(HOME_PATH)


def test_portal_requests_pass_their_own_global_cap_one_per_hop(
    fake_portal: FakePortal, fake_cms: FakeCms
) -> None:
    clock = Clock()
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        clock.now += seconds

    # A wait of more than 1 s is refused, to see a refusal without 15 requests.
    portal_cap = GlobalRateLimiter(clock=clock, sleep=sleep, max_wait=1.0)
    cms_cap = GlobalRateLimiter(clock=clock, sleep=sleep)
    sessions, _ = pool(
        fake_portal,
        fake_cms,
        clock=clock,
        rate_limiter=RateLimiter(clock=clock),
        global_limiter=cms_cap,
        portal_global_limiter=portal_cap,
    )
    ctx = UserContext(USER, sessions)

    async def run() -> None:
        # The bootstrap's three hops and the page take 4 slots, the next page 1.
        (await ctx.portal_get(SCHEDULE_PATH)).close()
        (await ctx.portal_get(SCHEDULE_PATH)).close()
        assert waits == []
        # The CMS has its own cap: the portal's full second doesn't slow it.
        (await ctx.cms_get(HOME_PATH)).close()
        assert waits == []
        # The 6th portal request waits for the next second, in the client's thread.
        (await ctx.portal_get(SCHEDULE_PATH)).close()
        assert waits == [1.0]

    asyncio.run(run())

    assert fake_portal.paths() == [*BOOTSTRAP, *[SCHEDULE_PATH] * 3]
    sent = len(fake_portal.requests)
    for _ in range(4):
        assert portal_cap.reserve() == 0.0
    for _ in range(5):
        portal_cap.reserve()

    async def over_the_cap() -> None:
        with pytest.raises(RateLimitedError):
            await ctx.portal_get(SCHEDULE_PATH)

    asyncio.run(over_the_cap())
    assert len(fake_portal.requests) == sent


def test_a_portal_401_pauses_that_student_for_an_hour_only(
    fake_portal: FakePortal, fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock()
    sessions, source = pool(fake_portal, fake_cms, clock=clock)
    ctx = UserContext(USER, sessions)
    wrong_password(fake_portal)

    async def run() -> None:
        with caplog.at_level(logging.WARNING), pytest.raises(PortalAuthError):
            await ctx.portal_get(SCHEDULE_PATH)
        sent = len(fake_portal.requests)

        clock.now += PORTAL_AUTH_PAUSE_SECONDS - 1
        with pytest.raises(PortalAuthError):
            await ctx.portal_get(SCHEDULE_PATH)
        assert len(fake_portal.requests) == sent
        # The CMS keeps working with the same credentials.
        assert (await ctx.cms_get(HOME_PATH)).text == HOME_HTML

        fake_portal._nt_hash = fake_cms._nt_hash
        clock.now += 1
        assert (await ctx.portal_get(SCHEDULE_PATH)).text == SCHEDULE_HTML

    asyncio.run(run())

    assert source.invalidated == []
    assert len(fake_portal.authenticate_messages()) == 2
    paused = [r for r in caplog.records if r.getMessage() == "portal_user_paused"]
    assert [r.__dict__["seconds"] for r in paused] == [PORTAL_AUTH_PAUSE_SECONDS]
    assert USER not in str(paused[0].__dict__)


def test_a_portal_401_calls_the_refused_hook_once_and_survives_its_failure(
    fake_portal: FakePortal, caplog: pytest.LogCaptureFixture
) -> None:
    calls: list[str] = []

    async def on_portal_refused(user_id: str) -> None:
        calls.append(user_id)
        raise RuntimeError(f"database down for {user_id}")

    sessions, source = pool(fake_portal, on_portal_refused=on_portal_refused)
    ctx = UserContext(USER, sessions)
    wrong_password(fake_portal)

    async def run() -> None:
        for _ in range(2):
            with pytest.raises(PortalAuthError):
                await ctx.portal_get(SCHEDULE_PATH)

    with caplog.at_level(logging.WARNING):
        asyncio.run(run())

    assert calls == [USER]
    assert source.invalidated == []
    [failed] = [
        r for r in caplog.records if r.getMessage() == "portal_refused_hook_failed"
    ]
    assert failed.__dict__["error"] == "RuntimeError"
    assert USER not in str(failed.__dict__)


def test_reconnecting_lifts_the_portal_pause(fake_portal: FakePortal) -> None:
    sessions, _ = pool(fake_portal)
    ctx = UserContext(USER, sessions)
    correct = fake_portal._nt_hash
    wrong_password(fake_portal)

    async def run() -> None:
        with pytest.raises(PortalAuthError):
            await ctx.portal_get(SCHEDULE_PATH)
        fake_portal._nt_hash = correct
        await sessions.reset(USER)
        assert (await ctx.portal_get(SCHEDULE_PATH)).text == SCHEDULE_HTML

    asyncio.run(run())


def test_a_student_refused_by_the_cms_sends_nothing_to_the_portal(
    fake_portal: FakePortal, fake_cms: FakeCms
) -> None:
    sessions, source = pool(fake_portal, fake_cms)
    ctx = UserContext(USER, sessions)
    fake_cms._nt_hash = b"\x00" * 16

    async def run() -> None:
        with pytest.raises(CmsAuthError):
            await ctx.cms_get(HOME_PATH)
        with pytest.raises(CmsAuthError):
            await ctx.portal_get(SCHEDULE_PATH)

    asyncio.run(run())

    assert source.invalidated == [USER]
    assert fake_portal.requests == []


@pytest.mark.parametrize(
    ("error", "code", "words"),
    [
        (
            PortalServiceClosed(SCHEDULE_PATH, "Closed *until* <b>week 3</b>"),
            "service_closed",
            "The portal says: Closed \\*until\\* \\<b>week 3\\</b>",
        ),
        (PortalServiceClosed(SCHEDULE_PATH, ""), "service_closed", "is closed"),
        (PortalAuthError(), "auth_invalid", "CMS connection is not affected"),
        (PortalUnavailableError(503), "portal_unavailable", "didn't answer"),
        (requests.ConnectionError("x"), "portal_unavailable", "didn't answer"),
        (PortalPausedError(), "cms_paused", "student portal"),
        (CmsPausedError(), "cms_paused", "student portal"),
        (RateLimitedError(), "rate_limited", "portal requests"),
        (LayoutChanged("schedule"), "layout_changed", "portal page changed"),
    ],
)
def test_portal_errors_become_tool_errors(
    error: Exception, code: str, words: str
) -> None:
    with pytest.raises(ToolError) as raised, portal_errors():
        raise error

    text = str(raised.value)
    assert text.startswith(f"**Error `{code}`:**")
    assert words in text
    assert raised.value.__cause__ is None


def test_portal_errors_leave_other_failures_alone() -> None:
    assert portal_tool_error(ValueError("x")) is None
    assert portal_tool_error(BlockedPortalRequestError("GET", "/x")) is None
    with pytest.raises(ValueError), portal_errors():
        raise ValueError("a bug")


@pytest.fixture(autouse=True)
def restore_portal_switch() -> Iterator[None]:
    previous = current_portal_kill_switch()
    yield
    configure_portal_kill_switch(previous)
