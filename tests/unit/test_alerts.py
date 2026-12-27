"""Alerts from log events (T062): the rules, their cooldown, and what an alert holds."""

import asyncio
import io
import json
import logging
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
import requests
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, HOME_PATH, FakeCms, Page
from mcp.client import Client
from requests.adapters import BaseAdapter

from giu_cms_mcp.alerts import (
    AUTH_REJECTED_SPIKE,
    AUTH_STOPPED_SPIKE,
    DEFAULT_COOLDOWN_SECONDS,
    SEND_THROTTLED_SPIKE,
    AlertMonitor,
    Spike,
)
from giu_cms_mcp.cms.allow_list import BlockedRequestError
from giu_cms_mcp.cms.client import CmsAuthError, CmsClient
from giu_cms_mcp.cms.nt_hash import nt_hash_from_password
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import Secret, load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.logs import APP_LOGGER, configure_logging
from giu_cms_mcp.parsers.all_courses import ALL_COURSES_PATH
from giu_cms_mcp.portal.allow_list import BlockedPortalRequestError
from giu_cms_mcp.portal.allow_list import check_request as check_portal_request
from giu_cms_mcp.server import GiuServer

pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "cms" / "all_courses"
WRONG_PASSWORD = "Wrong-Passw0rd!"

logger = logging.getLogger(f"{APP_LOGGER}.test")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def log_stream(clock: Clock) -> Iterator[io.StringIO]:
    """Logging as in production, with an alert monitor on the fake clock."""
    root = logging.getLogger()
    app = logging.getLogger(APP_LOGGER)
    saved = (list(root.handlers), root.level, app.level)
    stream = io.StringIO()
    configure_logging(
        "web", stream=stream, level=logging.DEBUG, alerts=AlertMonitor(clock=clock)
    )
    try:
        yield stream
    finally:
        logging.captureWarnings(False)
        for handler in list(root.handlers):
            root.removeHandler(handler)
        for handler in saved[0]:
            root.addHandler(handler)
        root.setLevel(saved[1])
        app.setLevel(saved[2])


def lines(stream: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def alerts(stream: io.StringIO) -> list[dict[str, Any]]:
    return [entry for entry in lines(stream) if entry["event"] == "alert"]


def dev_server(cms: FakeCms, password: str = FAKE_PASSWORD) -> GiuServer:
    settings = load_settings(
        {
            "DATABASE_URL": "postgresql+psycopg://giu:x@localhost:5432/giu",
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": password,
        }
    )

    def pool_factory(source: CredentialSource) -> SessionPool:
        def client(credentials: CmsCredentials) -> CmsClient:
            return CmsClient(credentials.username, credentials.nt_hash, transport=cms)

        return SessionPool(source, client_factory=client)

    return create_dev_server(settings, pool_factory=pool_factory)


def call_tool(server: GiuServer, name: str) -> None:
    async def run() -> None:
        async with Client(server) as client:
            await client.call_tool(name, {})

    asyncio.run(run())


def rejected_login(cms: FakeCms) -> None:
    client = CmsClient.from_password(
        Secret(FAKE_USERNAME), Secret(WRONG_PASSWORD), transport=cms
    )
    with pytest.raises(CmsAuthError):
        client.login()


def test_a_layout_change_in_a_tool_alerts_and_is_counted_as_a_tool_outcome(
    log_stream: io.StringIO, fake_cms: FakeCms
) -> None:
    body = (FIXTURES / "layout_changed.html").read_text(encoding="utf-8")
    fake_cms.pages[ALL_COURSES_PATH] = Page(body=body)

    call_tool(dev_server(fake_cms), "list_courses")

    entries = lines(log_stream)
    events = [entry["event"] for entry in entries]
    changed = entries[events.index("cms_layout_changed")]
    alert = entries[events.index("cms_layout_changed") + 1]
    assert alert["event"] == "alert"
    assert alert["level"] == "critical"
    assert alert["rule"] == "cms_layout_changed"
    assert alert["page"] == changed["page"]
    assert alert["count"] == 1
    [call] = [entry for entry in entries if entry["event"] == "tool_call"]
    assert call["tool"] == "list_courses"
    assert call["outcome"] == "layout_changed"
    assert isinstance(call["duration_ms"], int)


def test_tool_calls_are_logged_with_their_outcome(
    log_stream: io.StringIO, fake_cms: FakeCms
) -> None:
    body = (FIXTURES / "normal.html").read_text(encoding="utf-8")
    fake_cms.pages[ALL_COURSES_PATH] = Page(body=body)
    server = dev_server(fake_cms)

    call_tool(server, "list_courses")
    call_tool(server, "no such tool, from the caller")

    calls = [
        (entry["tool"], entry["outcome"])
        for entry in lines(log_stream)
        if entry["event"] == "tool_call"
    ]
    assert calls == [("list_courses", "ok"), ("unknown", "error")]
    assert "from the caller" not in log_stream.getvalue()


def test_a_crashing_tool_is_logged_with_its_error_type(
    log_stream: io.StringIO, fake_cms: FakeCms
) -> None:
    server = dev_server(fake_cms)

    @server.tool()
    def broken() -> str:
        raise KeyError(FAKE_USERNAME)

    call_tool(server, "broken")

    [call] = [entry for entry in lines(log_stream) if entry["event"] == "tool_call"]
    assert (call["tool"], call["outcome"], call["error_type"]) == (
        "broken",
        "crash",
        "KeyError",
    )
    assert FAKE_USERNAME not in log_stream.getvalue()


def test_a_spike_of_rejected_logins_alerts_once(
    log_stream: io.StringIO, fake_cms: FakeCms
) -> None:
    for _ in range(AUTH_REJECTED_SPIKE.threshold - 1):
        rejected_login(fake_cms)
    assert alerts(log_stream) == []

    rejected_login(fake_cms)
    rejected_login(fake_cms)

    entries = lines(log_stream)
    assert [e["event"] for e in entries].count("cms_auth_rejected") == (
        AUTH_REJECTED_SPIKE.threshold + 1
    )
    [alert] = alerts(log_stream)
    assert alert["rule"] == "cms_auth_rejected_spike"
    assert alert["count"] == AUTH_REJECTED_SPIKE.threshold
    assert alert["threshold"] == AUTH_REJECTED_SPIKE.threshold
    assert alert["window_seconds"] == AUTH_REJECTED_SPIKE.window_seconds
    assert FAKE_USERNAME not in log_stream.getvalue()


def test_a_401_is_logged_with_its_path_only(
    log_stream: io.StringIO, fake_cms: FakeCms
) -> None:
    client = CmsClient.from_password(
        Secret(FAKE_USERNAME), Secret(WRONG_PASSWORD), transport=fake_cms
    )
    with pytest.raises(CmsAuthError):
        client.get(f"{HOME_PATH}?token=fake-query-token")

    [rejected] = [e for e in lines(log_stream) if e["event"] == "cms_auth_rejected"]
    assert rejected["path"] == HOME_PATH
    assert "fake-query-token" not in log_stream.getvalue()


def test_a_spike_counts_only_events_inside_its_window(
    clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    spike = Spike(threshold=3, window_seconds=60.0)
    monitor = AlertMonitor(auth_rejected=spike, clock=clock)
    record = logging.makeLogRecord({"name": "x", "msg": "cms_auth_rejected"})

    with caplog.at_level(logging.DEBUG, logger="giu_cms_mcp.alerts"):
        monitor.observe(record)
        monitor.observe(record)
        clock.now += 61
        monitor.observe(record)
        monitor.observe(record)
        assert caplog.records == []
        monitor.observe(record)

    assert [r.__dict__["count"] for r in caplog.records] == [3]


def test_server_errors_and_failed_requests_make_an_errors_spike(
    log_stream: io.StringIO,
) -> None:
    for _ in range(5):
        logger.info("cms_request", extra={"status": 503})
        logger.info("cms_request", extra={"status": 404})
    client = CmsClient.from_password(
        Secret(FAKE_USERNAME), Secret(FAKE_PASSWORD), transport=Unreachable()
    )
    for _ in range(5):
        with pytest.raises(requests.ConnectionError):
            client.get("/")

    failed = [e for e in lines(log_stream) if e["event"] == "cms_request_failed"]
    assert len(failed) == 5
    assert (failed[0]["path"], failed[0]["error_type"]) == ("/", "ConnectionError")
    [alert] = alerts(log_stream)
    assert (alert["rule"], alert["count"]) == ("cms_errors_spike", 10)


def test_a_blocked_request_alerts_with_the_blocked_total(
    log_stream: io.StringIO, fake_cms: FakeCms
) -> None:
    client = CmsClient.from_password(
        Secret(FAKE_USERNAME), Secret(FAKE_PASSWORD), transport=fake_cms
    )
    with pytest.raises(BlockedRequestError):
        client.get("/signalr/negotiate?access_token=fake-query-token")

    [alert] = alerts(log_stream)
    assert alert["rule"] == "cms_request_blocked"
    assert alert["path"] == "/signalr/negotiate"
    assert alert["blocked_total"] >= 1
    assert "fake-query-token" not in log_stream.getvalue()


def test_a_blocked_portal_request_alerts_with_its_own_rule(
    log_stream: io.StringIO,
) -> None:
    with pytest.raises(BlockedPortalRequestError):
        check_portal_request(
            "GET",
            "https://portal.giu-uni.de/GIUb/EXTStudent/BusReservation.aspx"
            "?token=fake-query-token",
        )

    [alert] = alerts(log_stream)
    assert alert["rule"] == "portal_request_blocked"
    assert (alert["method"], alert["path"]) == (
        "GET",
        "/GIUb/EXTStudent/BusReservation.aspx",
    )
    assert alert["blocked_total"] >= 1
    assert "fake-query-token" not in log_stream.getvalue()


def test_each_page_alerts_at_most_once_per_cooldown(
    log_stream: io.StringIO, clock: Clock
) -> None:
    logger.error("cms_layout_changed", extra={"page": "home"})
    logger.error("cms_layout_changed", extra={"page": "home"})
    logger.error("cms_layout_changed", extra={"page": "course"})
    clock.now += DEFAULT_COOLDOWN_SECONDS - 1
    logger.error("cms_layout_changed", extra={"page": "home"})
    clock.now += 1
    logger.error("cms_layout_changed", extra={"page": "home"})
    logger.warning("kill_switch_on", extra={"source": "cli"})

    assert [(a["rule"], a.get("page"), a["count"]) for a in alerts(log_stream)] == [
        ("cms_layout_changed", "home", 1),
        ("cms_layout_changed", "course", 1),
        ("cms_layout_changed", "home", 3),
        ("kill_switch_on", None, 1),
    ]


def test_the_portal_switch_alerts_like_the_kill_switch(
    log_stream: io.StringIO,
) -> None:
    logger.warning("portal_switch_on", extra={"source": "database"})
    logger.info("portal_switch_off", extra={"source": "database"})

    [alert] = alerts(log_stream)
    assert alert["rule"] == "portal_switch_on"
    assert alert["source"] == "database"


def test_notifier_events_that_alert_at_once(
    log_stream: io.StringIO,
) -> None:
    logger.error("notify_webhook_set")
    logger.error("notify_poll_conflict")
    logger.error("notify_unwrap_failed", extra={"reason": "refused"})
    logger.error("notify_unwrap_failed", extra={"reason": "refused"})
    logger.warning("notify_unwrap_failed", extra={"reason": "unavailable"})
    logger.warning("notify_poll_failed", extra={"error": "TelegramUnavailable"})

    assert [(a["rule"], a.get("reason"), a["count"]) for a in alerts(log_stream)] == [
        ("notify_webhook_set", None, 1),
        ("notify_poll_conflict", None, 1),
        ("notify_unwrap_failed", "refused", 1),
        ("notify_unwrap_failed", "unavailable", 1),
    ]


@pytest.mark.parametrize(
    ("event", "rule", "spike"),
    [
        ("notify_auth_stopped", "notify_auth_stopped_spike", AUTH_STOPPED_SPIKE),
        ("notify_send_throttled", "notify_send_throttled_spike", SEND_THROTTLED_SPIKE),
    ],
)
def test_notifier_spikes_alert_once_within_their_window(
    log_stream: io.StringIO, clock: Clock, event: str, rule: str, spike: Spike
) -> None:
    logger.warning(event)
    clock.now += spike.window_seconds
    for _ in range(spike.threshold - 1):
        logger.warning(event)
    assert alerts(log_stream) == []
    for _ in range(spike.threshold):
        logger.warning(event)

    [alert] = alerts(log_stream)
    assert (alert["rule"], alert["count"]) == (rule, spike.threshold)
    assert alert["window_seconds"] == spike.window_seconds


def test_an_alert_copies_only_its_own_fields(log_stream: io.StringIO) -> None:
    password = Secret(FAKE_PASSWORD)
    logger.error(
        "cms_request_blocked",
        extra={
            "method": "GET",
            "path": "/x",
            "blocked_total": 1,
            "username": FAKE_USERNAME,
            "password": FAKE_PASSWORD,
            "hash": nt_hash_from_password(password).get_secret_value(),
        },
    )

    [alert] = alerts(log_stream)
    assert set(alert) == {
        "ts",
        "level",
        "process",
        "logger",
        "event",
        "rule",
        "count",
        "method",
        "path",
        "blocked_total",
    }


class Unreachable(BaseAdapter):
    """A transport whose every request fails to connect."""

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: None | float | tuple[float, float] | tuple[float, None] = None,
        verify: bool | str = True,
        cert: None | bytes | str | tuple[bytes | str, bytes | str] = None,
        proxies: Mapping[str, str] | None = None,
    ) -> requests.Response:
        raise requests.ConnectionError(f"cannot reach {request.url}")

    def close(self) -> None:
        pass
