"""Telegram notifications on `web`'s side (T115): `TelegramNotifications` and the
three Telegram tools, against the Postgres named by DATABASE_URL."""

import asyncio
import secrets
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fake_cms import FAKE_USERNAME
from sqlalchemy import Engine, delete, func, insert, select, text, update
from tool_harness import FakeCredentialSource, call
from tool_harness import text as result_text

from giu_cms_mcp.auth.notifier_vault import NotifierPublicKey, stop_after_auth_failure
from giu_cms_mcp.auth.telegram_link import (
    LinkOffer,
    LinkRefusal,
    NotificationsError,
    TelegramNotifications,
)
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.notify.bot import BotCommands, BotUpdate
from giu_cms_mcp.server import GiuServer, create_server
from giu_cms_mcp.store.notifications import (
    LINK_CODE_LIFETIME,
    Category,
    NotificationSettings,
    NotifyState,
    Upstream,
    get_auth_health,
    get_notification_settings,
    load_copy,
    notify_schedule,
    record_sign_in,
    telegram_link_codes,
)
from giu_cms_mcp.store.vault import users

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)
CHAT = 4242


@pytest.fixture(scope="module")
def public_key() -> NotifierPublicKey:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return NotifierPublicKey(version="v1", key=key.public_key())


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
    yield migrated_engine


@pytest.fixture
def service(engine: Engine, public_key: NotifierPublicKey) -> TelegramNotifications:
    return TelegramNotifications(
        engine, public_key, "@mcpuni_bot", site_url="https://x", clock=lambda: T0
    )


class Credentials:
    """A credentials getter that counts its calls."""

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self) -> CmsCredentials:
        self.calls += 1
        return await FakeCredentialSource().credentials("any")


def add_student(
    engine: Engine,
    *,
    state: NotifyState | None = None,
    grade_access: bool = False,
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
                grade_access_at=T0 if grade_access else None,
            )
        )
    return user_id


def state_of(engine: Engine, user_id: UUID) -> NotifyState | None:
    with engine.connect() as connection:
        value = connection.execute(
            select(users.c.notify_state).where(users.c.id == user_id)
        ).scalar_one()
    return None if value is None else NotifyState(value)


def code_count(engine: Engine, user_id: UUID) -> int:
    with engine.connect() as connection:
        return connection.execute(
            select(func.count())
            .select_from(telegram_link_codes)
            .where(telegram_link_codes.c.user_id == user_id)
        ).scalar_one()


def has_copy(engine: Engine, user_id: UUID) -> bool:
    with engine.connect() as connection:
        return load_copy(connection, user_id) is not None


def link(
    service: TelegramNotifications,
    user_id: UUID,
    credentials: Credentials | None = None,
    **kwargs: bool,
) -> LinkOffer | LinkRefusal:
    return asyncio.run(
        service.start_link(user_id, credentials or Credentials(), **kwargs)
    )


def code_of(offer: LinkOffer | LinkRefusal) -> str:
    assert isinstance(offer, LinkOffer)
    url = urlsplit(offer.url)
    assert (url.scheme, url.netloc, url.path) == ("https", "t.me", "/mcpuni_bot")
    return parse_qs(url.query)["start"][0]


def press_start(engine: Engine, code: str, chat_id: int = CHAT) -> str:
    replies = BotCommands(engine).handle(
        BotUpdate(chat_id, "private", f"/start {code}", "Mona"),
        T0 + timedelta(minutes=1),
    )
    return replies[-1].text


# The service -----------------------------------------------------------------


@pytest.mark.parametrize("state", [None, NotifyState.OFF, NotifyState.PENDING])
def test_a_link_writes_a_pending_copy_and_a_code_that_the_bot_redeems(
    engine: Engine, service: TelegramNotifications, state: NotifyState | None
) -> None:
    user_id = add_student(engine, state=state)
    credentials = Credentials()

    offer = link(service, user_id, credentials)

    assert isinstance(offer, LinkOffer)
    assert offer.relink is False
    assert offer.expires_at == T0 + LINK_CODE_LIFETIME
    assert "start=" not in repr(offer)
    assert credentials.calls == 1
    assert state_of(engine, user_id) is NotifyState.PENDING
    assert has_copy(engine, user_id)
    assert code_count(engine, user_id) == 1
    assert "linked" in press_start(engine, code_of(offer))
    assert state_of(engine, user_id) is NotifyState.ON


def test_only_the_code_hash_is_stored(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine)
    code = code_of(link(service, user_id))

    with engine.connect() as connection:
        stored = connection.execute(select(telegram_link_codes)).one()
    assert code.encode() not in bytes(stored.code_hash)
    assert len(code) == 32


def test_when_notifications_are_on_a_link_only_moves_them(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine)
    press_start(engine, code_of(link(service, user_id)))
    with engine.connect() as connection:
        copy_before = load_copy(connection, user_id)
    credentials = Credentials()

    offer = link(service, user_id, credentials)

    assert isinstance(offer, LinkOffer) and offer.relink
    assert credentials.calls == 0
    with engine.connect() as connection:
        assert load_copy(connection, user_id) == copy_before
    assert state_of(engine, user_id) is NotifyState.ON
    press_start(engine, code_of(offer), chat_id=CHAT + 1)
    assert state_of(engine, user_id) is NotifyState.ON


def test_after_the_university_refused_the_password_a_link_needs_a_sign_in(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine, state=NotifyState.AUTH_STOPPED)

    assert link(service, user_id) is LinkRefusal.AUTH_STOPPED
    assert code_count(engine, user_id) == 0
    assert not has_copy(engine, user_id)

    offer = link(service, user_id, fresh_sign_in=True)
    assert isinstance(offer, LinkOffer) and not offer.relink
    assert state_of(engine, user_id) is NotifyState.PENDING


def test_an_unknown_student_gets_no_link(service: TelegramNotifications) -> None:
    assert link(service, uuid.uuid4()) is LinkRefusal.UNKNOWN_USER


def test_settings_merge_and_only_reach_the_schedule_when_on(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine)

    view = asyncio.run(
        service.update_settings(
            user_id,
            categories={Category.EXAM_SEATS: False},
            quiet_hours=(time(22), time(6)),
        )
    )

    assert Category.EXAM_SEATS not in view.settings.categories
    assert Category.CMS_CONTENT in view.settings.categories
    assert (view.settings.quiet_start, view.settings.quiet_end) == (time(22), time(6))
    with engine.connect() as connection:
        assert connection.execute(select(notify_schedule)).first() is None

    press_start(engine, code_of(link(service, user_id)))
    asyncio.run(service.update_settings(user_id, quiet_hours="off"))
    asyncio.run(
        service.update_settings(user_id, categories={Category.CMS_CONTENT: False})
    )

    with engine.connect() as connection:
        saved = get_notification_settings(connection, user_id)
        scheduled = set(
            connection.execute(select(notify_schedule.c.category)).scalars()
        )
    assert saved is not None
    assert (saved.quiet_start, saved.quiet_end) == (None, None)
    assert scheduled == {"announcement_changes", "attendance_warnings"}


def test_grade_categories_need_grade_access(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine)

    with pytest.raises(NotificationsError, match="grade access"):
        asyncio.run(
            service.update_settings(user_id, categories={Category.MIDTERMS: True})
        )

    graded = add_student(engine, grade_access=True)
    view = asyncio.run(
        service.update_settings(graded, categories={Category.MIDTERMS: False})
    )
    assert Category.TRANSCRIPT in view.settings.categories
    assert Category.MIDTERMS not in view.settings.categories


def test_view_shows_defaults_without_saving_them(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine)

    view = asyncio.run(service.view(user_id))

    assert view is not None
    assert view.state is None and view.link is None
    assert view.settings == NotificationSettings(
        tuple(
            c for c in Category if c not in {"midterms", "transcript", "course_grades"}
        )
    )
    with engine.connect() as connection:
        assert get_notification_settings(connection, user_id) is None
    assert asyncio.run(service.view(uuid.uuid4())) is None


def test_turning_off_deletes_the_copy_and_keeps_the_chat(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine)
    press_start(engine, code_of(link(service, user_id)))

    assert asyncio.run(service.turn_off(user_id)) is True

    assert state_of(engine, user_id) is NotifyState.OFF
    assert not has_copy(engine, user_id)
    view = asyncio.run(service.view(user_id))
    assert view is not None and view.link is not None
    assert view.link.chat_id == CHAT
    assert asyncio.run(service.turn_off(user_id)) is False


# Turning back on after a 401 (T123) -------------------------------------------


def stopped_student(engine: Engine, service: TelegramNotifications) -> UUID:
    """A linked student whose notifications a CMS 401 stopped."""
    user_id = add_student(engine, grade_access=True)
    press_start(engine, code_of(link(service, user_id)))
    with engine.begin() as connection:
        stop_after_auth_failure(connection, user_id, Upstream.CMS, T0)
    assert state_of(engine, user_id) is NotifyState.AUTH_STOPPED
    assert not has_copy(engine, user_id)
    return user_id


def rearmed_at(engine: Engine, user_id: UUID) -> datetime | None:
    with engine.connect() as connection:
        value: datetime | None = connection.execute(
            select(users.c.rearmed_at).where(users.c.id == user_id)
        ).scalar_one()
    return value


def test_a_sign_in_after_a_401_turns_notifications_back_on_when_confirmed(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = stopped_student(engine, service)
    last_ok = T0 - timedelta(days=12)
    with engine.begin() as connection:
        connection.execute(delete(notify_schedule))
        connection.execute(
            update(users).where(users.c.id == user_id).values(last_auth_ok_at=last_ok)
        )
        # The sign-in (`auth.vault`): the estimate starts at the last login that
        # worked before the 401 (Q1).
        record_sign_in(connection, user_id, T0)
        health = get_auth_health(connection, user_id)
    assert health is not None and health.password_changed_at == last_ok
    assert health.may_log_in(Upstream.CMS) and health.may_log_in(Upstream.PORTAL)
    credentials = Credentials()

    copy = asyncio.run(service.rearm_offer(user_id, credentials))

    assert copy is not None and credentials.calls == 1
    # The offer alone writes nothing: the student hasn't confirmed yet.
    assert state_of(engine, user_id) is NotifyState.AUTH_STOPPED
    assert not has_copy(engine, user_id)
    assert rearmed_at(engine, user_id) is None

    assert asyncio.run(service.rearm(user_id, copy)) is True

    assert state_of(engine, user_id) is NotifyState.ON
    assert rearmed_at(engine, user_id) == T0
    with engine.connect() as connection:
        assert load_copy(connection, user_id) == copy
        scheduled = set(
            connection.execute(
                select(notify_schedule.c.category).where(
                    notify_schedule.c.user_id == user_id
                )
            ).scalars()
        )
    assert {Category.CMS_CONTENT, Category.MIDTERMS} <= scheduled
    # Already on: a second confirmation changes nothing.
    assert asyncio.run(service.rearm(user_id, copy)) is False


@pytest.mark.parametrize("state", [None, NotifyState.OFF, NotifyState.PENDING])
def test_only_notifications_stopped_by_a_401_are_turned_back_on(
    engine: Engine, service: TelegramNotifications, state: NotifyState | None
) -> None:
    user_id = add_student(engine, state=state)
    credentials = Credentials()

    assert asyncio.run(service.rearm_offer(user_id, credentials)) is None
    assert credentials.calls == 0
    assert asyncio.run(service.rearm_offer(uuid.uuid4(), credentials)) is None


def test_an_unlinked_stopped_student_is_not_turned_back_on(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine, state=NotifyState.AUTH_STOPPED)

    assert asyncio.run(service.rearm_offer(user_id, Credentials())) is None


# The tools -------------------------------------------------------------------


def server_for(user_id: UUID, service: TelegramNotifications | None) -> GiuServer:
    return create_server(
        FakeCredentialSource(), lambda _: str(user_id), notifications=service
    )


def test_telegram_link_gives_the_risk_and_a_single_use_link(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine)

    result = call(server_for(user_id, service), "telegram_link")

    shown = result_text(result)
    assert not result.is_error, shown
    assert "second encrypted copy of your password" in shown
    assert "https://t.me/mcpuni_bot?start=" in shown
    assert "works once" in shown and "15:30 Cairo time" in shown
    assert FAKE_USERNAME not in shown
    assert state_of(engine, user_id) is NotifyState.PENDING


def test_telegram_link_refuses_after_the_password_was_refused(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine, state=NotifyState.AUTH_STOPPED)

    result = call(server_for(user_id, service), "telegram_link")

    assert result.is_error
    assert "auth_invalid" in result_text(result)
    assert "sign in again" in result_text(result)


def test_the_settings_tools_show_and_change_the_settings(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine)
    press_start(engine, code_of(link(service, user_id)))
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE telegram_links SET display_name = :name"),
            {"name": "**Mona** [x](https://evil)"},
        )
    server = server_for(user_id, service)

    shown = result_text(call(server, "get_notification_settings"))
    assert "**Status:** on." in shown
    assert r"\*\*Mona\*\* \[x\](https://evil)" in shown
    assert "| Exam seats | `exam_seats` | on |" in shown
    assert "| Midterm results | `midterms` | needs grade access |" in shown
    assert "Quiet hours: 00:00–07:00" in shown

    shown = result_text(
        call(
            server,
            "set_notification_settings",
            categories={"Exam seats": False},
            quiet_hours="off",
        )
    )
    assert "| Exam seats | `exam_seats` | off |" in shown
    assert "Quiet hours: off." in shown

    shown = result_text(call(server, "set_notification_settings", turn_off=True))
    assert "encrypted copy of the password was deleted" in shown
    assert "**Status:** off." in shown
    assert not has_copy(engine, user_id)


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"categories": {"homework": True}},
        {"categories": {"midterms": True}},
        {"quiet_hours": "07:00-07:00"},
        {"quiet_hours": "25:00-07:00"},
        {"quiet_hours": "evenings"},
    ],
)
def test_set_notification_settings_refuses_bad_arguments(
    engine: Engine, service: TelegramNotifications, arguments: dict[str, object]
) -> None:
    user_id = add_student(engine)

    result = call(
        server_for(user_id, service), "set_notification_settings", **arguments
    )

    assert result.is_error
    assert "not_found" in result_text(result)
    with engine.connect() as connection:
        assert get_notification_settings(connection, user_id) is None


@pytest.mark.parametrize(
    "tool", ["telegram_link", "get_notification_settings", "set_notification_settings"]
)
def test_without_notifications_the_tools_say_so(engine: Engine, tool: str) -> None:
    user_id = add_student(engine)
    arguments = {"turn_off": True} if tool == "set_notification_settings" else {}

    result = call(server_for(user_id, None), tool, **arguments)

    assert result.is_error
    assert "aren't available on this server yet" in result_text(result)
    assert state_of(engine, user_id) is None


def test_a_concurrent_stop_is_retried(
    engine: Engine, service: TelegramNotifications
) -> None:
    user_id = add_student(engine)
    press_start(engine, code_of(link(service, user_id)))
    credentials = Credentials()

    async def stop_then_credentials() -> CmsCredentials:
        return await credentials()

    # Notifications are turned off after the first read saw them on.
    first_state = service._state

    def stale_state(user_id: UUID) -> NotifyState | None | LinkRefusal:
        result = first_state(user_id)
        with engine.begin() as connection:
            connection.execute(
                update(users).where(users.c.id == user_id).values(notify_state="off")
            )
        service._state = first_state  # type: ignore[method-assign]
        return result

    service._state = stale_state  # type: ignore[method-assign]

    offer = asyncio.run(service.start_link(user_id, stop_then_credentials))

    assert isinstance(offer, LinkOffer) and not offer.relink
    assert credentials.calls == 1
    assert state_of(engine, user_id) is NotifyState.PENDING
