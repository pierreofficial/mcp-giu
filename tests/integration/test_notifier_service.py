"""The notifier's wiring of the bot (T115) into its loops (T117), against the
Postgres named by DATABASE_URL: a message to the bot is answered through the send
queue, a 403 unlinks the chat, and an expiry warning goes out once."""

import asyncio
import secrets
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import Engine, func, insert, select, text

from giu_cms_mcp.config import Secret
from giu_cms_mcp.notify.bot import BotCommands
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.notify.service import (
    ExpiryWarnings,
    blocked_handler,
    command_handler,
)
from giu_cms_mcp.notify.telegram import (
    Entities,
    OutgoingMessage,
    SendQueue,
    TelegramBlocked,
    TelegramRejected,
    TelegramUpdate,
)
from giu_cms_mcp.store.notifications import (
    NotifierCopy,
    NotifyState,
    add_link_code,
    get_auth_health,
    get_telegram_link,
    link_chat,
    link_code_hash,
    notify_sent_log,
    save_copy,
)
from giu_cms_mcp.store.oauth import oauth_clients
from giu_cms_mcp.store.vault import UNUSED_CONNECTION_LIFETIME, connections, users

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)
SITE = "https://giu-mcp.example"
CHAT = 3117
HASHER = NotifyHasher(Secret(b"k" * 32))


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users, oauth_clients CASCADE"))
        connection.execute(
            insert(oauth_clients).values(
                client_id="fake-client", metadata={}, created_at=T0
            )
        )
    yield migrated_engine


class Telegram:
    """A fake `sendMessage`: records what was sent, or raises `error`."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []
        self.error: Exception | None = None

    async def __call__(self, chat_id: int, message: str, entities: Entities) -> None:
        if self.error is not None:
            raise self.error
        self.sent.append((chat_id, message))


def add_student(
    engine: Engine, *, state: NotifyState = NotifyState.PENDING, linked: bool = False
) -> UUID:
    user_id = uuid.uuid4()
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
        connection.execute(
            insert(connections).values(
                id=uuid.uuid4(),
                user_id=user_id,
                client_id="fake-client",
                created_at=T0,
                last_used_at=T0,
                status="active",
            )
        )
        save_copy(
            connection,
            user_id,
            NotifierCopy(
                id=uuid.uuid4(),
                ciphertext=secrets.token_bytes(48),
                nonce=secrets.token_bytes(12),
                wrapped_key=secrets.token_bytes(256),
                key_version="v1",
                created_at=T0,
            ),
        )
        if linked:
            link_chat(connection, user_id, CHAT, T0)
    return user_id


def message(text: str, chat_type: str = "private") -> TelegramUpdate:
    return TelegramUpdate(1, CHAT, chat_type, text, from_name="Mona Ali")


def state_of(engine: Engine, user_id: UUID) -> NotifyState | None:
    with engine.connect() as connection:
        health = get_auth_health(connection, user_id)
    assert health is not None
    return health.notify_state


def test_a_start_code_links_the_chat_and_the_reply_is_queued(engine: Engine) -> None:
    user_id = add_student(engine)
    code = secrets.token_urlsafe(16)
    with engine.begin() as connection:
        add_link_code(connection, user_id, link_code_hash(Secret(code)), T0)
    telegram = Telegram()
    queue = SendQueue(telegram, per_chat_interval=0.0)
    handle = command_handler(BotCommands(engine, site_url=SITE), queue, lambda: T0)

    async def go() -> None:
        await handle(message(f"/start {code}"))
        await handle(message("/help"))
        await handle(message("/help", chat_type="group"))
        await queue.drain()

    asyncio.run(go())

    assert state_of(engine, user_id) is NotifyState.ON
    [welcome, help_text] = telegram.sent
    assert welcome[0] == CHAT and "Mona Ali" in welcome[1]
    assert help_text[0] == CHAT and SITE in help_text[1]


def test_a_chat_that_blocked_the_bot_is_unlinked(engine: Engine) -> None:
    user_id = add_student(engine, state=NotifyState.ON, linked=True)
    telegram = Telegram()
    telegram.error = TelegramBlocked()
    queue = SendQueue(
        telegram,
        chat_blocked=blocked_handler(BotCommands(engine)),
        per_chat_interval=0.0,
    )

    async def go() -> None:
        queue.put(OutgoingMessage(CHAT, "News", "cms_content"))
        await queue.drain()

    asyncio.run(go())

    assert state_of(engine, user_id) is NotifyState.OFF
    with engine.connect() as connection:
        assert get_telegram_link(connection, user_id) is None


def test_an_expiry_warning_is_sent_once_and_recorded_only_when_sent(
    engine: Engine,
) -> None:
    user_id = add_student(engine, state=NotifyState.ON, linked=True)
    now = T0 + UNUSED_CONNECTION_LIFETIME - timedelta(days=7)
    telegram = Telegram()
    queue = SendQueue(telegram, per_chat_interval=0.0)
    warnings = ExpiryWarnings(engine, HASHER, queue, lambda: now)

    async def go() -> list[int]:
        queued = []
        # Refused: dropped, not recorded, so queued again by the next run.
        telegram.error = TelegramRejected(400)
        queued.append(await warnings.run_once())
        await queue.drain()
        telegram.error = None
        queued.append(await warnings.run_once())
        # Still in the queue: not queued twice.
        queued.append(await warnings.run_once())
        await queue.drain()
        # Sent and recorded: not due again.
        queued.append(await warnings.run_once())
        return queued

    assert asyncio.run(go()) == [1, 1, 0, 0]
    [(chat_id, warning)] = telegram.sent
    assert chat_id == CHAT and "about 7 days" in warning
    with engine.connect() as connection:
        recorded = connection.execute(
            select(func.count())
            .select_from(notify_sent_log)
            .where(notify_sent_log.c.user_id == user_id)
        ).scalar_one()
    assert recorded == 1
