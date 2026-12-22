"""The T115 additions to the notifications store, against the Postgres named by
DATABASE_URL: the Telegram name, default settings, the schedule sync, grade access
off, and the connection use read for the expiry warnings."""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, select, text

from giu_cms_mcp.store.grade_access import set_grade_access
from giu_cms_mcp.store.notifications import (
    Category,
    NotificationSettings,
    drop_grade_categories,
    ensure_notification_settings,
    get_notification_settings,
    get_telegram_link,
    link_chat,
    linked_connection_use,
    notify_schedule,
    save_notification_settings,
    schedule_check,
    sync_schedule,
)
from giu_cms_mcp.store.oauth import oauth_clients
from giu_cms_mcp.store.vault import connections, users

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)
GRADES = (Category.MIDTERMS, Category.TRANSCRIPT, Category.COURSE_GRADES)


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


def add_user(engine: Engine, *, grade_access: bool = False) -> UUID:
    user_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
                grade_access_at=T0 if grade_access else None,
            )
        )
    return user_id


def add_connection(
    engine: Engine, user_id: UUID, last_used_at: datetime, status: str = "active"
) -> None:
    with engine.begin() as connection:
        connection.execute(
            insert(connections).values(
                id=uuid4(),
                user_id=user_id,
                client_id="fake-client",
                created_at=T0,
                last_used_at=last_used_at,
                status=status,
            )
        )


def schedule(engine: Engine, user_id: UUID) -> dict[str, datetime]:
    with engine.connect() as connection:
        rows = connection.execute(
            select(notify_schedule.c.category, notify_schedule.c.next_due_at).where(
                notify_schedule.c.user_id == user_id
            )
        ).all()
    return {row.category: row.next_due_at for row in rows}


def test_the_telegram_name_is_stored_cleaned_and_replaced_on_relink(
    engine: Engine,
) -> None:
    user_id = add_user(engine)
    with engine.begin() as connection:
        link_chat(connection, user_id, 111, T0, display_name="Mona\u202e \n Ali\x00")
        first = get_telegram_link(connection, user_id)
        link_chat(connection, user_id, 222, T0 + timedelta(1), display_name=None)
        second = get_telegram_link(connection, user_id)
    assert first is not None and first.display_name == "Mona Ali"
    assert second is not None
    assert (second.chat_id, second.linked_at, second.display_name) == (
        222,
        T0 + timedelta(1),
        None,
    )


def test_default_settings_are_saved_once_with_grade_categories_only_with_access(
    engine: Engine,
) -> None:
    without, with_access = add_user(engine), add_user(engine, grade_access=True)
    with engine.begin() as connection:
        plain = ensure_notification_settings(
            connection, without, grade_access=False, now=T0
        )
        full = ensure_notification_settings(
            connection, with_access, grade_access=True, now=T0
        )
        save_notification_settings(
            connection, without, NotificationSettings(("exam_seats",), None, None), T0
        )
        kept = ensure_notification_settings(
            connection, without, grade_access=False, now=T0
        )
    assert not set(GRADES) & set(plain.categories)
    assert (plain.quiet_start, plain.quiet_end) == (time(0), time(7))
    assert set(full.categories) == set(Category)
    assert kept == NotificationSettings(("exam_seats",), None, None)


def test_the_schedule_sync_keeps_due_times_adds_new_and_deletes_the_rest(
    engine: Engine,
) -> None:
    user_id = add_user(engine)
    later = T0 + timedelta(hours=3)
    with engine.begin() as connection:
        schedule_check(connection, user_id, "cms_content", later)
        schedule_check(connection, user_id, "midterms", later)
        sync_schedule(connection, user_id, ["cms_content", "exam_seats"], T0)
    assert schedule(engine, user_id) == {"cms_content": later, "exam_seats": T0}
    with engine.begin() as connection:
        sync_schedule(connection, user_id, [], T0)
    assert schedule(engine, user_id) == {}


def test_turning_grade_access_off_drops_the_grade_categories_and_checks(
    engine: Engine,
) -> None:
    user_id = add_user(engine, grade_access=True)
    with engine.begin() as connection:
        save_notification_settings(
            connection,
            user_id,
            NotificationSettings(("cms_content", "midterms", "transcript")),
            T0,
        )
        sync_schedule(connection, user_id, ["cms_content", "midterms"], T0)
        set_grade_access(connection, user_id, on=False, now=T0)
        settings = get_notification_settings(connection, user_id)
        set_grade_access(connection, user_id, on=True, now=T0)
        after_on = get_notification_settings(connection, user_id)
        drop_grade_categories(connection, add_user(engine), T0)  # no settings: no-op
    assert settings is not None and settings.categories == ("cms_content",)
    assert after_on == settings
    assert set(schedule(engine, user_id)) == {"cms_content"}


def test_connection_use_is_the_newest_active_one_per_linked_student(
    engine: Engine,
) -> None:
    used, no_active, unlinked = add_user(engine), add_user(engine), add_user(engine)
    add_connection(engine, used, T0)
    add_connection(engine, used, T0 + timedelta(days=2))
    add_connection(engine, used, T0 + timedelta(days=5), status="invalid")
    add_connection(engine, no_active, T0, status="invalid")
    add_connection(engine, unlinked, T0)
    with engine.begin() as connection:
        link_chat(connection, used, 1, T0)
        link_chat(connection, no_active, 2, T0)
        uses = {use.user_id: use for use in linked_connection_use(connection)}
    assert set(uses) == {used, no_active}
    assert (uses[used].chat_id, uses[used].last_used_at) == (1, T0 + timedelta(2))
    assert uses[no_active].last_used_at is None
