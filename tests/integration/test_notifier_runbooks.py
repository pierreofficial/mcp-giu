"""The notifier runbooks' database steps (T126) against the Postgres named by
DATABASE_URL: the "suspected notifier compromise" delete (T111 F1), where one
statement leaves no notifications copy, and the re-baseline that makes rotating
`notifier-hmac-key` silent (T111 F5)."""

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import Engine, insert, select, text

from giu_cms_mcp import notifications_cli
from giu_cms_mcp.auth.notifier_vault import (
    NotifierPublicKey,
    seal_copy,
    write_pending_copy,
)
from giu_cms_mcp.cms.session_pool import CmsCredentials
from giu_cms_mcp.config import Secret
from giu_cms_mcp.notifications_cli import main
from giu_cms_mcp.notify.checks import Item, evaluate
from giu_cms_mcp.notify.keys import NotifyHasher
from giu_cms_mcp.store.notifications import (
    NotifyState,
    RunResult,
    delete_all_copies,
    forget_everything_seen,
    get_fingerprints,
    link_chat,
    linked_chat,
    record_sent,
    save_fingerprint,
    set_notify_state,
)
from giu_cms_mcp.store.settings import NOTIFICATIONS_PAUSED, write_flag
from giu_cms_mcp.store.vault import users

T0 = datetime(2026, 9, 1, 12, tzinfo=UTC)
KEY = NotifierPublicKey(
    "v1", rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key()
)


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))
    yield migrated_engine
    write_flag(migrated_engine, NOTIFICATIONS_PAUSED, False)
    with migrated_engine.begin() as connection:
        connection.execute(text("TRUNCATE users CASCADE"))


def add_user(engine: Engine, *, chat: int | None = None) -> UUID:
    user_id = uuid4()
    with engine.begin() as connection:
        connection.execute(
            insert(users).values(
                id=user_id,
                username_key=secrets.token_bytes(32),
                created_at=T0,
                last_seen_at=T0,
            )
        )
        if chat is not None:
            link_chat(connection, user_id, chat, T0)
    return user_id


def with_copy(engine: Engine, state: NotifyState, chat: int) -> UUID:
    user_id = add_user(engine, chat=chat)
    copy = seal_copy(
        CmsCredentials(Secret(f"user-{chat}"), Secret("0" * 32)), user_id, KEY, T0
    )
    with engine.begin() as connection:
        assert write_pending_copy(connection, user_id, copy)
        set_notify_state(connection, user_id, state)
    return user_id


def copies(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(
            connection.execute(text("SELECT count(*) FROM notifier_vault")).scalar_one()
        )


def states(engine: Engine) -> dict[UUID, str | None]:
    with engine.connect() as connection:
        rows = connection.execute(select(users.c.id, users.c.notify_state))
        return {row.id: row.notify_state for row in rows}


def test_one_statement_deletes_every_copy_and_keeps_the_links(engine: Engine) -> None:
    on = with_copy(engine, NotifyState.ON, 1)
    pending = with_copy(engine, NotifyState.PENDING, 2)
    stopped = with_copy(engine, NotifyState.AUTH_STOPPED, 3)
    never = add_user(engine)
    assert copies(engine) == 3

    with engine.begin() as connection:
        assert delete_all_copies(connection) == 3

    assert copies(engine) == 0
    assert states(engine) == {on: "off", pending: "off", stopped: "off", never: None}
    with engine.connect() as connection:
        # Every linked student can still be told what happened.
        assert [linked_chat(connection, u) for u in (on, pending, stopped)] == [1, 2, 3]
        assert delete_all_copies(connection) == 0


def test_the_command_runs_only_with_yes_and_notifications_paused(
    engine: Engine,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(notifications_cli, "configure_logging", lambda process: None)
    with_copy(engine, NotifyState.ON, 1)
    with_copy(engine, NotifyState.ON, 2)

    assert main(["delete-all-copies"]) == 2
    assert main(["delete-all-copies", "--yes"]) == 1
    assert "kill-switch --notifications on" in capsys.readouterr().err
    assert copies(engine) == 2

    write_flag(engine, NOTIFICATIONS_PAUSED, True)
    assert main(["delete-all-copies", "--yes"]) == 0

    assert "Deleted 2 notifications copies" in capsys.readouterr().out
    assert copies(engine) == 0
    [record] = [r for r in caplog.records if r.getMessage() == "notify_copies_deleted"]
    assert record.__dict__["count"] == 2


ITEMS = [
    Item(("CSEN 401", "Quiz 1"), ("9/10",), "Quiz 1: 9/10"),
    Item(("CSEN 401", "Quiz 2"), ("7/10",), "Quiz 2: 7/10"),
]
OLD_KEY = NotifyHasher(Secret(b"o" * 32))
NEW_KEY = NotifyHasher(Secret(b"n" * 32))


def seen_with(engine: Engine, user_id: UUID, hasher: NotifyHasher) -> None:
    """What a student's grades check stores after a baseline and one sent message."""
    with engine.begin() as connection:
        evaluate(connection, hasher, user_id, "grades", ITEMS, now=T0)
        key = hasher.item_key(user_id, "grades", ("CSEN 401", "Quiz 3"))
        fingerprint = hasher.fingerprint(
            user_id, "grades", ("CSEN 401", "Quiz 3"), ("8",)
        )
        save_fingerprint(connection, user_id, "grades", key, fingerprint, T0)
        record_sent(
            connection, user_id, hasher.event_key(user_id, "grades", ("e",)), T0
        )


def test_a_new_hmac_key_alone_would_message_every_item(engine: Engine) -> None:
    user_id = add_user(engine)
    seen_with(engine, user_id, OLD_KEY)
    with engine.begin() as connection:
        evaluation = evaluate(connection, NEW_KEY, user_id, "grades", ITEMS, now=T0)
    assert evaluation.result == RunResult.OK
    assert len(evaluation.news) == len(ITEMS)


def test_rebaselining_makes_the_new_hmac_key_silent(engine: Engine) -> None:
    users_ = [add_user(engine), add_user(engine)]
    for user_id in users_:
        seen_with(engine, user_id, OLD_KEY)

    with engine.begin() as connection:
        assert forget_everything_seen(connection) == 2 * (len(ITEMS) + 2)
        assert (
            connection.execute(
                text("SELECT count(*) FROM notify_sent_log")
            ).scalar_one()
            == 0
        )

    for user_id in users_:
        with engine.begin() as connection:
            first = evaluate(connection, NEW_KEY, user_id, "grades", ITEMS, now=T0)
            again = evaluate(connection, NEW_KEY, user_id, "grades", ITEMS, now=T0)
            assert (
                len(get_fingerprints(connection, user_id, "grades")) == len(ITEMS) + 1
            )
        assert (first.result, first.news) == (RunResult.BASELINE, [])
        assert (again.result, again.news) == (RunResult.OK, [])


def test_the_rebaseline_command_runs_only_with_notifications_paused(
    engine: Engine,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(notifications_cli, "configure_logging", lambda process: None)
    seen_with(engine, add_user(engine), OLD_KEY)

    assert main(["rebaseline"]) == 2
    assert main(["rebaseline", "--yes"]) == 1
    write_flag(engine, NOTIFICATIONS_PAUSED, True)
    assert main(["rebaseline", "--yes"]) == 0

    assert "Deleted 4 fingerprints" in capsys.readouterr().out
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT count(*) FROM notify_fingerprints")
            ).scalar_one()
            == 0
        )
