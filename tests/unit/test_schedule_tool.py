"""`get_my_schedule` (T090) on the fake portal, with synthetic timetables."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fake_cms import FAKE_PASSWORD, FAKE_USERNAME, FakeCms, Page
from fake_portal import SCHEDULE_PATH, FakePortal
from tool_harness import MemoryCache, call, text

from giu_cms_mcp.cms.client import CmsClient
from giu_cms_mcp.cms.kill_switch import KillSwitch
from giu_cms_mcp.cms.session_pool import CmsCredentials, CredentialSource, SessionPool
from giu_cms_mcp.config import load_settings
from giu_cms_mcp.dev import create_dev_server
from giu_cms_mcp.parsers.errors import LayoutChanged
from giu_cms_mcp.parsers.portal_schedule import ScheduledClass, parse_schedule
from giu_cms_mcp.portal.client import PortalClient
from giu_cms_mcp.portal.kill_switch import PortalKillSwitch
from giu_cms_mcp.server import GiuServer
from giu_cms_mcp.tools import schedule
from giu_cms_mcp.user_context import CacheStore

# The fake transport has no TLS socket, so requests-ntlm can't add channel bindings.
pytestmark = pytest.mark.filterwarnings(
    "ignore::requests_ntlm.requests_ntlm.NoCertificateRetrievedWarning"
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "portal" / "schedule"
TABLE_HEADER = (
    "| Period | Time | Course | Room | Group | Type |\n|---|---|---|---|---|---|\n"
)
MONDAY = (
    "## Monday\n\n"
    + TABLE_HEADER
    + "| 2 | 10:00-11:30 | MATH 000 Fake Mathematics | B0.002 | 9FAKE-M P002 | Lab |"
)
# Monday 22:30 UTC is already Tuesday 00:30 in Cairo (UTC+2 in December).
MONDAY_NIGHT_UTC = datetime(2026, 12, 21, 22, 30, tzinfo=UTC)


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.html").read_text(encoding="utf-8")


def serve(fake_portal: FakePortal, name: str) -> None:
    fake_portal.pages[SCHEDULE_PATH] = Page(body=fixture(name))


def server(fake_portal: FakePortal, cache: CacheStore | None = None) -> GiuServer:
    settings = load_settings(
        {
            "DATABASE_URL": "postgresql+psycopg://giu:giu@localhost:5432/giu",
            "GIU_USERNAME": FAKE_USERNAME,
            "GIU_PASSWORD": FAKE_PASSWORD,
        }
    )

    def portal(credentials: CmsCredentials) -> PortalClient:
        return PortalClient(
            credentials.username,
            credentials.nt_hash,
            transport=fake_portal,
            kill_switch=KillSwitch(),
            portal_kill_switch=PortalKillSwitch(),
        )

    def cms(credentials: CmsCredentials) -> CmsClient:
        return CmsClient(
            credentials.username, credentials.nt_hash, transport=FakeCms(b"")
        )

    def pool_factory(source: CredentialSource) -> SessionPool:
        return SessionPool(source, client_factory=cms, portal_client_factory=portal)

    return create_dev_server(settings, pool_factory=pool_factory, cache=cache)


def schedule_requests(fake_portal: FakePortal) -> int:
    return fake_portal.paths().count(SCHEDULE_PATH)


@pytest.fixture
def monday_night(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(schedule, "_now", lambda: MONDAY_NIGHT_UTC)


def test_the_week_lists_every_class_by_day_without_free_periods(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal, "week")

    result = call(server(fake_portal), "get_my_schedule")

    assert not result.is_error
    assert text(result) == (
        "## Your weekly timetable\n\n"
        "### Saturday\n\n"
        + TABLE_HEADER
        + "| 1 | 8:15-9:45 | CSEN 000 Fake Programming | H0.001 | 9FAKE T001 "
        "| Lecture |\n"
        "| 3 | 11:45-13:15 | CSEN 000 Fake Programming | C0.101 | 9FAKE T001 "
        "| Tutorial |\n\n"
        "### Sunday\n\n_No classes._\n\n"
        "### Monday\n\n"
        + TABLE_HEADER
        + "| 2 | 10:00-11:30 | MATH 000 Fake Mathematics | B0.002 | 9FAKE-M P002 "
        "| Lab |\n\n"
        "### Tuesday\n\n"
        + TABLE_HEADER
        + "| 7 | 19:15-20:45 | DMET 000 Fake Media & Design | D0.003 | 9FAKE T001 "
        "| Lecture |\n\n"
        "### Wednesday\n\n_No classes._\n\n"
        "### Thursday\n\n"
        + TABLE_HEADER
        + "| 4 | 13:45-15:15 | ENGL 000 Fake English \\| Writing | A0.004 "
        "| 9FAKE T001 | Tutorial |"
    )
    assert schedule_requests(fake_portal) == 1


@pytest.mark.usefixtures("monday_night")
def test_today_and_tomorrow_are_read_in_cairo_time(fake_portal: FakePortal) -> None:
    serve(fake_portal, "week")
    giu = server(fake_portal)

    today = text(call(giu, "get_my_schedule", day="today"))
    tomorrow = text(call(giu, "get_my_schedule", day="Tomorrow"))

    assert today == (
        "## Today, Tuesday\n\n"
        + TABLE_HEADER
        + "| 7 | 19:15-20:45 | DMET 000 Fake Media & Design | D0.003 | 9FAKE T001 "
        "| Lecture |"
    )
    assert tomorrow == "No classes tomorrow (Wednesday)."


def test_friday_has_no_classes_and_asks_the_portal_nothing(
    fake_portal: FakePortal, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve(fake_portal, "week")
    # Thursday evening in Cairo.
    monkeypatch.setattr(
        schedule, "_now", lambda: datetime(2026, 12, 24, 18, 0, tzinfo=UTC)
    )
    giu = server(fake_portal)

    assert text(call(giu, "get_my_schedule", day="Friday")) == ("No classes on Friday.")
    assert text(call(giu, "get_my_schedule", day="tomorrow")) == (
        "No classes tomorrow (Friday)."
    )
    assert text(call(giu, "get_my_schedule", day="الجمعة")) == "No classes on Friday."
    assert fake_portal.paths() == []


@pytest.mark.parametrize("day", ["Monday", "monday", " MONDAY ", "الاثنين", "الإثنين"])
def test_a_weekday_in_english_or_arabic_returns_that_day(
    fake_portal: FakePortal, day: str
) -> None:
    serve(fake_portal, "week")

    assert text(call(server(fake_portal), "get_my_schedule", day=day)) == MONDAY


def test_a_day_with_no_classes_says_so_in_one_line(fake_portal: FakePortal) -> None:
    serve(fake_portal, "week")

    result = call(server(fake_portal), "get_my_schedule", day="الأحد")

    assert text(result) == "No classes on Sunday."


def test_an_unknown_day_is_not_found_without_a_portal_request(
    fake_portal: FakePortal,
) -> None:
    result = call(server(fake_portal), "get_my_schedule", day="next week")

    assert result.is_error
    assert "**Error `not_found`:** That isn't a day this tool knows." in text(result)
    assert fake_portal.paths() == []


@pytest.mark.parametrize("day", [None, "Saturday"])
def test_an_empty_grid_says_the_timetable_is_empty(
    fake_portal: FakePortal, day: str | None
) -> None:
    serve(fake_portal, "empty")
    arguments = {} if day is None else {"day": day}

    result = call(server(fake_portal), "get_my_schedule", **arguments)

    assert not result.is_error
    assert text(result) == (
        "Your timetable is empty: the portal shows no classes this semester."
    )


def test_a_changed_layout_is_layout_changed_and_not_cached(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal, "changed")
    giu = server(fake_portal, cache=MemoryCache())

    first = call(giu, "get_my_schedule")
    second = call(giu, "get_my_schedule")

    for result in (first, second):
        assert result.is_error
        assert "**Error `layout_changed`:** The portal page changed" in text(result)
    assert schedule_requests(fake_portal) == 2


def test_the_cache_serves_a_second_call_and_refresh_reads_again(
    fake_portal: FakePortal,
) -> None:
    serve(fake_portal, "week")
    cache = MemoryCache()
    giu = server(fake_portal, cache=cache)

    fresh = text(call(giu, "get_my_schedule", day="Monday"))
    cache.advance(timedelta(hours=2))
    cached = text(call(giu, "get_my_schedule", day="Saturday"))
    assert schedule_requests(fake_portal) == 1

    refreshed = text(call(giu, "get_my_schedule", day="Monday", refresh=True))
    cache.advance(schedule.SCHEDULE_TTL)
    expired = text(call(giu, "get_my_schedule", day="Monday"))

    assert fresh == MONDAY
    assert cached.startswith("## Saturday\n")
    assert cached.endswith("\n\n_Cached 2 h ago. Use refresh: true for a fresh copy._")
    assert refreshed == MONDAY
    assert expired == MONDAY
    assert schedule_requests(fake_portal) == 3


def test_the_parser_reads_a_header_without_times_and_one_line_groups() -> None:
    html = (
        fixture("week")
        .replace('<div><font size="2">8:15-9:45</font></div>', "")
        .replace("9FAKE-M P002\n                    Lab", "9FAKE-M P002 Lab")
    )

    days = {day.day: day for day in parse_schedule(html).days}

    assert days["Monday"].classes == (
        ScheduledClass(
            2,
            "10:00-11:30",
            "MATH 000 Fake Mathematics",
            "B0.002",
            "9FAKE-M P002",
            "Lab",
        ),
    )
    assert days["Saturday"].classes[0].time is None
    assert list(days) == [
        "Saturday",
        "Sunday",
        "Monday",
        "Tuesday",
        "Wednesday",
        "Thursday",
    ]


def test_a_period_with_two_classes_lists_both() -> None:
    lab = (
        '<td><font size="2">MATH 000 Fake Mathematics</font></td>'
        '<td><font size="2">B0.002</font></td><td><font size="2">9FAKE-M P002\n'
        "                    Lab</font></td>\n\t</tr>\n</table>"
    )
    html = fixture("week").replace(
        lab,
        lab + '<table border="0"><tr><td><font size="2">PHYS 000 Fake Physics</font>'
        '</td><td><font size="2">B0.005</font></td><td><font size="2">9FAKE-P P003'
        "<br>Lab</font></td></tr></table>",
    )

    days = {day.day: day for day in parse_schedule(html).days}

    assert [(c.period, c.course, c.group, c.type) for c in days["Monday"].classes] == [
        (2, "MATH 000 Fake Mathematics", "9FAKE-M P002", "Lab"),
        (2, "PHYS 000 Fake Physics", "9FAKE-P P003", "Lab"),
    ]


def test_a_day_table_without_any_times_has_no_time_column(
    fake_portal: FakePortal,
) -> None:
    html = fixture("week")
    for time in ("8:15-9:45", "10:00-11:30", "11:45-13:15"):
        html = html.replace(f'<div><font size="2">{time}</font></div>', "")
    fake_portal.pages[SCHEDULE_PATH] = Page(body=html)

    result = call(server(fake_portal), "get_my_schedule", day="Monday")

    assert text(result) == (
        "## Monday\n\n"
        "| Period | Course | Room | Group | Type |\n|---|---|---|---|---|\n"
        "| 2 | MATH 000 Fake Mathematics | B0.002 | 9FAKE-M P002 | Lab |"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {'id="Table1"': 'id="Grid"'},  # no timetable
        {"First Period": "First Slot"},  # the header no longer names periods
        {'<font size="2">Monday': '<font size="2">Someday'},  # not a weekday
        {'<td><font size="2">B0.002</font></td>': ""},  # a class row of two cells
        {"_rw": "_row", "_altR": "_alt"},  # no day rows
    ],
)
def test_the_parser_raises_layout_changed_on_another_structure(
    changes: dict[str, str],
) -> None:
    html = fixture("week")
    for old, new in changes.items():
        assert old in html
        html = html.replace(old, new)

    with pytest.raises(LayoutChanged):
        parse_schedule(html)


def test_the_unnamed_friday_row_with_a_class_is_layout_changed() -> None:
    html = fixture("week").replace(
        '<tr id="ContentPlaceHolder1_altR7">\n<td><strong><font size="2"></font>'
        "</strong></td>\n"
        '<td colspan="8" align="center"><b><font size="2"></font></b></td>',
        '<tr id="ContentPlaceHolder1_altR7">\n<td><strong><font size="2"></font>'
        "</strong></td>\n"
        '<td colspan="8" align="center"><b><font size="2">CSEN 000</font></b></td>',
    )
    assert "CSEN 000</font></b>" in html

    with pytest.raises(LayoutChanged):
        parse_schedule(html)
