"""The notifications copy (T114) against the Postgres named by DATABASE_URL: the
state changes that write or delete it, opening it once per round, and re-wrapping."""

import asyncio
import logging
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from sqlalchemy import Engine, insert, select, text

from giu_cms_mcp.auth.notifier_vault import (
    NotifierPublicKey,
    rearm_copy,
    seal_copy,
    stop_after_auth_failure,
    stop_notifications,
    unlink_notifications,
    write_pending_copy,
)
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import Secret
from giu_cms_mcp.notify.copy_key import (
    UNWRAP_FAILED_MESSAGE,
    LocalKeyUnwrapper,
    RewrapResult,
    UnwrapUnavailable,
    copy_key_versions,
    open_copy,
    open_round,
    rewrap_copies,
)
from giu_cms_mcp.store.notifications import (
    NotifyState,
    Upstream,
    add_link_code,
    get_auth_health,
    link_chat,
    linked_chat,
    load_copy,
    telegram_link_codes,
)
from giu_cms_mcp.store.vault import users

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)
USERNAME = "Jane.Doe-T114"
NT_HASH = "fedcba9876543210fedcba9876543210"
CHAT = 7001


def new_key() -> RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


KEY_V1 = new_key()
KEY_V2 = new_key()
V1 = NotifierPublicKey("v1", KEY_V1.public_key())
V2 = NotifierPublicKey("v2", KEY_V2.public_key())


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
    yield migrated_engine


def add_user(
    engine: Engine, state: NotifyState | None = None, *, chat: int | None = None
) -> UUID:
    user_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
                notify_state=state,
            )
        )
        if chat is not None:
            link_chat(connection, user_id, chat, T0)
    return user_id


def credentials(username: str = USERNAME) -> CmsCredentials:
    return CmsCredentials(Secret(username), Secret(NT_HASH))


def turn_on(engine: Engine, user_id: UUID, key: NotifierPublicKey = V1) -> None:
    copy = seal_copy(credentials(), user_id, key, T0)
    with engine.begin() as connection:
        assert write_pending_copy(connection, user_id, copy)


def state(engine: Engine, user_id: UUID) -> NotifyState | None:
    with engine.connect() as connection:
        health = get_auth_health(connection, user_id)
    assert health is not None
    return health.notify_state


def has_copy(engine: Engine, user_id: UUID) -> bool:
    with engine.connect() as connection:
        return load_copy(connection, user_id) is not None


# Writing and deleting the copy with the state


def test_turning_on_stores_one_copy_that_only_the_notifier_key_opens(
    engine: Engine,
) -> None:
    user_id = add_user(engine)
    turn_on(engine, user_id)
    turn_on(engine, user_id)
    assert state(engine, user_id) is NotifyState.PENDING
    with engine.connect() as connection:
        copy = load_copy(connection, user_id)
        count = connection.execute(text("SELECT count(*) FROM notifier_vault"))
        assert count.scalar_one() == 1
    assert copy is not None
    opened = open_copy(copy, user_id, LocalKeyUnwrapper({"v1": KEY_V1}))
    assert opened.nt_hash.get_secret_value() == NT_HASH

    with engine.begin() as connection:
        unknown = seal_copy(credentials(), uuid4(), V1, T0)
        assert not write_pending_copy(connection, uuid4(), unknown)


def test_stopping_deletes_the_copy_and_keeps_telegram_linked(engine: Engine) -> None:
    user_id = add_user(engine, chat=CHAT)
    turn_on(engine, user_id)
    never = add_user(engine)
    with engine.begin() as connection:
        assert stop_notifications(connection, user_id)
        assert not stop_notifications(connection, user_id)
        assert not stop_notifications(connection, never)
        assert linked_chat(connection, user_id) == CHAT
    assert not has_copy(engine, user_id)
    assert state(engine, user_id) is NotifyState.OFF
    assert state(engine, never) is None


def test_unlinking_deletes_the_chat_codes_and_copy(engine: Engine) -> None:
    user_id = add_user(engine, chat=CHAT)
    turn_on(engine, user_id)
    with engine.begin() as connection:
        add_link_code(connection, user_id, secrets.token_bytes(32), T0)
        assert unlink_notifications(connection, user_id)
        assert linked_chat(connection, user_id) is None
        codes = connection.execute(
            select(telegram_link_codes).where(telegram_link_codes.c.user_id == user_id)
        ).all()
        assert codes == []
    assert not has_copy(engine, user_id)
    assert state(engine, user_id) is NotifyState.OFF


@pytest.mark.parametrize("upstream", [Upstream.CMS, Upstream.PORTAL])
def test_a_401_deletes_the_copy_and_stops_notifications_that_were_on(
    engine: Engine, upstream: Upstream
) -> None:
    on = add_user(engine, chat=CHAT)
    turn_on(engine, on)
    off = add_user(engine, NotifyState.OFF)
    with engine.begin() as connection:
        assert stop_after_auth_failure(connection, on, upstream, T0)
        assert not stop_after_auth_failure(connection, off, upstream, T0)
        health = get_auth_health(connection, on)
        assert health is not None and not health.may_log_in(upstream)
    assert not has_copy(engine, on)
    assert state(engine, on) is NotifyState.AUTH_STOPPED
    assert state(engine, off) is NotifyState.OFF


def test_signing_in_again_rearms_only_auth_stopped_and_linked(engine: Engine) -> None:
    stopped = add_user(engine, NotifyState.AUTH_STOPPED, chat=CHAT)
    unlinked = add_user(engine, NotifyState.AUTH_STOPPED)
    off = add_user(engine, NotifyState.OFF, chat=CHAT + 1)
    with engine.begin() as connection:
        for user_id in (stopped, unlinked, off):
            copy = seal_copy(credentials(), user_id, V1, T0)
            assert rearm_copy(connection, user_id, copy, T0) is (user_id == stopped)
    assert state(engine, stopped) is NotifyState.ON and has_copy(engine, stopped)
    with engine.connect() as connection:
        rearmed = dict(connection.execute(select(users.c.id, users.c.rearmed_at)).all())
    assert rearmed[stopped] == T0
    assert rearmed[unlinked] is None and rearmed[off] is None
    assert state(engine, unlinked) is NotifyState.AUTH_STOPPED
    assert not has_copy(engine, unlinked)
    assert state(engine, off) is NotifyState.OFF and not has_copy(engine, off)


def test_deleting_the_user_deletes_the_copy(engine: Engine) -> None:
    user_id = add_user(engine, chat=CHAT)
    turn_on(engine, user_id)
    with engine.begin() as connection:
        connection.execute(users.delete().where(users.c.id == user_id))
        count = connection.execute(text("SELECT count(*) FROM notifier_vault"))
        assert count.scalar_one() == 0


# One round


class Sent:
    def __init__(self, fail: bool = False) -> None:
        self.messages: list[tuple[int, str]] = []
        self.fail = fail

    async def __call__(self, chat_id: int, text: str) -> None:
        self.messages.append((chat_id, text))
        if self.fail:
            raise RuntimeError("Telegram is down")


class Unavailable(LocalKeyUnwrapper):
    def unwrap(self, version: str, wrapped_key: bytes) -> bytearray:
        raise UnwrapUnavailable("Key Vault is down.")


def test_a_round_opens_the_copy_without_changing_anything(engine: Engine) -> None:
    user_id = add_user(engine, chat=CHAT)
    turn_on(engine, user_id)
    sent = Sent()
    unwrapper = LocalKeyUnwrapper({"v1": KEY_V1})
    opened = asyncio.run(open_round(engine, user_id, unwrapper, sent))
    assert opened is not None
    assert opened.username.get_secret_value() == USERNAME
    assert has_copy(engine, user_id) and sent.messages == []
    assert asyncio.run(open_round(engine, add_user(engine), unwrapper, sent)) is None


def test_a_temporary_failure_keeps_the_copy_for_the_next_round(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    user_id = add_user(engine, chat=CHAT)
    turn_on(engine, user_id)
    sent = Sent()
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(open_round(engine, user_id, Unavailable({}), sent)) is None
    assert has_copy(engine, user_id)
    assert state(engine, user_id) is NotifyState.PENDING
    assert sent.messages == []
    [record] = [r for r in caplog.records if r.getMessage() == "notify_unwrap_failed"]
    assert record.__dict__["reason"] == "unavailable"


@pytest.mark.parametrize("fail", [False, True])
def test_a_copy_that_cant_be_opened_is_deleted_and_the_student_told_once(
    engine: Engine, fail: bool
) -> None:
    user_id = add_user(engine, chat=CHAT)
    turn_on(engine, user_id)
    sent = Sent(fail=fail)
    # The key version is gone: Key Vault would answer 404.
    unwrapper = LocalKeyUnwrapper({"v2": KEY_V2})
    for _ in range(2):
        assert asyncio.run(open_round(engine, user_id, unwrapper, sent)) is None
    assert sent.messages == [(CHAT, UNWRAP_FAILED_MESSAGE)]
    assert not has_copy(engine, user_id)
    assert state(engine, user_id) is NotifyState.OFF
    with engine.connect() as connection:
        assert linked_chat(connection, user_id) == CHAT


def test_a_newer_copy_written_meanwhile_is_kept(engine: Engine) -> None:
    user_id = add_user(engine, chat=CHAT)
    turn_on(engine, user_id)
    sent = Sent()

    class Replacing(LocalKeyUnwrapper):
        def unwrap(self, version: str, wrapped_key: bytes) -> bytearray:
            # The student turns notifications on again while this round runs.
            turn_on(engine, user_id, V2)
            return super().unwrap(version, wrapped_key)

    asyncio.run(open_round(engine, user_id, Replacing({}), sent))
    assert sent.messages == []
    with engine.connect() as connection:
        copy = load_copy(connection, user_id)
    assert copy is not None and copy.key_version == "v2"
    assert state(engine, user_id) is NotifyState.PENDING


# Key rotation


def test_rotation_rewraps_every_copy_to_the_new_version(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    old = [add_user(engine) for _ in range(5)]
    for user_id in old:
        turn_on(engine, user_id, V1)
    current = add_user(engine)
    turn_on(engine, current, V2)
    lost = add_user(engine)
    turn_on(engine, lost, NotifierPublicKey("v0", new_key().public_key()))
    before = {}
    with engine.connect() as connection:
        for user_id in [*old, current]:
            copy = load_copy(connection, user_id)
            assert copy is not None
            before[user_id] = copy
    assert copy_key_versions(engine) == {"v0": 1, "v1": 5, "v2": 1}

    unwrapper = LocalKeyUnwrapper({"v1": KEY_V1, "v2": KEY_V2})
    with caplog.at_level(logging.INFO):
        result = rewrap_copies(engine, unwrapper, V2, batch=2)
    assert result == RewrapResult(rewrapped=5, failed=1)
    events = [r.getMessage() for r in caplog.records]
    assert events.count("notify_rewrap_failed") == 1
    assert "notify_rewrap_done" in events
    assert copy_key_versions(engine) == {"v0": 1, "v2": 6}
    assert rewrap_copies(engine, unwrapper, V2) == RewrapResult(0, 1)

    only_new = LocalKeyUnwrapper({"v2": KEY_V2})
    with engine.connect() as connection:
        for user_id in [*old, current]:
            copy = load_copy(connection, user_id)
            assert copy is not None
            assert copy.ciphertext == before[user_id].ciphertext
            opened = open_copy(copy, user_id, only_new)
            assert opened.nt_hash.get_secret_value() == NT_HASH
    assert before[current].wrapped_key == load_copy_of(engine, current)


def load_copy_of(engine: Engine, user_id: UUID) -> bytes:
    with engine.connect() as connection:
        copy = load_copy(connection, user_id)
    assert copy is not None
    return copy.wrapped_key
