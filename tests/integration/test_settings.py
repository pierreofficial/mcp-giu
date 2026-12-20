"""The kill switch against the Postgres named by DATABASE_URL (T060)."""

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, delete, select

from giu_cms_mcp import kill_switch_cli
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.store.settings import (
    CMS_PAUSED,
    PORTAL_PAUSED,
    cms_paused_changed_at,
    read_cms_paused,
    read_portal_paused,
    settings,
    write_cms_paused,
    write_flag,
)


@pytest.fixture
def engine(migrated_engine: Engine) -> Iterator[Engine]:
    write_cms_paused(migrated_engine, False)
    yield migrated_engine
    write_cms_paused(migrated_engine, False)


def test_migration_seeds_the_switch_off(migrated_engine: Engine) -> None:
    # Every test here leaves the switch off, so the seeded value is still visible.
    with migrated_engine.connect() as connection:
        value = connection.execute(
            select(settings.c.value).where(settings.c.key == CMS_PAUSED)
        ).scalar_one()

    assert value is False


def test_write_and_read_round_trip(engine: Engine) -> None:
    before = cms_paused_changed_at(engine)

    write_cms_paused(engine, True)

    assert read_cms_paused(engine) is True
    after = cms_paused_changed_at(engine)
    assert before is not None and after is not None and after >= before
    write_cms_paused(engine, False)
    assert read_cms_paused(engine) is False


def test_a_missing_row_counts_as_off_and_is_recreated(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(delete(settings).where(settings.c.key == CMS_PAUSED))

    assert read_cms_paused(engine) is False
    write_cms_paused(engine, True)
    assert read_cms_paused(engine) is True


def test_the_portal_switch_is_its_own_row(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(delete(settings).where(settings.c.key == PORTAL_PAUSED))
    assert read_portal_paused(engine) is False

    write_flag(engine, PORTAL_PAUSED, True)
    try:
        assert read_portal_paused(engine) is True
        assert read_cms_paused(engine) is False
    finally:
        write_flag(engine, PORTAL_PAUSED, False)


def test_a_running_switch_follows_the_database(engine: Engine) -> None:
    from_settings = KillSwitch.from_settings(load_settings())
    switch = KillSwitch(lambda: read_cms_paused(engine), max_age=0)

    assert not from_settings.paused()
    assert not switch.paused()
    write_cms_paused(engine, True)
    assert switch.paused()
    write_cms_paused(engine, False)
    assert not switch.paused()


def test_the_command_flips_the_switch(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Keeps pytest's log handlers: the CLI would replace the root handlers.
    monkeypatch.setattr(kill_switch_cli, "configure_logging", lambda process: None)
    env = {"DATABASE_URL": os.environ["DATABASE_URL"]}

    assert kill_switch_cli.main(["on"], env) == 0
    assert read_cms_paused(engine) is True
    assert kill_switch_cli.main(["status"], env) == 0
    assert kill_switch_cli.main(["off"], env) == 0
    assert read_cms_paused(engine) is False

    out = capsys.readouterr().out.splitlines()
    assert [line.split(" since ")[0] for line in out] == [
        "Kill switch: on",
        "Kill switch: on",
        "Kill switch: off",
    ]
