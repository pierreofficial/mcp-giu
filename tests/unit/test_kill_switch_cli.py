import logging
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError

from giu_cms_mcp import kill_switch_cli
from giu_cms_mcp.__main__ import main

ENV = {"DATABASE_URL": "postgresql://giu:fake-db-password@localhost:5432/giu"}
CHANGED_AT = datetime(2026, 12, 20, 9, 30, tzinfo=UTC)


class FakeStore:
    def __init__(self) -> None:
        self.flags: dict[str, bool] = {}
        self.writes: list[bool] = []
        self.keys: list[str] = []
        self.error: Exception | None = None

    @property
    def paused(self) -> bool:
        return self.flags.get("cms_paused", False)

    @paused.setter
    def paused(self, value: bool) -> None:
        self.flags["cms_paused"] = value

    def read(self, engine: Engine, key: str) -> bool:
        if self.error is not None:
            raise self.error
        return self.flags.get(key, False)

    def write(self, engine: Engine, key: str, paused: bool) -> None:
        if self.error is not None:
            raise self.error
        self.writes.append(paused)
        self.keys.append(key)
        self.flags[key] = paused

    def changed_at(self, engine: Engine, key: str) -> datetime:
        return CHANGED_AT


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeStore]:
    fake = FakeStore()
    monkeypatch.setattr(kill_switch_cli, "read_flag", fake.read)
    monkeypatch.setattr(kill_switch_cli, "write_flag", fake.write)
    monkeypatch.setattr(kill_switch_cli, "flag_changed_at", fake.changed_at)
    # Keeps the test's log capture: the CLI would install the JSON handler.
    monkeypatch.setattr(kill_switch_cli, "configure_logging", lambda process: None)
    yield fake


def test_on_writes_the_setting_and_logs_it(
    store: FakeStore,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=kill_switch_cli.__name__):
        assert kill_switch_cli.main(["on"], ENV) == 0

    assert store.writes == [True]
    assert capsys.readouterr().out.startswith(
        "Kill switch: on since 2026-12-20 09:30:00 UTC."
    )
    record = caplog.records[-1]
    assert record.getMessage() == "kill_switch_set"
    assert record.__dict__["paused"] is True
    assert record.levelno == logging.WARNING


def test_off_writes_the_setting(
    store: FakeStore, capsys: pytest.CaptureFixture[str]
) -> None:
    store.paused = True

    assert kill_switch_cli.main(["off"], ENV) == 0

    assert store.writes == [False]
    assert capsys.readouterr().out.startswith("Kill switch: off")


def test_status_only_reads_and_mentions_the_environment_override(
    store: FakeStore, capsys: pytest.CaptureFixture[str]
) -> None:
    assert kill_switch_cli.main(["status"], {**ENV, "CMS_PAUSED": "1"}) == 0

    assert store.writes == []
    out = capsys.readouterr().out
    assert out.startswith("Kill switch: off")
    assert "CMS_PAUSED is set" in out


def test_database_error_points_to_the_environment_override(
    store: FakeStore, capsys: pytest.CaptureFixture[str]
) -> None:
    store.error = OperationalError("SELECT", {}, Exception("fake-db-password"))

    assert kill_switch_cli.main(["on"], ENV) == 1

    err = capsys.readouterr().err
    assert "CMS_PAUSED=1" in err
    assert "fake-db-password" not in err


def test_portal_switch_writes_its_own_setting(
    store: FakeStore,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=kill_switch_cli.__name__):
        assert kill_switch_cli.main(["--portal", "on"], ENV) == 0

    assert store.keys == ["portal_paused"]
    assert store.flags == {"portal_paused": True}
    assert capsys.readouterr().out.startswith(
        "Portal switch: on since 2026-12-20 09:30:00 UTC."
    )
    assert caplog.records[-1].getMessage() == "portal_switch_set"


def test_portal_status_mentions_its_environment_override(
    store: FakeStore, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        kill_switch_cli.main(["--portal", "status"], {**ENV, "PORTAL_PAUSED": "1"}) == 0
    )

    out = capsys.readouterr().out
    assert out.startswith("Portal switch: off")
    assert "PORTAL_PAUSED is set" in out


def test_notifications_switch_writes_its_own_setting(
    store: FakeStore,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=kill_switch_cli.__name__):
        assert kill_switch_cli.main(["--notifications", "on"], ENV) == 0

    assert store.flags == {"notifications_paused": True}
    assert capsys.readouterr().out.startswith(
        "Notifications switch: on since 2026-12-20 09:30:00 UTC."
    )
    assert caplog.records[-1].getMessage() == "notifications_switch_set"


def test_notifications_status_mentions_its_environment_override(
    store: FakeStore, capsys: pytest.CaptureFixture[str]
) -> None:
    env = {**ENV, "NOTIFICATIONS_PAUSED": "1"}

    assert kill_switch_cli.main(["--notifications", "status"], env) == 0

    out = capsys.readouterr().out
    assert out.startswith("Notifications switch: off")
    assert "NOTIFICATIONS_PAUSED is set" in out


def test_notifications_database_error_points_to_the_notifier(
    store: FakeStore, capsys: pytest.CaptureFixture[str]
) -> None:
    store.error = OperationalError("SELECT", {}, Exception("fake-db-password"))

    assert kill_switch_cli.main(["--notifications", "on"], ENV) == 1

    err = capsys.readouterr().err
    assert "NOTIFICATIONS_PAUSED=1 for the notifier process" in err
    assert "fake-db-password" not in err


def test_images_switch_writes_its_own_setting(
    store: FakeStore,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=kill_switch_cli.__name__):
        assert kill_switch_cli.main(["--images", "on"], ENV) == 0

    assert store.flags == {"lecture_images_paused": True}
    assert capsys.readouterr().out.startswith(
        "Lecture images switch: on since 2026-12-20 09:30:00 UTC."
    )
    assert caplog.records[-1].getMessage() == "lecture_images_switch_set"


def test_skills_switch_writes_its_own_setting(
    store: FakeStore,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.INFO, logger=kill_switch_cli.__name__):
        assert kill_switch_cli.main(["--skills", "on"], ENV) == 0

    assert store.flags == {"study_skills_paused": True}
    assert capsys.readouterr().out.startswith(
        "Study skills switch: on since 2026-12-20 09:30:00 UTC."
    )
    assert caplog.records[-1].getMessage() == "study_skills_switch_set"


@pytest.mark.parametrize("switch", ["--images", "--skills"])
def test_a_database_error_suggests_no_variable_for_a_switch_without_one(
    store: FakeStore, capsys: pytest.CaptureFixture[str], switch: str
) -> None:
    store.error = OperationalError("SELECT", {}, Exception("fake-db-password"))

    assert kill_switch_cli.main([switch, "on"], ENV) == 1

    err = capsys.readouterr().err
    assert "the database can't be read or written" in err
    assert "=1" not in err
    assert "fake-db-password" not in err


def test_only_one_switch_at_a_time(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        kill_switch_cli.main(["--portal", "--notifications", "on"], ENV)
    assert "not allowed with" in capsys.readouterr().err


def test_missing_database_url_is_reported(capsys: pytest.CaptureFixture[str]) -> None:
    assert kill_switch_cli.main(["status"], {}) == 1
    assert "DATABASE_URL" in capsys.readouterr().err


def test_entry_point_dispatches_kill_switch(
    store: FakeStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", ENV["DATABASE_URL"])
    monkeypatch.delenv("CMS_PAUSED", raising=False)

    assert main(["kill-switch", "on"]) == 0

    assert store.writes == [True]
    assert capsys.readouterr().out.startswith("Kill switch: on")


@pytest.mark.parametrize("argv", [["kill-switch"], ["kill-switch", "pause"]])
def test_entry_point_rejects_a_missing_or_unknown_action(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(argv)

    assert exc.value.code == 2
    assert "mcp-giu kill-switch" in capsys.readouterr().err


def test_course_loading_has_its_own_switch(
    store: FakeStore, capsys: pytest.CaptureFixture[str]
) -> None:
    assert kill_switch_cli.main(["on", "--loading"], ENV) == 0

    assert store.flags == {"course_loading_paused": True}
    assert capsys.readouterr().out.startswith("Course loading switch: on")
