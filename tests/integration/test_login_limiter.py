"""The login attempt limiter (T055) against the Postgres named by DATABASE_URL."""

import asyncio
import re
import time
from collections.abc import Iterator
from datetime import timedelta
from html import unescape
from uuid import UUID

import httpx2
import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms
from hosted_app import serve
from mcp.server.auth.provider import AccessToken
from sqlalchemy import Engine, select, text

from giu_cms_mcp.auth.login_limiter import (
    FAILURE_DELAYS,
    IP_WINDOW,
    MAX_ATTEMPTS_PER_IP,
    MAX_FAILURES_PER_USERNAME,
    USERNAME_WINDOW,
    PostgresLoginLimiter,
)
from giu_cms_mcp.auth.oauth import LOGIN_PATH, ConnectionGrant, PendingAuthorization
from giu_cms_mcp.auth.vault import KeyedHasher
from giu_cms_mcp.config import Secret
from giu_cms_mcp.store.login_attempts import login_attempts
from giu_cms_mcp.web.app import (
    NoCredentialVault,
    WebSettings,
    create_hosted_server,
    create_web_app,
)
from giu_cms_mcp.web.login import (
    CmsCredentialCheck,
    LoginAttempt,
    LoginOutcome,
    LoginPage,
    SignedInStudent,
    add_login_page,
    load_strings,
)

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

HMAC_KEY = Secret(b"integration-test-hmac-key-" * 2)
USERNAME = "Jane.Doe-T055"
IP = "203.0.113.7"
OTHER_IP = "198.51.100.9"
TEXT = load_strings()


class FakeClock:
    def __init__(self) -> None:
        self.now = time.time()

    def __call__(self) -> float:
        return self.now

    def advance(self, delta: timedelta | float) -> None:
        if isinstance(delta, timedelta):
            delta = delta.total_seconds()
        self.now += delta


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE login_attempts"))
    yield migrated_engine


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def hasher() -> KeyedHasher:
    return KeyedHasher(HMAC_KEY)


@pytest.fixture
def limiter(
    engine: Engine, hasher: KeyedHasher, clock: FakeClock
) -> PostgresLoginLimiter:
    return PostgresLoginLimiter(engine, hasher, clock=clock)


def attempt(username: str = USERNAME, ip: str | None = IP) -> LoginAttempt:
    return LoginAttempt(Secret(username), ip)


def retry_after(limiter: PostgresLoginLimiter, a: LoginAttempt) -> float | None:
    return asyncio.run(limiter.retry_after(a))


def record(
    limiter: PostgresLoginLimiter, a: LoginAttempt, outcome: LoginOutcome
) -> None:
    asyncio.run(limiter.record(a, outcome))


def fail(limiter: PostgresLoginLimiter, a: LoginAttempt) -> None:
    assert retry_after(limiter, a) is None
    record(limiter, a, LoginOutcome.WRONG_CREDENTIALS)


def concurrently(
    limiter: PostgresLoginLimiter, attempts: list[LoginAttempt]
) -> list[float | None]:
    async def check_all() -> list[float | None]:
        return list(await asyncio.gather(*map(limiter.retry_after, attempts)))

    return asyncio.run(check_all())


def row_count(engine: Engine) -> int:
    with engine.connect() as connection:
        return len(connection.execute(select(login_attempts.c.id)).all())


# The login page with the real limiter: the acceptance criterion end to end.


class OneRequest:
    """One waiting `/authorize` request, never completed (the password is wrong)."""

    def pending_authorization(self, request_id: str) -> PendingAuthorization | None:
        return PendingAuthorization(
            request_id=request_id,
            client_id="client-1",
            client_name="Claude",
            scopes=["cms.read"],
            resource=WebSettings().resource_url,
            code_challenge="challenge",
            redirect_uri="https://client.example/callback",
            redirect_uri_provided_explicitly=True,
            state="s",
            expires_at=time.time() + 600,
        )

    async def complete_authorization(
        self, request_id: str, grant: ConnectionGrant
    ) -> str:
        return "https://client.example/callback?code=c&state=s"

    def deny_authorization(self, request_id: str) -> str:
        return "https://client.example/callback?error=access_denied&state=s"


class NoVault:
    async def create_connection(
        self, student: SignedInStudent, connection_key: Secret[bytes]
    ) -> ConnectionGrant:
        return ConnectionGrant(UUID(int=1), UUID(int=2), connection_key)

    async def discard_connection(self, grant: ConnectionGrant) -> None:
        return None


class NoTokens:
    async def verify_token(self, token: str) -> AccessToken | None:
        return None


def test_five_failures_block_the_sixth_without_a_cms_request(
    fake_cms: FakeCms, limiter: PostgresLoginLimiter, clock: FakeClock
) -> None:
    settings = WebSettings()
    page = LoginPage(
        OneRequest(),
        public_url=settings.public_url,
        vault=NoVault(),
        check=CmsCredentialCheck(transport=fake_cms),
        limiter=limiter,
    )
    server = create_hosted_server(
        settings, token_verifier=NoTokens(), source=NoCredentialVault()
    )
    add_login_page(server, page)

    def submit(browser: httpx2.Client, csrf: str, password: str) -> httpx2.Response:
        return browser.post(
            LOGIN_PATH,
            data={
                "request": "req-1",
                "csrf": csrf,
                "username": FAKE_USERNAME,
                "password": password,
                "action": "connect",
            },
        )

    with (
        serve(create_web_app(settings, server)) as url,
        httpx2.Client(base_url=url) as browser,
    ):
        form = browser.get(LOGIN_PATH, params={"request": "req-1"})
        match = re.search(r'name="csrf" value="([^"]+)"', form.text)
        assert match
        csrf = match.group(1)
        for delay in (*FAILURE_DELAYS, None):
            response = submit(browser, csrf, "wrong password")
            assert response.status_code == 200
            assert TEXT["wrong_credentials"] in unescape(response.text)
            if delay is not None:
                clock.advance(delay)
        sent = len(fake_cms.authenticate_messages())

        # The 6th, even with the right password, gets a wait and no CMS request.
        blocked = submit(browser, csrf, FAKE_PASSWORD)

    assert sent == MAX_FAILURES_PER_USERNAME
    assert len(fake_cms.authenticate_messages()) == sent
    assert blocked.status_code == 429
    elapsed = sum(d.total_seconds() for d in FAILURE_DELAYS)
    assert blocked.headers["retry-after"] == str(
        int(USERNAME_WINDOW.total_seconds() - elapsed)
    )
    assert "Too many attempts. Try again in 15 minutes." in unescape(blocked.text)


# The username limit and the escalating delay.


def test_the_delays_after_failures_are_1_2_4_then_8_seconds(
    limiter: PostgresLoginLimiter, clock: FakeClock
) -> None:
    a = attempt()
    for expected in (1, 2, 4, 8):
        fail(limiter, a)
        assert retry_after(limiter, a) == pytest.approx(expected)
        clock.advance(expected - 0.5)
        assert retry_after(limiter, a) == pytest.approx(0.5)
        clock.advance(0.5)
    fail(limiter, a)

    # The 5th failure blocks the username until the 1st leaves the 15-minute window.
    elapsed = 1 + 2 + 4 + 8
    assert retry_after(limiter, a) == pytest.approx(15 * 60 - elapsed)
    clock.advance(timedelta(minutes=15) - timedelta(seconds=elapsed))
    assert retry_after(limiter, a) is None


def test_the_username_limit_ignores_the_ip_and_the_case(
    limiter: PostgresLoginLimiter, clock: FakeClock
) -> None:
    for i, delay in enumerate((*FAILURE_DELAYS, timedelta(0))):
        fail(limiter, attempt(USERNAME.upper(), f"192.0.2.{i}"))
        clock.advance(delay)

    wait = retry_after(limiter, attempt(USERNAME.lower(), OTHER_IP))
    assert wait is not None and wait > 14 * 60
    assert retry_after(limiter, attempt("someone.else", OTHER_IP)) is None


def test_a_success_resets_the_failures(
    limiter: PostgresLoginLimiter, clock: FakeClock
) -> None:
    a = attempt()
    for delay in FAILURE_DELAYS:
        fail(limiter, a)
        clock.advance(delay)
    assert retry_after(limiter, a) is None
    record(limiter, a, LoginOutcome.SUCCEEDED)

    fail(limiter, a)
    assert retry_after(limiter, a) == pytest.approx(1)


def test_an_unavailable_cms_is_not_a_failure(
    limiter: PostgresLoginLimiter,
) -> None:
    a = attempt()
    for _ in range(MAX_FAILURES_PER_USERNAME + 1):
        assert retry_after(limiter, a) is None
        record(limiter, a, LoginOutcome.CMS_UNAVAILABLE)


# The IP limit.


def test_twenty_attempts_per_ip_an_hour_whatever_the_username(
    limiter: PostgresLoginLimiter, clock: FakeClock
) -> None:
    for i in range(MAX_ATTEMPTS_PER_IP):
        a = attempt(f"student-{i}")
        assert retry_after(limiter, a) is None
        record(limiter, a, LoginOutcome.SUCCEEDED)
        clock.advance(60)

    # Blocked although this username has never failed, until the 1st leaves the hour.
    wait = retry_after(limiter, attempt("student-new"))
    assert wait is not None
    assert wait == pytest.approx(IP_WINDOW.total_seconds() - MAX_ATTEMPTS_PER_IP * 60)
    assert retry_after(limiter, attempt("student-new", OTHER_IP)) is None
    clock.advance(wait)
    assert retry_after(limiter, attempt("student-new2")) is None


def test_ipv6_clients_count_per_64_and_unknown_ips_share_one_limit(
    limiter: PostgresLoginLimiter,
) -> None:
    for i in range(MAX_ATTEMPTS_PER_IP):
        a = attempt(f"student-{i}", f"2001:db8:1:2::{i + 1:x}")
        assert retry_after(limiter, a) is None
        record(limiter, a, LoginOutcome.SUCCEEDED)
        b = attempt(f"student-{i}", None)
        assert retry_after(limiter, b) is None
        record(limiter, b, LoginOutcome.SUCCEEDED)

    assert retry_after(limiter, attempt("x", "2001:db8:1:2:ffff::1")) is not None
    assert retry_after(limiter, attempt("x", "2001:db8:1:3::1")) is None
    assert retry_after(limiter, attempt("y", None)) is not None


# Concurrency, storage and pruning.


def test_concurrent_attempts_cannot_pass_the_username_limit(
    limiter: PostgresLoginLimiter,
) -> None:
    a = attempt()
    waits = concurrently(limiter, [a] * 10)

    # The first is pending, which counts as a failure, so the rest wait.
    assert waits.count(None) == 1


def test_concurrent_attempts_cannot_pass_the_ip_limit(
    limiter: PostgresLoginLimiter,
) -> None:
    for i in range(MAX_ATTEMPTS_PER_IP - 1):
        a = attempt(f"student-{i}")
        assert retry_after(limiter, a) is None
        record(limiter, a, LoginOutcome.SUCCEEDED)

    waits = concurrently(limiter, [attempt(f"other-{i}") for i in range(10)])
    assert waits.count(None) == 1


def test_only_keyed_hashes_are_stored(
    engine: Engine, limiter: PostgresLoginLimiter, hasher: KeyedHasher
) -> None:
    fail(limiter, attempt())

    with engine.connect() as connection:
        [row] = connection.execute(select(login_attempts)).mappings().all()
    assert row["username_key"] == hasher.username_key(Secret(USERNAME))
    assert row["ip_key"] == hasher.ip_key(IP)
    assert row["outcome"] == LoginOutcome.WRONG_CREDENTIALS
    stored = b"".join(v for v in row.values() if isinstance(v, bytes))
    for plain in (USERNAME, USERNAME.lower(), IP):
        assert plain.encode() not in stored


def test_attempts_older_than_an_hour_are_pruned(
    engine: Engine, limiter: PostgresLoginLimiter, clock: FakeClock
) -> None:
    fail(limiter, attempt("old"))
    clock.advance(IP_WINDOW - timedelta(minutes=1))
    fail(limiter, attempt("recent"))
    clock.advance(timedelta(minutes=2))

    assert asyncio.run(limiter.prune()) == 1
    assert row_count(engine) == 1

    # `record` prunes too, at most once a minute.
    clock.advance(IP_WINDOW)
    fail(limiter, attempt("new"))
    assert row_count(engine) == 1
