"""Hosted user context (T056): the session pool with the vault credential source.

Each request runs as the connection of its access token. The vault is faked in
memory here; `tests/integration/test_vault_source.py` uses the real one.
"""

import asyncio
import base64
import contextvars
import logging
import secrets
from collections.abc import Awaitable, Iterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from fake_cms import (
    FAKE_PASSWORD,
    FAKE_USERNAME,
    HOME_PATH,
    FakeCms,
    Page,
    RecordedRequest,
    _field,
    _ntlm_token,
)
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError

from giu_cms_mcp.auth.oauth import SCOPE, GiuAccessToken
from giu_cms_mcp.auth.vault import (
    ConnectionInvalid,
    VaultEntryNotFound,
    VaultError,
    VaultKeyMismatch,
)
from giu_cms_mcp.auth.vault_source import VaultCredentialSource
from giu_cms_mcp.cms.allow_list import check_request
from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, ReconnectRequired, SessionPool
from giu_cms_mcp.config import Secret
from giu_cms_mcp.tools.output import cms_errors

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

OTHER_USERNAME = "other.student"
OTHER_PASSWORD = "Other-Passw0rd!"
NEW_PASSWORD = "Changed-Passw0rd!"
ALICE_HOME = "<html><body>Alice's courses</body></html>"
BOB_HOME = "<html><body>Bob's courses</body></html>"

CURRENT_TOKEN: contextvars.ContextVar[AccessToken | None] = contextvars.ContextVar(
    "current_token", default=None
)


@dataclass
class Entry:
    user_id: UUID
    key: bytes
    credentials: CmsCredentials
    status: str = "active"


class FakeVault:
    """`NtHashVault.open` and `invalidate_user`, in memory."""

    def __init__(self) -> None:
        self.entries: dict[UUID, Entry] = {}
        self.opened: list[UUID] = []
        self.invalidated: list[UUID] = []

    def connect(
        self, user_id: UUID, username: str, password: str, client_id: str = "claude"
    ) -> GiuAccessToken:
        """A new connection of `user_id`; returns its access token."""
        connection_id, key = uuid4(), secrets.token_bytes(32)
        credentials = CmsCredentials(
            Secret(username), nt_hash_from_password(Secret(password))
        )
        self.entries[connection_id] = Entry(user_id, key, credentials)
        return GiuAccessToken(
            token=f"token-{connection_id}",
            client_id=client_id,
            scopes=[SCOPE],
            subject=str(user_id),
            connection_id=connection_id,
            connection_key=Secret(key),
        )

    async def open(
        self, connection_id: UUID, connection_key: Secret[bytes]
    ) -> CmsCredentials:
        self.opened.append(connection_id)
        entry = self.entries.get(connection_id)
        if entry is None or entry.status == "revoked":
            raise VaultEntryNotFound("The connection doesn't exist or was revoked.")
        if entry.status == "invalid":
            raise ConnectionInvalid("The university password changed; sign in again.")
        if connection_key.get_secret_value() != entry.key:
            raise VaultKeyMismatch("Not this connection's key.")
        return entry.credentials

    async def invalidate_user(self, user_id: UUID) -> int:
        self.invalidated.append(user_id)
        count = 0
        for entry in self.entries.values():
            if entry.user_id == user_id and entry.status == "active":
                entry.status = "invalid"
                count += 1
        return count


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
    vault: FakeVault, fake_cms: FakeCms, other_cms: FakeCms | None = None
) -> SessionPool:
    transports = {FAKE_USERNAME: fake_cms, OTHER_USERNAME: other_cms or fake_cms}

    def factory(credentials: CmsCredentials) -> CmsClient:
        transport = transports[credentials.username.get_secret_value().lower()]
        return CmsClient(credentials.username, credentials.nt_hash, transport=transport)

    source = VaultCredentialSource(vault, access_token=CURRENT_TOKEN.get)
    return SessionPool(source, client_factory=factory)


async def as_connection[T](token: AccessToken, call: Awaitable[T]) -> T:
    """Run `call` in a request of `token`, as the bearer gate would."""
    CURRENT_TOKEN.set(token)
    return await call


def get(pool: SessionPool, token: AccessToken, path: str = HOME_PATH) -> str:
    """One tool call's CMS request, by the connection of `token`."""

    async def run() -> str:
        assert token.subject
        response = await pool.get(token.subject, path)
        return response.text

    return asyncio.run(as_connection(token, run()))


def change_password(cms: FakeCms) -> None:
    """The student changed their password, and the CMS dropped the idle session."""
    cms._nt_hash = nt_hash_bytes(NEW_PASSWORD)
    cms.authenticated = False


def login_user(request: RecordedRequest) -> str:
    """The username an NTLM authenticate message logged in as."""
    authorization = request.headers["Authorization"]
    token = _ntlm_token(authorization)
    assert token is not None
    return _field(token, 36).decode("utf-16-le")


def test_two_students_work_side_by_side_and_see_only_their_own_data(
    fake_cms: FakeCms, other_cms: FakeCms
) -> None:
    fake_cms.pages[HOME_PATH] = Page(body=ALICE_HOME)
    other_cms.pages[HOME_PATH] = Page(body=BOB_HOME)
    vault = FakeVault()
    alice = vault.connect(uuid4(), FAKE_USERNAME, FAKE_PASSWORD)
    bob = vault.connect(uuid4(), OTHER_USERNAME, OTHER_PASSWORD)
    pool = make_pool(vault, fake_cms, other_cms)

    async def run() -> list[str]:
        async def call(token: AccessToken) -> str:
            assert token.subject
            return (await pool.get(token.subject, HOME_PATH)).text

        calls = [as_connection(token, call(token)) for token in (alice, bob) * 3]
        return await asyncio.gather(*calls)

    pages = asyncio.run(run())

    assert pages == [ALICE_HOME, BOB_HOME] * 3
    assert len(fake_cms.authenticate_messages()) == 1
    assert len(other_cms.authenticate_messages()) == 1
    assert {login_user(r) for r in fake_cms.authenticate_messages()} == {FAKE_USERNAME}
    assert {login_user(r) for r in other_cms.authenticate_messages()} == {
        OTHER_USERNAME
    }


def test_a_token_runs_only_as_its_own_student(fake_cms: FakeCms) -> None:
    vault = FakeVault()
    alice = vault.connect(uuid4(), FAKE_USERNAME, FAKE_PASSWORD)
    pool = make_pool(vault, fake_cms)

    async def run() -> None:
        await pool.get(str(uuid4()), HOME_PATH)

    # Alice's token can't open credentials for another user ID.
    with pytest.raises(ReconnectRequired):
        asyncio.run(as_connection(alice, run()))
    # Nor can a token that isn't one of this server's.
    plain = AccessToken(token="t", client_id="c", scopes=[SCOPE], subject="x")
    with pytest.raises(ReconnectRequired):
        asyncio.run(as_connection(plain, pool.get("x", HOME_PATH)))

    assert vault.opened == []
    assert fake_cms.requests == []


def test_session_expiry_reauthenticates_silently(fake_cms: FakeCms) -> None:
    vault = FakeVault()
    token = vault.connect(uuid4(), FAKE_USERNAME, FAKE_PASSWORD)
    pool = make_pool(vault, fake_cms)
    get(pool, token)
    fake_cms.authenticated = False  # the CMS dropped the idle session

    page = get(pool, token)

    assert "Fake home page" in page
    assert len(fake_cms.authenticate_messages()) == 2
    assert vault.invalidated == []


def test_two_connections_of_one_student_share_one_cms_session(
    fake_cms: FakeCms,
) -> None:
    vault = FakeVault()
    student = uuid4()
    laptop = vault.connect(student, FAKE_USERNAME, FAKE_PASSWORD, "claude")
    phone = vault.connect(student, FAKE_USERNAME, FAKE_PASSWORD, "chatgpt")
    pool = make_pool(vault, fake_cms)

    for token in (laptop, phone, laptop, phone):
        get(pool, token)

    assert len(fake_cms.authenticate_messages()) == 1
    assert repr(pool) == "SessionPool(sessions=1)"
    # Every request opened its own connection's entry (and so updated last_used_at).
    assert vault.opened == [
        laptop.connection_id,
        phone.connection_id,
        laptop.connection_id,
        phone.connection_id,
    ]


def test_an_expired_shared_session_logs_in_with_the_callers_entry(
    fake_cms: FakeCms,
) -> None:
    vault = FakeVault()
    student = uuid4()
    # Both are accepted (the CMS ignores case), but the entries differ.
    laptop = vault.connect(student, FAKE_USERNAME, FAKE_PASSWORD)
    phone = vault.connect(student, FAKE_USERNAME.upper(), FAKE_PASSWORD)
    pool = make_pool(vault, fake_cms)
    get(pool, laptop)
    get(pool, phone)  # the session is still alive: no login
    fake_cms.authenticated = False

    get(pool, phone)

    logins = [login_user(r) for r in fake_cms.authenticate_messages()]
    assert logins == [FAKE_USERNAME, FAKE_USERNAME.upper()]


def test_the_first_401_invalidates_every_connection_and_nothing_logs_in_again(
    fake_cms: FakeCms,
) -> None:
    vault = FakeVault()
    student = uuid4()
    laptop = vault.connect(student, FAKE_USERNAME, FAKE_PASSWORD)
    phone = vault.connect(student, FAKE_USERNAME, FAKE_PASSWORD)
    pool = make_pool(vault, fake_cms)
    get(pool, laptop)
    change_password(fake_cms)

    async def run() -> list[BaseException | str]:
        async def call(token: GiuAccessToken) -> str:
            return (await pool.get(str(student), HOME_PATH)).text

        calls = [as_connection(token, call(token)) for token in (laptop, phone) * 3]
        return await asyncio.gather(*calls, return_exceptions=True)

    results = asyncio.run(run())

    assert all(isinstance(result, CmsAuthError) for result in results)
    # One failed login, then nothing: one invalidation for every connection.
    assert len(fake_cms.authenticate_messages()) == 2
    assert vault.invalidated == [student]
    assert {entry.status for entry in vault.entries.values()} == {"invalid"}
    sent = len(fake_cms.requests)

    for token in (laptop, phone):
        with pytest.raises(CmsAuthError):
            get(pool, token)
    # After a restart the pool has no refusal, but the vault does.
    restarted = make_pool(vault, fake_cms)
    for token in (laptop, phone):
        with pytest.raises(CmsAuthError):
            get(restarted, token)

    assert len(fake_cms.requests) == sent
    assert vault.invalidated == [student]


def test_a_reconnect_resets_the_students_session(fake_cms: FakeCms) -> None:
    vault = FakeVault()
    student = uuid4()
    old = vault.connect(student, FAKE_USERNAME, FAKE_PASSWORD)
    pool = make_pool(vault, fake_cms)
    get(pool, old)
    change_password(fake_cms)
    with pytest.raises(CmsAuthError):
        get(pool, old)
    logins = len(fake_cms.authenticate_messages())

    # The student signs in again with the new password: the login page resets
    # the pool for the student (`LoginPage(on_signed_in=...)` in `web.main`).
    new = vault.connect(student, FAKE_USERNAME, NEW_PASSWORD)
    asyncio.run(pool.reset(str(student)))
    pages = [get(pool, new) for _ in range(3)]

    assert all("Fake home page" in page for page in pages)
    assert len(fake_cms.authenticate_messages()) == logins + 1
    # The old connection stays invalid and doesn't refuse the new one.
    with pytest.raises(CmsAuthError):
        get(pool, old)
    assert "Fake home page" in get(pool, new)
    assert vault.invalidated == [student]


@pytest.mark.parametrize(
    ("status", "key"),
    [("revoked", None), ("active", b"\x00" * 32), ("deleted", None)],
    ids=["revoked", "wrong-key", "deleted"],
)
def test_an_unusable_connection_must_reconnect_without_a_cms_request(
    fake_cms: FakeCms,
    caplog: pytest.LogCaptureFixture,
    status: str,
    key: bytes | None,
) -> None:
    vault = FakeVault()
    token = vault.connect(uuid4(), FAKE_USERNAME, FAKE_PASSWORD)
    if status == "deleted":
        del vault.entries[token.connection_id]
    else:
        vault.entries[token.connection_id].status = status
    if key is not None:
        token = token.model_copy(update={"connection_key": Secret(key)})
    pool = make_pool(vault, fake_cms)

    with pytest.raises(ToolError) as error, cms_errors("unused"):
        get(pool, token)

    assert "auth_invalid" in str(error.value)
    assert "Reconnect" in str(error.value)
    assert fake_cms.requests == []
    assert vault.invalidated == []
    assert_no_secrets(caplog, str(error.value), token)


def test_an_invalidated_connection_says_to_update_the_password(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    vault = FakeVault()
    token = vault.connect(uuid4(), FAKE_USERNAME, FAKE_PASSWORD)
    vault.entries[token.connection_id].status = "invalid"
    pool = make_pool(vault, fake_cms)

    with pytest.raises(ToolError) as error, cms_errors("unused"):
        get(pool, token)

    assert "auth_invalid" in str(error.value)
    assert "Update the password and reconnect" in str(error.value)
    assert fake_cms.requests == []
    assert_no_secrets(caplog, str(error.value), token)


def test_an_unknown_vault_entry_version_must_reconnect(fake_cms: FakeCms) -> None:
    class OldVault(FakeVault):
        async def open(
            self, connection_id: UUID, connection_key: Secret[bytes]
        ) -> CmsCredentials:
            raise VaultError("Unknown vault entry version 9.")

    vault = OldVault()
    token = vault.connect(uuid4(), FAKE_USERNAME, FAKE_PASSWORD)

    with pytest.raises(ReconnectRequired):
        get(make_pool(vault, fake_cms), token)


def test_a_failing_invalidation_still_refuses_the_student(
    fake_cms: FakeCms, caplog: pytest.LogCaptureFixture
) -> None:
    class DownVault(FakeVault):
        async def invalidate_user(self, user_id: UUID) -> int:
            raise OSError("database down")

    vault = DownVault()
    token = vault.connect(uuid4(), FAKE_USERNAME, FAKE_PASSWORD)
    pool = make_pool(vault, fake_cms)
    get(pool, token)
    change_password(fake_cms)

    for _ in range(2):
        with pytest.raises(CmsAuthError):
            get(pool, token)

    assert len(fake_cms.authenticate_messages()) == 2
    [record] = [r for r in caplog.records if r.getMessage() == "mark_invalid_failed"]
    assert record.__dict__["error"] == "OSError"


def test_the_source_needs_a_token_of_this_server(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = VaultCredentialSource(FakeVault(), access_token=lambda: None)

    with caplog.at_level(logging.ERROR), pytest.raises(ReconnectRequired):
        asyncio.run(source.credentials(str(uuid4())))

    assert [r.getMessage() for r in caplog.records] == [
        "credentials_without_connection"
    ]
    assert repr(source) == "VaultCredentialSource()"


def assert_no_secrets(
    caplog: pytest.LogCaptureFixture, message: str, token: GiuAccessToken
) -> None:
    key = token.connection_key.get_secret_value()
    nt_hash = nt_hash_bytes(FAKE_PASSWORD).hex()
    for text in (caplog.text, message):
        assert FAKE_USERNAME not in text
        assert FAKE_PASSWORD not in text
        assert nt_hash not in text.lower()
        assert key.hex() not in text
        assert base64.urlsafe_b64encode(key).decode().rstrip("=") not in text
