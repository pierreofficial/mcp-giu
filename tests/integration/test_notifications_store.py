"""The notifications store (T113) against the Postgres named by DATABASE_URL."""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, insert, select, text
from sqlalchemy.exc import IntegrityError

from giu_cms_mcp.config import Secret
from giu_cms_mcp.store.notifications import (
    LINK_CODE_LIFETIME,
    SENT_LOG_RETENTION,
    DueCheck,
    ExpiredCodes,
    NotificationSettings,
    NotifierCopy,
    NotifyState,
    RunResult,
    Upstream,
    add_link_code,
    chat_owner,
    claim_due_checks,
    delete_copy,
    delete_expired_link_codes,
    delete_fingerprints,
    delete_old_sent_log,
    get_auth_health,
    get_fingerprints,
    get_notification_settings,
    get_seen_notification_id,
    link_chat,
    link_code_hash,
    linked_chat,
    load_copy,
    notify_schedule,
    record_auth_failure,
    record_auth_ok,
    record_check,
    record_sent,
    record_sign_in,
    redeem_link_code,
    save_copy,
    save_fingerprint,
    save_notification_settings,
    save_seen_notification_id,
    schedule_check,
    set_notify_state,
    telegram_link_codes,
    unlink_chat,
    unschedule_checks,
    was_sent,
)
from giu_cms_mcp.store.vault import users

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
    yield migrated_engine


def add_user(engine: Engine, state: NotifyState | None = None) -> UUID:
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
    return user_id


def a_copy(created_at: datetime = T0) -> NotifierCopy:
    return NotifierCopy(
        id=uuid4(),
        ciphertext=secrets.token_bytes(48),
        nonce=secrets.token_bytes(12),
        wrapped_key=secrets.token_bytes(256),
        key_version="v1",
        created_at=created_at,
    )


def test_a_portal_401_stops_only_the_portal_and_a_cms_401_stops_both(
    engine: Engine,
) -> None:
    user_id = add_user(engine)
    with engine.begin() as connection:
        record_auth_ok(connection, user_id, T0)
        record_auth_failure(connection, user_id, Upstream.PORTAL, T0)
        health = get_auth_health(connection, user_id)
        assert health is not None
        assert health.may_log_in(Upstream.CMS)
        assert not health.may_log_in(Upstream.PORTAL)

        later = T0 + timedelta(hours=1)
        record_auth_failure(connection, user_id, Upstream.CMS, later)
        health = get_auth_health(connection, user_id)
        assert health is not None
        assert not health.may_log_in(Upstream.CMS)
        # The first 401's time is kept.
        assert health.portal_auth_failed_at == T0
        assert health.cms_auth_failed_at == later
        assert health.last_auth_ok_at == T0
        assert get_auth_health(connection, uuid4()) is None


def test_signing_in_again_clears_the_flags_and_estimates_the_password_change(
    engine: Engine,
) -> None:
    user_id = add_user(engine)
    signed_in = T0 + timedelta(days=2)
    with engine.begin() as connection:
        record_auth_ok(connection, user_id, T0)
        record_sign_in(connection, user_id, T0 + timedelta(days=1))
        health = get_auth_health(connection, user_id)
        assert health is not None
        assert health.password_changed_at is None

        record_auth_failure(connection, user_id, Upstream.CMS, T0 + timedelta(days=1))
        record_sign_in(connection, user_id, signed_in)
        health = get_auth_health(connection, user_id)
        assert health is not None
        assert health.may_log_in(Upstream.CMS) and health.may_log_in(Upstream.PORTAL)
        assert health.last_auth_ok_at == signed_in
        assert health.password_changed_at == T0 + timedelta(days=1)


def test_a_link_code_is_single_use_newest_only_and_expires(engine: Engine) -> None:
    user_id = add_user(engine)
    first = link_code_hash(Secret(secrets.token_urlsafe(16)))
    second = link_code_hash(Secret(secrets.token_urlsafe(16)))
    assert len(first) == 32 and first != second
    with engine.begin() as connection:
        assert add_link_code(connection, user_id, first, T0) == T0 + LINK_CODE_LIFETIME
        add_link_code(connection, user_id, second, T0)
        # Only the newest link works.
        assert redeem_link_code(connection, first, T0) is None
        assert redeem_link_code(connection, second, T0) == user_id
        assert redeem_link_code(connection, second, T0) is None

        add_link_code(connection, user_id, first, T0)
        assert redeem_link_code(connection, first, T0 + LINK_CODE_LIFETIME) is None


def test_a_chat_is_linked_to_one_student(engine: Engine) -> None:
    alice, bob = add_user(engine), add_user(engine)
    with engine.begin() as connection:
        link_chat(connection, alice, 1001, T0)
        link_chat(connection, alice, 1002, T0)
        assert linked_chat(connection, alice) == 1002
        assert chat_owner(connection, 1002) == alice
        assert chat_owner(connection, 1001) is None
    with pytest.raises(IntegrityError), engine.begin() as connection:
        link_chat(connection, bob, 1002, T0)
    with engine.begin() as connection:
        assert unlink_chat(connection, alice)
        assert not unlink_chat(connection, alice)
        assert linked_chat(connection, alice) is None


def test_settings_default_to_no_categories_and_quiet_hours_at_night(
    engine: Engine,
) -> None:
    user_id = add_user(engine)
    with engine.begin() as connection:
        assert get_notification_settings(connection, user_id) is None
        connection.execute(
            text(
                "INSERT INTO notification_settings (user_id, updated_at)"
                " VALUES (:u, :t)"
            ),
            {"u": user_id, "t": T0},
        )
        stored = get_notification_settings(connection, user_id)
        assert stored == NotificationSettings((), time(0, 0), time(7, 0))
        # Grades say only that they're out until the student sends /grades on.
        assert stored is not None and stored.show_grade_values is False
        chosen = NotificationSettings(("grades", "exam_seats"), None, None)
        save_notification_settings(connection, user_id, chosen, T0)
        assert get_notification_settings(connection, user_id) == chosen
        shown = NotificationSettings(("midterms",), show_grade_values=True)
        save_notification_settings(connection, user_id, shown, T0)
        assert get_notification_settings(connection, user_id) == shown
    with pytest.raises(ValueError, match="both a start and an end"):
        NotificationSettings((), time(1, 0), None)


def test_the_copy_is_saved_replaced_and_deleted(engine: Engine) -> None:
    user_id = add_user(engine)
    first, second = a_copy(), a_copy(T0 + timedelta(minutes=1))
    with engine.begin() as connection:
        assert load_copy(connection, user_id) is None
        save_copy(connection, user_id, first)
        save_copy(connection, user_id, second)
        assert load_copy(connection, user_id) == second
        assert delete_copy(connection, user_id)
        assert not delete_copy(connection, user_id)


def test_only_students_whose_notifications_are_on_are_claimed(engine: Engine) -> None:
    on = add_user(engine, NotifyState.ON)
    pending = add_user(engine, NotifyState.PENDING)
    stopped = add_user(engine, NotifyState.AUTH_STOPPED)
    with engine.begin() as connection:
        for user_id in (on, pending, stopped):
            schedule_check(connection, user_id, "grades", T0)
        schedule_check(connection, on, "exam_seats", T0 + timedelta(minutes=5))

    with engine.begin() as connection:
        claimed = claim_due_checks(connection, T0, 10)
        assert [(c.user_id, c.category) for c in claimed] == [(on, "grades")]
        # Another notifier skips the locked row.
        with engine.begin() as other:
            assert claim_due_checks(other, T0 + timedelta(hours=1), 10) == [
                DueCheck(on, "exam_seats")
            ]
        later = T0 + timedelta(hours=1)
        record_check(connection, on, "grades", RunResult.BASELINE, T0, later)
        row = connection.execute(
            select(notify_schedule).where(
                notify_schedule.c.user_id == on, notify_schedule.c.category == "grades"
            )
        ).one()
        assert (row.last_result, row.last_run_at, row.next_due_at) == (
            "baseline",
            T0,
            later,
        )
        # Rescheduling keeps the last result.
        schedule_check(connection, on, "grades", T0)
        assert unschedule_checks(connection, on, ["grades"]) == 1
        assert unschedule_checks(connection, on) == 1


def test_fingerprints_feed_and_sent_log(engine: Engine) -> None:
    user_id = add_user(engine)
    item, old, new = b"i" * 32, b"o" * 32, b"n" * 32
    with engine.begin() as connection:
        save_fingerprint(connection, user_id, "grades", item, old, T0)
        save_fingerprint(connection, user_id, "grades", item, new, T0)
        assert get_fingerprints(connection, user_id, "grades") == {item: new}
        assert get_fingerprints(connection, user_id, "exam_seats") == {}
        assert delete_fingerprints(connection, user_id) == 1

        assert get_seen_notification_id(connection, user_id) is None
        save_seen_notification_id(connection, user_id, 42, T0)
        save_seen_notification_id(connection, user_id, 7, T0)
        assert get_seen_notification_id(connection, user_id) == 42

        event = b"e" * 32
        assert not was_sent(connection, user_id, event)
        assert record_sent(connection, user_id, event, T0)
        assert not record_sent(connection, user_id, event, T0)
        assert was_sent(connection, user_id, event)


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO notify_sent_log VALUES (:u, 'short', now())",
        (
            "INSERT INTO notify_fingerprints VALUES (:u, 'grades', 'short',"
            " decode(repeat('00', 32), 'hex'), now())"
        ),
        "INSERT INTO telegram_link_codes VALUES ('short', :u, now())",
        (
            "INSERT INTO notification_settings (user_id, quiet_start, quiet_end,"
            " updated_at) VALUES (:u, '01:00', NULL, now())"
        ),
        "UPDATE users SET notify_state = 'maybe' WHERE id = :u",
        "INSERT INTO rate_budget (upstream) VALUES ('moodle')",
        "UPDATE rate_budget SET live_sent = -1 WHERE upstream = 'cms'",
    ],
)
def test_the_constraints_refuse_bad_rows(engine: Engine, statement: str) -> None:
    user_id = add_user(engine)
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(statement), {"u": user_id})


def test_no_column_holds_a_grade_or_a_plain_username(engine: Engine) -> None:
    with engine.connect() as connection:
        columns = connection.execute(
            text(
                "SELECT table_name, column_name, data_type"
                " FROM information_schema.columns"
                " WHERE table_schema = 'public' AND (table_name LIKE 'notif%'"
                " OR table_name LIKE 'telegram%' OR table_name = 'rate_budget')"
            )
        ).all()
    # The one exception: the student's /grades on choice (T136), a yes or no.
    choice = ("notification_settings", "show_grade_values", "boolean")
    assert choice in [tuple(column) for column in columns]
    names = {column for _, column, _ in columns} - {choice[1]}
    assert names, "the notification tables exist"
    assert not {n for n in names if "grade" in n or "username" in n or n == "value"}


def test_the_sweep_deletes_sent_log_rows_older_than_90_days(engine: Engine) -> None:
    user_id = add_user(engine)
    now = T0 + SENT_LOG_RETENTION + timedelta(days=1)
    with engine.begin() as connection:
        record_sent(connection, user_id, b"o" * 32, T0)
        record_sent(connection, user_id, b"n" * 32, now - timedelta(days=1))

    assert delete_old_sent_log(engine, now) == 1
    with engine.connect() as connection:
        assert not was_sent(connection, user_id, b"o" * 32)
        assert was_sent(connection, user_id, b"n" * 32)


def test_an_expired_code_deletes_the_pending_copy_unless_a_newer_code_remains(
    engine: Engine,
) -> None:
    abandoned = add_user(engine, NotifyState.PENDING)
    retried = add_user(engine, NotifyState.PENDING)
    linked = add_user(engine, NotifyState.ON)
    with engine.begin() as connection:
        for user_id in (abandoned, retried, linked):
            save_copy(connection, user_id, a_copy())
            add_link_code(
                connection, user_id, secrets.token_bytes(32), T0 - LINK_CODE_LIFETIME
            )
        # The second student's newer code, added as a race with the sweep would
        # (`add_link_code` would delete the expired one), hasn't expired.
        connection.execute(
            insert(telegram_link_codes).values(
                code_hash=secrets.token_bytes(32),
                user_id=retried,
                expires_at=T0 + LINK_CODE_LIFETIME,
            )
        )

    assert delete_expired_link_codes(engine, T0).codes == 3
    with engine.connect() as connection:
        assert load_copy(connection, abandoned) is None
        assert load_copy(connection, retried) is not None
        assert load_copy(connection, linked) is not None
        states = dict(
            connection.execute(select(users.c.id, users.c.notify_state)).all()
        )
    assert states == {
        abandoned: NotifyState.OFF,
        retried: NotifyState.PENDING,
        linked: NotifyState.ON,
    }
    assert delete_expired_link_codes(engine, T0) == ExpiredCodes(0, 0)


def test_set_notify_state(engine: Engine) -> None:
    user_id = add_user(engine)
    with engine.begin() as connection:
        set_notify_state(connection, user_id, NotifyState.PENDING)
        health = get_auth_health(connection, user_id)
        assert health is not None and health.notify_state is NotifyState.PENDING
        set_notify_state(connection, user_id, None)
        health = get_auth_health(connection, user_id)
        assert health is not None and health.notify_state is None
