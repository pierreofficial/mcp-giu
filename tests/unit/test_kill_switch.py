import asyncio
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_HTML, HOME_PATH, FakeCms, Page
from mcp.client import Client
from mcp.types import CallToolResult, TextContent

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import (
    CmsPausedError,
    KillSwitch,
    configure_kill_switch,
    current_kill_switch,
)
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import Secret, load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.server import GiuServer

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

LOGGER = "giu_cms_mcp.cms.kill_switch"
HTML = {"Content-Type": "text/html; charset=utf-8"}
COURSES_FIXTURE = (
    Path(__file__).parents[1] / "fixtures" / "cms" / "all_courses" / "normal.html"
)


class Flag:
    """A stand-in for the database setting: counts reads, can fail."""

    def __init__(self, value: bool = False) -> None:
        self.value = value
        self.reads = 0
        self.error: Exception | None = None

    def __call__(self) -> bool:
        self.reads += 1
        if self.error is not None:
            raise self.error
        return self.value


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def restore_kill_switch() -> Iterator[None]:
    previous = current_kill_switch()
    yield
    configure_kill_switch(previous)


def events(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == LOGGER]


def make_client(fake_cms: FakeCms, kill_switch: KillSwitch | None = None) -> CmsClient:
    return CmsClient.from_password(
        Secret(FAKE_USERNAME),
        Secret(FAKE_PASSWORD),
        transport=fake_cms,
        kill_switch=kill_switch,
    )


# The switch itself.


def test_off_by_default_with_no_source() -> None:
    switch = KillSwitch()

    assert not switch.paused()
    switch.check("GET", "/")


def test_database_flag_turns_it_on_and_off_and_logs_each_change(
    caplog: pytest.LogCaptureFixture,
) -> None:
    flag, clock = Flag(), Clock()
    switch = KillSwitch(flag, clock=clock)

    with caplog.at_level(logging.INFO, logger=LOGGER):
        assert not switch.paused()
        flag.value = True
        clock.now += 1
        assert switch.paused()
        clock.now += 1
        assert switch.paused()
        flag.value = False
        clock.now += 1
        assert not switch.paused()

    assert events(caplog) == ["kill_switch_on", "kill_switch_off"]
    on, off = (r for r in caplog.records if r.name == LOGGER)
    assert on.levelno == logging.WARNING
    assert on.__dict__["source"] == "database"
    assert off.levelno == logging.INFO


def test_database_flag_is_cached_for_max_age() -> None:
    flag, clock = Flag(), Clock()
    switch = KillSwitch(flag, max_age=1.0, clock=clock)

    for _ in range(5):
        switch.paused()
    assert flag.reads == 1

    flag.value = True
    clock.now = 0.5
    assert not switch.paused()
    clock.now = 1.0
    assert switch.paused()
    assert flag.reads == 2


def test_environment_override_holds_it_on_without_reading_the_database(
    caplog: pytest.LogCaptureFixture,
) -> None:
    flag = Flag(value=False)
    switch = KillSwitch(flag, forced=True)

    with caplog.at_level(logging.INFO, logger=LOGGER):
        assert switch.paused()
        assert switch.paused()
        configure_kill_switch(switch)

    assert flag.reads == 0
    assert switch.forced
    assert events(caplog) == ["kill_switch_on"]
    assert caplog.records[-1].__dict__["source"] == "environment"


def test_database_failure_keeps_the_last_value_and_retries_later(
    caplog: pytest.LogCaptureFixture,
) -> None:
    flag, clock = Flag(value=True), Clock()
    switch = KillSwitch(flag, max_age=1.0, retry_after_failure=10.0, clock=clock)
    assert switch.paused()
    caplog.clear()

    flag.error = RuntimeError("database down")
    with caplog.at_level(logging.INFO, logger=LOGGER):
        clock.now = 1.0
        assert switch.paused()
        clock.now = 5.0
        assert switch.paused()
        assert flag.reads == 2
        flag.error = None
        flag.value = False
        clock.now = 11.0
        assert not switch.paused()

    assert events(caplog) == [
        "kill_switch_read_failed",
        "kill_switch_read_recovered",
        "kill_switch_off",
    ]


def test_database_failure_before_any_read_leaves_it_off() -> None:
    flag = Flag()
    flag.error = RuntimeError("database down")

    assert not KillSwitch(flag).paused()


def test_check_logs_the_refused_request_and_raises(
    caplog: pytest.LogCaptureFixture,
) -> None:
    switch = KillSwitch(forced=True)

    with (
        caplog.at_level(logging.INFO, logger=LOGGER),
        pytest.raises(CmsPausedError) as exc,
    ):
        switch.check("GET", "/apps/student/HomePageStn.aspx")

    assert exc.value.code == "cms_paused"
    record = caplog.records[-1]
    assert record.getMessage() == "cms_request_paused"
    assert record.__dict__["method"] == "GET"
    assert record.__dict__["path"] == "/apps/student/HomePageStn.aspx"


def test_from_settings_uses_the_environment_override() -> None:
    settings = load_settings(
        {
            "DATABASE_URL": "postgresql://giu:giu@localhost:5432/giu",
            "CMS_PAUSED": "1",
        }
    )

    assert KillSwitch.from_settings(settings).paused()


# The CMS client: nothing leaves while the switch is on.


def test_paused_client_sends_nothing_not_even_a_login(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms, KillSwitch(forced=True))

    with pytest.raises(CmsPausedError):
        client.login()
    with pytest.raises(CmsPausedError):
        client.get(HOME_PATH)

    assert fake_cms.requests == []
    assert not client.invalid


def test_turning_it_off_resumes_the_same_client_without_a_restart(
    fake_cms: FakeCms,
) -> None:
    flag = Flag(value=True)
    client = make_client(fake_cms, KillSwitch(flag, max_age=0))

    with pytest.raises(CmsPausedError):
        client.get("/")
    assert fake_cms.requests == []

    flag.value = False
    response = client.get("/")

    assert response.text == HOME_HTML
    assert fake_cms.authenticated


def test_pausing_stops_a_logged_in_client(fake_cms: FakeCms) -> None:
    flag = Flag(value=False)
    client = make_client(fake_cms, KillSwitch(flag, max_age=0))
    client.login()
    sent = len(fake_cms.requests)

    flag.value = True
    with pytest.raises(CmsPausedError):
        client.get(HOME_PATH)

    assert len(fake_cms.requests) == sent


def test_client_uses_the_process_switch_by_default(fake_cms: FakeCms) -> None:
    client = make_client(fake_cms)
    configure_kill_switch(KillSwitch(forced=True))

    with pytest.raises(CmsPausedError):
        client.login()

    assert fake_cms.requests == []


# Tools: the student sees `cms_paused`.


def dev_server(fake_cms: FakeCms) -> GiuServer:
    settings = load_settings(
        {
            "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": FAKE_PASSWORD,
        }
    )

    def pool_factory(source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(
                credentials.username, credentials.nt_hash, transport=fake_cms
            )

        return SessionPool(source, client_factory=client)

    return create_dev_server(settings, pool_factory=pool_factory)


def call(server: GiuServer, **arguments: Any) -> CallToolResult:
    async def run() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool("list_courses", arguments)

    return asyncio.run(run())


def text(result: CallToolResult) -> str:
    return "\n".join(c.text for c in result.content if isinstance(c, TextContent))


def test_tool_returns_cms_paused_then_works_once_resumed(fake_cms: FakeCms) -> None:
    fake_cms.pages[ALL_COURSES_PATH] = Page(
        body=COURSES_FIXTURE.read_text(encoding="utf-8"), headers=HTML
    )
    flag = Flag(value=True)
    configure_kill_switch(KillSwitch(flag, max_age=0))
    server = dev_server(fake_cms)

    paused = call(server)

    assert paused.is_error
    assert "**Error `cms_paused`:**" in text(paused)
    assert fake_cms.requests == []

    flag.value = False
    resumed = call(server)

    assert not resumed.is_error
    assert "CSEN 401" in text(resumed)
    assert fake_cms.authenticated
