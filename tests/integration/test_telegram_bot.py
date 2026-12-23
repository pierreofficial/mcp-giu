"""GIU Alerts' bot commands (T115) against the Postgres named by DATABASE_URL, run
as a fresh notifier role so they also prove its grants are enough."""

import logging
import secrets
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import Engine, create_engine, insert, select, text

from giu_cms_mcp.config import Secret
from giu_cms_mcp.notify import messages
from giu_cms_mcp.notify.bot import BotCommands, BotUpdate, Outgoing
from giu_cms_mcp.store.grade_access import set_grade_access
from giu_cms_mcp.store.notifications import (
    LINK_CODE_LIFETIME,
    Category,
    NotifierCopy,
    NotifyState,
    add_link_code,
    get_auth_health,
    get_notification_settings,
    get_telegram_link,
    link_code_hash,
    load_copy,
    notify_schedule,
    save_copy,
    telegram_link_codes,
)
from giu_cms_mcp.store.notifier_role import ensure_notifier_role
from giu_cms_mcp.store.vault import users

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)
SITE = "https://giu-mcp.example"
MY_CHAT, OTHER_CHAT = 1001, 2002


@pytest.fixture
def admin(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
    yield migrated_engine


@pytest.fixture
def notifier(admin: Engine) -> Iterator[Engine]:
    """An engine logged in as a fresh notifier role."""
    role, password = f"t115_notifier_{uuid.uuid4().hex[:12]}", secrets.token_hex(16)
    with admin.begin() as connection:
        ensure_notifier_role(connection, role, password)
    engine = create_engine(admin.url.set(username=role, password=password))
    yield engine
    engine.dispose()
    with admin.begin() as connection:
        connection.exec_driver_sql(f'DROP OWNED BY "{role}"')
        connection.exec_driver_sql(f'DROP ROLE "{role}"')


@pytest.fixture
def bot(notifier: Engine) -> BotCommands:
    return BotCommands(notifier, site_url=SITE)


def add_student(
    admin: Engine,
    *,
    state: NotifyState | None = NotifyState.PENDING,
    copy: bool = True,
    grade_access: bool = False,
) -> UUID:
    user_id = uuid.uuid4()
    with admin.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
                notify_state=state,
                grade_access_at=T0 if grade_access else None,
            )
        )
        if copy:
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
    return user_id


def new_code(admin: Engine, user_id: UUID) -> str:
    code = secrets.token_urlsafe(16)
    with admin.begin() as connection:
        add_link_code(connection, user_id, link_code_hash(Secret(code)), T0)
    return code


def start(code: str, chat_id: int = MY_CHAT, **kwargs: str) -> BotUpdate:
    return BotUpdate(
        chat_id=chat_id,
        chat_type=kwargs.get("chat_type", "private"),
        text=f"/start {code}",
        display_name=kwargs.get("name", "Mona Ali"),
    )


def command(text: str, chat_id: int = MY_CHAT) -> BotUpdate:
    return BotUpdate(chat_id=chat_id, chat_type="private", text=text)


def state_of(admin: Engine, user_id: UUID) -> NotifyState | None:
    with admin.connect() as connection:
        health = get_auth_health(connection, user_id)
    assert health is not None
    return health.notify_state


def codes_left(admin: Engine, user_id: UUID) -> int:
    with admin.connect() as connection:
        return len(
            connection.execute(
                select(telegram_link_codes.c.code_hash).where(
                    telegram_link_codes.c.user_id == user_id
                )
            ).all()
        )


def scheduled(admin: Engine, user_id: UUID) -> set[str]:
    with admin.connect() as connection:
        return set(
            connection.execute(
                select(notify_schedule.c.category).where(
                    notify_schedule.c.user_id == user_id
                )
            ).scalars()
        )


def test_start_with_a_code_links_turns_on_and_welcomes_by_name(
    admin: Engine, bot: BotCommands
) -> None:
    user_id = add_student(admin)
    code = new_code(admin, user_id)

    [reply] = bot.handle(start(code, name="Mona\n Ali"), T0)

    assert reply.chat_id == MY_CHAT
    assert "(Mona Ali)" in reply.text
    assert messages.NEVER_ASKS in reply.text
    assert "Exam seats" in reply.text and "Midterm results" not in reply.text
    assert "00:00–07:00" in reply.text
    assert state_of(admin, user_id) is NotifyState.ON
    with admin.connect() as connection:
        link = get_telegram_link(connection, user_id)
        settings = get_notification_settings(connection, user_id)
    assert link is not None and (link.chat_id, link.display_name) == (
        MY_CHAT,
        "Mona Ali",
    )
    assert settings is not None
    assert scheduled(admin, user_id) == set(settings.categories)
    assert Category.MIDTERMS not in scheduled(admin, user_id)
    # Single use.
    assert bot.handle(start(code), T0) == [Outgoing(MY_CHAT, messages.LINK_EXPIRED)]


def test_grade_categories_are_on_by_default_only_with_grade_access(
    admin: Engine, bot: BotCommands
) -> None:
    user_id = add_student(admin, grade_access=True)
    bot.handle(start(new_code(admin, user_id)), T0)
    assert scheduled(admin, user_id) == set(Category)


def test_one_code_sent_from_two_chats_at_once_links_only_one(
    admin: Engine, bot: BotCommands
) -> None:
    user_id = add_student(admin)
    code = new_code(admin, user_id)

    with ThreadPoolExecutor(2) as pool:
        replies = list(
            pool.map(lambda chat: bot.handle(start(code, chat), T0), [MY_CHAT, 3003])
        )

    expired = [
        r for r in replies if r == [Outgoing(r[0].chat_id, messages.LINK_EXPIRED)]
    ]
    assert len(expired) == 1
    with admin.connect() as connection:
        link = get_telegram_link(connection, user_id)
    assert link is not None and link.chat_id in {MY_CHAT, 3003}
    assert expired[0][0].chat_id != link.chat_id


def test_an_expired_or_malformed_code_is_refused(
    admin: Engine, bot: BotCommands
) -> None:
    user_id = add_student(admin)
    code = new_code(admin, user_id)
    late = T0 + LINK_CODE_LIFETIME

    assert bot.handle(start(code), late) == [Outgoing(MY_CHAT, messages.LINK_EXPIRED)]
    assert bot.handle(start("short"), T0) == [Outgoing(MY_CHAT, messages.LINK_EXPIRED)]
    assert state_of(admin, user_id) is NotifyState.PENDING


def test_only_a_private_chat_can_link_and_the_code_still_works_after(
    admin: Engine, bot: BotCommands
) -> None:
    user_id = add_student(admin)
    code = new_code(admin, user_id)

    group = start(code, -500, chat_type="group")
    assert bot.handle(group, T0) == [Outgoing(-500, messages.PRIVATE_ONLY)]
    assert codes_left(admin, user_id) == 1
    assert bot.handle(BotUpdate(-500, "group", "/stop"), T0) == []
    assert bot.handle(BotUpdate(-500, "supergroup", "hello"), T0) == []

    bot.handle(start(code), T0)
    assert state_of(admin, user_id) is NotifyState.ON


def test_a_chat_linked_to_another_student_is_refused_and_the_code_kept(
    admin: Engine, bot: BotCommands
) -> None:
    first, second = add_student(admin), add_student(admin)
    bot.handle(start(new_code(admin, first)), T0)
    code = new_code(admin, second)

    assert bot.handle(start(code), T0) == [Outgoing(MY_CHAT, messages.CHAT_TAKEN)]
    assert codes_left(admin, second) == 1
    assert state_of(admin, second) is NotifyState.PENDING
    with admin.connect() as connection:
        link = get_telegram_link(connection, first)
    assert link is not None and link.chat_id == MY_CHAT

    [welcome] = bot.handle(start(code, OTHER_CHAT), T0)
    assert welcome.chat_id == OTHER_CHAT
    assert state_of(admin, second) is NotifyState.ON


def test_relinking_to_another_chat_tells_the_old_chat(
    admin: Engine, bot: BotCommands
) -> None:
    user_id = add_student(admin)
    bot.handle(start(new_code(admin, user_id)), T0)

    replies = bot.handle(start(new_code(admin, user_id), OTHER_CHAT), T0)

    assert replies[0] == Outgoing(MY_CHAT, messages.RELINKED_ELSEWHERE)
    assert replies[1].chat_id == OTHER_CHAT
    # Linking the same chat again doesn't warn it.
    again = bot.handle(start(new_code(admin, user_id), OTHER_CHAT), T0)
    assert [r.chat_id for r in again] == [OTHER_CHAT]


def test_without_a_copy_the_chat_links_but_notifications_stay_off(
    admin: Engine, bot: BotCommands
) -> None:
    user_id = add_student(admin, copy=False)

    [reply] = bot.handle(start(new_code(admin, user_id)), T0)

    assert "Notifications are off" in reply.text
    assert state_of(admin, user_id) is NotifyState.OFF
    assert scheduled(admin, user_id) == set()
    with admin.connect() as connection:
        assert get_telegram_link(connection, user_id) is not None


def test_stop_deletes_the_copy_and_keeps_the_link_then_unlink_forgets_it(
    admin: Engine, bot: BotCommands
) -> None:
    user_id = add_student(admin)
    bot.handle(start(new_code(admin, user_id)), T0)

    assert bot.handle(command("/stop"), T0) == [Outgoing(MY_CHAT, messages.STOPPED)]
    assert state_of(admin, user_id) is NotifyState.OFF
    with admin.connect() as connection:
        assert load_copy(connection, user_id) is None
        assert get_telegram_link(connection, user_id) is not None
    [status] = bot.handle(command("/status"), T0)
    assert "(Mona Ali)" in status.text and "Notifications are off" in status.text

    unlink = bot.handle(command("/UNLINK@mcpuni_bot"), T0)
    assert unlink == [Outgoing(MY_CHAT, messages.UNLINKED)]
    with admin.connect() as connection:
        assert get_telegram_link(connection, user_id) is None
    assert bot.handle(command("/status"), T0) == [
        Outgoing(MY_CHAT, messages.NOT_LINKED)
    ]
    assert bot.handle(command("/stop"), T0) == [Outgoing(MY_CHAT, messages.NOT_LINKED)]


def test_blocking_the_bot_unlinks_and_deletes_the_copy(
    admin: Engine, bot: BotCommands
) -> None:
    user_id = add_student(admin)
    bot.handle(start(new_code(admin, user_id)), T0 + timedelta(minutes=1))

    assert bot.chat_blocked(MY_CHAT) is True
    assert bot.chat_blocked(MY_CHAT) is False
    assert state_of(admin, user_id) is NotifyState.OFF
    with admin.connect() as connection:
        assert load_copy(connection, user_id) is None
        assert get_telegram_link(connection, user_id) is None


def test_start_alone_help_and_unknown_messages(admin: Engine, bot: BotCommands) -> None:
    assert bot.handle(command("/start"), T0) == [
        Outgoing(MY_CHAT, messages.HOW_TO_LINK)
    ]
    [help_reply] = bot.handle(command("/help"), T0)
    assert messages.NEVER_ASKS in help_reply.text
    assert f"{SITE}/notifications/" in help_reply.text
    assert bot.handle(command("what are my grades?"), T0) == [
        Outgoing(MY_CHAT, messages.UNKNOWN_COMMAND)
    ]

    user_id = add_student(admin)
    bot.handle(start(new_code(admin, user_id)), T0)
    [linked] = bot.handle(command("/start"), T0)
    assert "Notifications are on." in linked.text


# /grades on and /grades off (T136)


def shows_grade_values(admin: Engine, user_id: UUID) -> bool:
    with admin.connect() as connection:
        settings = get_notification_settings(connection, user_id)
    assert settings is not None
    return settings.show_grade_values


def test_grades_on_and_off_switch_grade_values_in_the_messages(
    admin: Engine, bot: BotCommands, caplog: pytest.LogCaptureFixture
) -> None:
    user_id = add_student(admin, grade_access=True)
    [welcome] = bot.handle(start(new_code(admin, user_id)), T0)
    assert "Send /grades on to see your grades right here." in welcome.text
    assert not shows_grade_values(admin, user_id)
    [status] = bot.handle(command("/status"), T0)
    assert "Grades: the messages say only that a grade is out." in status.text

    with caplog.at_level(logging.INFO):
        assert bot.handle(command("/grades ON"), T0) == [
            Outgoing(MY_CHAT, messages.GRADES_ON)
        ]
    assert shows_grade_values(admin, user_id)
    assert [(r.getMessage(), getattr(r, "on", None)) for r in caplog.records] == [
        ("telegram_grade_values_changed", True)
    ]
    [status] = bot.handle(command("/status"), T0)
    assert "Grades: shown in the messages, hidden until you tap them." in status.text
    # Again: still on, same answer.
    assert bot.handle(command("/grades on"), T0) == [
        Outgoing(MY_CHAT, messages.GRADES_ON)
    ]
    assert shows_grade_values(admin, user_id)

    assert bot.handle(command("/grades@mcpuni_bot off"), T0) == [
        Outgoing(MY_CHAT, messages.GRADES_OFF)
    ]
    assert not shows_grade_values(admin, user_id)
    # The categories and schedule are untouched.
    assert scheduled(admin, user_id) == set(Category)


def test_grades_without_on_or_off_explains_it(admin: Engine, bot: BotCommands) -> None:
    user_id = add_student(admin, grade_access=True)
    bot.handle(start(new_code(admin, user_id)), T0)
    for typed in ("/grades", "/grades maybe"):
        assert bot.handle(command(typed), T0) == [
            Outgoing(MY_CHAT, messages.GRADES_USAGE)
        ]
    assert not shows_grade_values(admin, user_id)


def test_grades_on_needs_grade_access_and_a_linked_chat(
    admin: Engine, bot: BotCommands
) -> None:
    assert bot.handle(command("/grades on"), T0) == [
        Outgoing(MY_CHAT, messages.NOT_LINKED)
    ]
    user_id = add_student(admin)
    [welcome] = bot.handle(start(new_code(admin, user_id)), T0)
    assert "/grades" not in welcome.text
    assert bot.handle(command("/grades on"), T0) == [
        Outgoing(MY_CHAT, messages.GRADES_NEED_ACCESS)
    ]
    assert not shows_grade_values(admin, user_id)
    [status] = bot.handle(command("/status"), T0)
    assert "Grades:" not in status.text
    # Off needs nothing.
    assert bot.handle(command("/grades off"), T0) == [
        Outgoing(MY_CHAT, messages.GRADES_OFF)
    ]


def test_turning_grade_access_off_turns_grade_values_off(
    admin: Engine, bot: BotCommands
) -> None:
    user_id = add_student(admin, grade_access=True)
    bot.handle(start(new_code(admin, user_id)), T0)
    bot.handle(command("/grades on"), T0)
    with admin.begin() as connection:
        set_grade_access(connection, user_id, on=False, now=T0)
    assert not shows_grade_values(admin, user_id)
    with admin.begin() as connection:
        set_grade_access(connection, user_id, on=True, now=T0)
    assert not shows_grade_values(admin, user_id)


def test_help_lists_grades(bot: BotCommands) -> None:
    [help_reply] = bot.handle(command("/help"), T0)
    assert "/grades on: see your grades in the messages" in help_reply.text
    assert "/grades off: get only a message that a grade is out" in help_reply.text
    assert "/grades" in messages.UNKNOWN_COMMAND
