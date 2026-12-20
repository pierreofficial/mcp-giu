import asyncio
from collections.abc import Iterator

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_HTML, HOME_PATH, FakeCms

from giu_cms_mcp.cms.allow_list import check_request
from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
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


class FakeCredentialSource:
    """Credentials by user ID; records every lookup and invalidation."""

    def __init__(self, accounts: dict[str, tuple[str, str]]) -> None:
        self._accounts = accounts
        self.lookups: list[str] = []
        self.invalidated: list[str] = []

    async def credentials(self, user_id: str) -> CmsCredentials:
        self.lookups.append(user_id)
        await asyncio.sleep(0)  # let concurrent callers interleave
        username, password = self._accounts[user_id]
        return CmsCredentials(Secret(username), nt_hash_from_password(Secret(password)))

    async def mark_invalid(self, user_id: str) -> None:
        self.invalidated.append(user_id)

    def set_password(self, user_id: str, password: str) -> None:
        username, _ = self._accounts[user_id]
        self._accounts[user_id] = (username, password)


@pytest.fixture
def other_cms() -> Iterator[FakeCms]:
    """A second fake CMS that only accepts the other student's account."""
    cms = FakeCms(nt_hash_bytes(OTHER_PASSWORD), username=OTHER_USERNAME)
    yield cms
    for recorded in cms.requests:
        check_request(
            recorded.method, recorded.url, body=recorded.body, headers=recorded.headers
        )


def nt_hash_bytes(password: str) -> bytes:
    return bytes.fromhex(nt_hash_from_password(Secret(password)).get_secret_value())


def make_pool(
    fake_cms: FakeCms, other_cms: FakeCms | None = None
) -> tuple[SessionPool, FakeCredentialSource]:
    source = FakeCredentialSource(
        {
            USER_A: (FAKE_USERNAME, FAKE_PASSWORD),
            USER_B: (OTHER_USERNAME, OTHER_PASSWORD),
        }
    )
    # Each account's requests go to the fake CMS that knows that account.
    transports = {FAKE_USERNAME: fake_cms, OTHER_USERNAME: other_cms or fake_cms}

    def factory(credentials: CmsCredentials) -> CmsClient:
        transport = transports[credentials.username.get_secret_value()]
        return CmsClient(credentials.username, credentials.nt_hash, transport=transport)

    return SessionPool(source, client_factory=factory), source


def change_password(cms: FakeCms) -> None:
    """The student changed their password, and the CMS dropped the idle session."""
    changed = nt_hash_from_password(Secret("Changed-Passw0rd!"))
    cms._nt_hash = bytes.fromhex(changed.get_secret_value())
    cms.authenticated = False


def test_two_calls_for_the_same_user_reuse_one_session(fake_cms: FakeCms) -> None:
    pool, source = make_pool(fake_cms)
    ctx = UserContext(USER_A, pool)

    async def run() -> None:
        first = await ctx.cms_get("/")
        second = await ctx.cms_get(HOME_PATH)
        assert first.text == second.text == HOME_HTML
        assert await pool.session(USER_A) is await pool.session(USER_A)

    asyncio.run(run())

    # The credential source is asked on every request; there is one login.
    assert source.lookups == [USER_A] * 4
    assert len(fake_cms.authenticate_messages()) == 1


def test_concurrent_first_calls_create_one_session(fake_cms: FakeCms) -> None:
    pool, source = make_pool(fake_cms)

    async def run() -> list[CmsClient]:
        return await asyncio.gather(*(pool.session(USER_A) for _ in range(5)))

    clients = asyncio.run(run())

    assert all(client is clients[0] for client in clients)
    assert source.lookups == [USER_A] * 5


def test_expired_session_reauthenticates_once_then_succeeds(fake_cms: FakeCms) -> None:
    pool, source = make_pool(fake_cms)
    ctx = UserContext(USER_A, pool)
    asyncio.run(ctx.cms_get("/"))
    fake_cms.authenticated = False  # the CMS dropped the idle session

    response = asyncio.run(ctx.cms_get(HOME_PATH))

    assert response.status_code == 200
    assert response.text == HOME_HTML
    assert len(fake_cms.authenticate_messages()) == 2
    assert source.lookups == [USER_A] * 2
    assert source.invalidated == []


def test_401_during_reauthentication_is_not_retried(fake_cms: FakeCms) -> None:
    pool, source = make_pool(fake_cms)
    ctx = UserContext(USER_A, pool)
    asyncio.run(ctx.cms_get("/"))
    change_password(fake_cms)

    with pytest.raises(CmsAuthError):
        asyncio.run(ctx.cms_get(HOME_PATH))

    assert len(fake_cms.authenticate_messages()) == 2
    assert fake_cms.requests[-1].ntlm_message_type == 3
    assert source.invalidated == [USER_A]
    sent = len(fake_cms.requests)

    # Later calls raise without sending anything or looking up credentials again.
    for _ in range(2):
        with pytest.raises(CmsAuthError):
            asyncio.run(ctx.cms_get(HOME_PATH))
    pool.close()
    with pytest.raises(CmsAuthError):
        asyncio.run(ctx.cms_get(HOME_PATH))

    assert len(fake_cms.requests) == sent
    assert source.lookups == [USER_A] * 2
    assert source.invalidated == [USER_A]


def test_concurrent_401s_report_once_and_send_one_failed_login(
    fake_cms: FakeCms,
) -> None:
    pool, source = make_pool(fake_cms)
    asyncio.run(pool.get(USER_A, "/"))
    change_password(fake_cms)

    async def run() -> list[BaseException | object]:
        calls = (pool.get(USER_A, HOME_PATH) for _ in range(5))
        return await asyncio.gather(*calls, return_exceptions=True)

    results = asyncio.run(run())

    assert all(isinstance(result, CmsAuthError) for result in results)
    # The client sends one request at a time and nothing after its 401.
    assert len(fake_cms.authenticate_messages()) == 2
    assert source.invalidated == [USER_A]


def test_reset_lets_the_user_log_in_again_once(fake_cms: FakeCms) -> None:
    pool, source = make_pool(fake_cms)
    asyncio.run(pool.get(USER_A, "/"))
    change_password(fake_cms)
    with pytest.raises(CmsAuthError):
        asyncio.run(pool.get(USER_A, HOME_PATH))
    # The student reconnects with the new password.
    source.set_password(USER_A, "Changed-Passw0rd!")
    logins = len(fake_cms.authenticate_messages())

    asyncio.run(pool.reset(USER_A))
    responses = [asyncio.run(pool.get(USER_A, HOME_PATH)) for _ in range(2)]

    assert [r.text for r in responses] == [HOME_HTML] * 2
    assert len(fake_cms.authenticate_messages()) == logins + 1
    assert source.invalidated == [USER_A]


def test_reset_of_an_unknown_user_does_nothing(fake_cms: FakeCms) -> None:
    pool, _ = make_pool(fake_cms)

    asyncio.run(pool.reset(USER_B))

    assert repr(pool) == "SessionPool(sessions=0)"


def test_a_401_of_a_session_dropped_by_reset_refuses_nobody(fake_cms: FakeCms) -> None:
    pool, source = make_pool(fake_cms)
    old = asyncio.run(pool.session(USER_A))
    change_password(fake_cms)
    source.set_password(USER_A, "Changed-Passw0rd!")
    asyncio.run(pool.reset(USER_A))

    # A request that was already on its way with the old session gets a 401.
    async def stale_request() -> None:
        await pool._refuse(USER_A, old)

    asyncio.run(stale_request())
    response = asyncio.run(pool.get(USER_A, HOME_PATH))

    assert response.status_code == 200
    assert source.invalidated == []


def test_two_users_never_share_a_session(fake_cms: FakeCms, other_cms: FakeCms) -> None:
    pool, source = make_pool(fake_cms, other_cms)
    ctx_a = UserContext(USER_A, pool)
    ctx_b = UserContext(USER_B, pool)

    async def run() -> None:
        await asyncio.gather(ctx_a.cms_get("/"), ctx_b.cms_get("/"))
        assert await pool.session(USER_A) is not await pool.session(USER_B)

    asyncio.run(run())

    assert sorted(source.lookups) == [USER_A, USER_A, USER_B, USER_B]
    # Each fake CMS accepts only its own account, and each saw exactly one login.
    assert fake_cms.authenticated and other_cms.authenticated
    assert len(fake_cms.authenticate_messages()) == 1
    assert len(other_cms.authenticate_messages()) == 1


def test_one_users_401_does_not_affect_another_user(
    fake_cms: FakeCms, other_cms: FakeCms
) -> None:
    pool, source = make_pool(fake_cms, other_cms)
    asyncio.run(pool.get(USER_A, "/"))
    change_password(fake_cms)

    with pytest.raises(CmsAuthError):
        asyncio.run(pool.get(USER_A, HOME_PATH))
    response = asyncio.run(pool.get(USER_B, "/"))

    assert response.status_code == 200
    assert source.invalidated == [USER_A]


def test_context_and_pool_reprs_hold_no_secrets(fake_cms: FakeCms) -> None:
    pool, _ = make_pool(fake_cms)
    ctx = UserContext(USER_A, pool)
    asyncio.run(ctx.cms_get("/"))
    nt_hash = nt_hash_bytes(FAKE_PASSWORD).hex()

    for text in (repr(ctx), repr(pool), repr(asyncio.run(pool.session(USER_A)))):
        assert FAKE_USERNAME not in text
        assert FAKE_PASSWORD not in text
        assert nt_hash.lower() not in text.lower()
