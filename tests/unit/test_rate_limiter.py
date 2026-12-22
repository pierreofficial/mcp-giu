import asyncio

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_PATH, FakeCms
from sqlalchemy.exc import OperationalError

from giu_cms_mcp.cms.allow_list import check_request
from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.rate_budget import SharedRateBudget
from giu_cms_mcp.cms.rate_limiter import (
    GlobalLimiter,
    GlobalRateLimiter,
    RateLimitedError,
    RateLimiter,
)
from giu_cms_mcp.cms.session_pool import CmsCredentials, SessionPool
from giu_cms_mcp.config import Secret
from giu_cms_mcp.user_context import UserContext

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

USER_A = "user-a"
USER_B = "user-b"
OTHER_USERNAME = "other.student"
OTHER_PASSWORD = "Other-Passw0rd!"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class FakeCredentialSource:
    def __init__(self, accounts: dict[str, tuple[str, str]]) -> None:
        self._accounts = accounts

    async def credentials(self, user_id: str) -> CmsCredentials:
        username, password = self._accounts[user_id]
        return CmsCredentials(Secret(username), nt_hash_from_password(Secret(password)))

    async def mark_invalid(self, user_id: str) -> None:
        raise AssertionError("no 401 expected")


class FakeSleep:
    """Records each wait; with `advance`, also moves the fake clock past it."""

    def __init__(self, clock: FakeClock, *, advance: bool = True) -> None:
        self.clock = clock
        self.advance = advance
        self.waits: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)
        if self.advance:
            self.clock.now += seconds

    async def wait(self, seconds: float) -> None:
        self(seconds)


def global_limiter(
    clock: FakeClock, sleep: FakeSleep, per_second: float = 5
) -> GlobalRateLimiter:
    return GlobalRateLimiter(
        per_second=per_second, clock=clock, sleep=sleep, async_sleep=sleep.wait
    )


def make_pool(
    clock: FakeClock,
    cms_a: FakeCms,
    cms_b: FakeCms | None = None,
    *,
    global_cap: GlobalLimiter | None = None,
) -> SessionPool:
    source = FakeCredentialSource(
        {
            USER_A: (FAKE_USERNAME, FAKE_PASSWORD),
            USER_B: (OTHER_USERNAME, OTHER_PASSWORD),
        }
    )
    transports = {FAKE_USERNAME: cms_a, OTHER_USERNAME: cms_b or cms_a}

    def factory(credentials: CmsCredentials) -> CmsClient:
        transport = transports[credentials.username.get_secret_value()]
        return CmsClient(credentials.username, credentials.nt_hash, transport=transport)

    return SessionPool(
        source,
        client_factory=factory,
        rate_limiter=RateLimiter(clock=clock),
        # The per-user tests run with a cap too high to matter.
        global_limiter=global_cap or GlobalRateLimiter(per_second=1000, clock=clock),
    )


def allowed(limiter: RateLimiter, user_id: str) -> bool:
    try:
        limiter.acquire(user_id)
    except RateLimitedError:
        return False
    return True


def test_requests_above_the_limit_are_not_sent_and_return_rate_limited(
    fake_cms: FakeCms,
) -> None:
    clock = FakeClock()
    ctx = UserContext(USER_A, make_pool(clock, fake_cms))

    async def run() -> None:
        for _ in range(10):
            assert (await ctx.cms_get(HOME_PATH)).status_code == 200
        sent = len(fake_cms.requests)

        for _ in range(3):
            with pytest.raises(RateLimitedError) as raised:
                await ctx.cms_get(HOME_PATH)
            assert raised.value.code == "rate_limited"
        assert len(fake_cms.requests) == sent

        # A refused request used nothing up: one token later, one request goes out.
        clock.now += 2.0
        assert (await ctx.cms_get(HOME_PATH)).status_code == 200
        assert len(fake_cms.requests) > sent
        with pytest.raises(RateLimitedError):
            await ctx.cms_get(HOME_PATH)

    asyncio.run(run())


def test_at_most_10_at_once_and_30_in_a_minute() -> None:
    clock = FakeClock()
    limiter = RateLimiter(clock=clock)

    # Burst: 10 at once, then nothing until a token refills.
    assert [allowed(limiter, USER_A) for _ in range(11)] == [True] * 10 + [False]

    # Send as fast as allowed, in 0.1 s steps, for five minutes.
    start = clock.now
    sent = [start] * 10
    for step in range(1, 3000):
        clock.now = start + step / 10
        while allowed(limiter, USER_A):
            sent.append(clock.now)
            assert sent.count(clock.now) <= 10

    # At most 30 in any minute, and the full 30 are available each minute.
    for first in range(len(sent)):
        in_window = [t for t in sent[first:] if t < sent[first] + 60]
        assert len(in_window) <= 30
    for minute in range(5):
        lo = start + 60 * minute
        assert len([t for t in sent if lo <= t < lo + 60]) == 30

    # After a long pause, the burst is 10 again, not 30.
    clock.now += 3600
    assert [allowed(limiter, USER_A) for _ in range(11)] == [True] * 10 + [False]


def test_one_user_at_the_limit_does_not_affect_another(fake_cms: FakeCms) -> None:
    cms_b = other_cms()
    clock = FakeClock()
    pool = make_pool(clock, fake_cms, cms_b)

    async def run() -> None:
        for _ in range(10):
            await pool.get(USER_A, HOME_PATH)
        with pytest.raises(RateLimitedError):
            await pool.get(USER_A, HOME_PATH)

        for _ in range(10):
            assert (await pool.get(USER_B, HOME_PATH)).status_code == 200
        with pytest.raises(RateLimitedError):
            await pool.get(USER_B, HOME_PATH)

    asyncio.run(run())

    assert len(cms_b.requests) > 0
    for recorded in cms_b.requests:
        check_request(
            recorded.method, recorded.url, body=recorded.body, headers=recorded.headers
        )


def test_available_counts_what_acquire_would_allow_without_using_it() -> None:
    clock = FakeClock()
    limiter = RateLimiter(clock=clock)
    assert limiter.available(USER_A) == 10

    for _ in range(7):
        limiter.acquire(USER_A)
    assert limiter.available(USER_A) == 3
    assert limiter.available(USER_A) == 3
    assert limiter.available(USER_B) == 10

    for _ in range(3):
        limiter.acquire(USER_A)
    assert limiter.available(USER_A) == 0
    clock.now += 4  # 2 tokens back at 30 per minute
    assert limiter.available(USER_A) == 2
    for _ in range(2):
        limiter.acquire(USER_A)
    with pytest.raises(RateLimitedError):
        limiter.acquire(USER_A)


def other_cms() -> FakeCms:
    return FakeCms(
        bytes.fromhex(nt_hash_from_password(Secret(OTHER_PASSWORD)).get_secret_value()),
        username=OTHER_USERNAME,
    )


def test_global_cap_lets_5_through_at_once_then_waits_for_the_next_slot() -> None:
    clock = FakeClock()
    sleep = FakeSleep(clock)
    limiter = global_limiter(clock, sleep)

    for _ in range(5):
        limiter.acquire()
    assert sleep.waits == []
    start = clock.now
    limiter.acquire()
    assert sleep.waits == [1.0]
    assert clock.now == start + 1.0


def test_global_cap_never_lets_more_than_5_out_in_any_second() -> None:
    clock = FakeClock()
    sleep = FakeSleep(clock)
    limiter = global_limiter(clock, sleep)

    # Three arrivals every 0.3 s for ten seconds, each waiting its turn.
    sent: list[float] = []
    for step in range(34):
        clock.now = max(clock.now, 1000.0 + step * 0.3)
        for _ in range(3):
            limiter.acquire()
            sent.append(clock.now)

    for first in sent:
        assert len([t for t in sent if first <= t < first + 1.0]) <= 5
    assert len([t for t in sent if t < 1010.0]) == 50


def test_global_cap_refuses_at_once_what_it_cannot_send_within_2_seconds() -> None:
    clock = FakeClock()
    sleep = FakeSleep(clock, advance=False)
    limiter = global_limiter(clock, sleep)

    # Arriving together: 5 now, 5 in 1 s, 5 in 2 s; the 16th would wait 3 s.
    for _ in range(15):
        limiter.acquire()
    assert sleep.waits == [1.0] * 5 + [2.0] * 5
    for _ in range(2):
        with pytest.raises(RateLimitedError) as raised:
            limiter.acquire()
        assert raised.value.code == "rate_limited"
    assert len(sleep.waits) == 10

    # A refusal takes no slot: half a second later the wait is still 2.5 s,
    # too long; at 1 s, the 16th gets the slot 3 s after the start.
    clock.now += 0.5
    with pytest.raises(RateLimitedError):
        limiter.acquire()
    clock.now += 0.5
    limiter.acquire()
    assert sleep.waits[-1] == 2.0


def test_global_cap_follows_the_configured_rate() -> None:
    clock = FakeClock()
    sleep = FakeSleep(clock)

    slow = global_limiter(clock, sleep, per_second=2)
    for _ in range(3):
        slow.acquire()
    assert sleep.waits == [1.0]

    sleep.waits.clear()
    half = global_limiter(clock, sleep, per_second=0.5)
    half.acquire()
    half.acquire()
    assert sleep.waits == [2.0]

    with pytest.raises(ValueError):
        GlobalRateLimiter(per_second=0)


def test_requests_of_different_users_share_the_global_cap(fake_cms: FakeCms) -> None:
    cms_b = other_cms()
    clock = FakeClock()
    sleep = FakeSleep(clock, advance=False)
    pool = make_pool(clock, fake_cms, cms_b, global_cap=global_limiter(clock, sleep))

    async def run() -> None:
        for _ in range(3):
            await pool.get(USER_A, HOME_PATH)
        for _ in range(2):
            await pool.get(USER_B, HOME_PATH)
        assert sleep.waits == []

        # The server's 6th request waits for a slot, whoever sends it.
        await pool.get(USER_A, HOME_PATH)
        assert sleep.waits == [1.0]
        for user in [USER_A, USER_B] * 4 + [USER_B]:
            await pool.get(user, HOME_PATH)
        assert sleep.waits == [1.0] * 5 + [2.0] * 5

        # Both users are under their own limit, but the server is over its cap.
        sent = len(fake_cms.requests), len(cms_b.requests)
        with pytest.raises(RateLimitedError):
            await pool.get(USER_A, HOME_PATH)
        with pytest.raises(RateLimitedError):
            await pool.post(USER_B, HOME_PATH, {})
        assert (len(fake_cms.requests), len(cms_b.requests)) == sent

    asyncio.run(run())


class DownEngine:
    """An engine whose database never answers."""

    def raw_connection(self) -> None:
        raise OperationalError("SELECT 1", None, Exception("connection refused"))


def test_live_tool_calls_still_reach_the_cms_while_the_database_is_down(
    fake_cms: FakeCms,
) -> None:
    clock = FakeClock()
    sleep = FakeSleep(clock)
    budget = SharedRateBudget(
        DownEngine(),  # type: ignore[arg-type]
        upstream="cms",
        fallback=global_limiter(clock, sleep),
        clock=clock,
        sleep=sleep,
        async_sleep=sleep.wait,
    )
    ctx = UserContext(USER_A, make_pool(clock, fake_cms, global_cap=budget))

    async def run() -> None:
        for _ in range(6):
            assert (await ctx.cms_get(HOME_PATH)).status_code == 200
        # The process cap took over: five at once, the sixth a second later.
        assert sleep.waits == [1.0]

    asyncio.run(run())


def test_the_per_user_limit_applies_first_and_uses_no_global_slot(
    fake_cms: FakeCms,
) -> None:
    clock = FakeClock()
    sleep = FakeSleep(clock, advance=False)
    # 11 slots at once: one more than a user's burst.
    pool = make_pool(
        clock,
        fake_cms,
        other_cms(),
        global_cap=global_limiter(clock, sleep, per_second=11),
    )

    async def run() -> None:
        for _ in range(10):
            await pool.get(USER_A, HOME_PATH)
        for _ in range(3):
            with pytest.raises(RateLimitedError):
                await pool.get(USER_A, HOME_PATH)
        # The refusals took no global slot: the 11th goes out without a wait.
        await pool.get(USER_B, HOME_PATH)
        assert sleep.waits == []

    asyncio.run(run())
