"""Runs the owner dashboard's queries (T142, infra/modules/dashboard/*.kql) against
sample log lines on the Kusto emulator, as test_notifier_alert_queries.py does for the
alert rules (how to start it is there). Skipped without KUSTO_EMULATOR_URL, except the
check that no query reads a field that could identify a student. That one skips only in
the Docker image, which has no infra/; the CI tests job runs it on the checkout.
"""

import json
import logging
import os
import re
import urllib.request
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from giu_cms_mcp.logs import JsonFormatter

INFRA = Path(__file__).parents[2] / "infra"
QUERIES = INFRA / "modules" / "dashboard"

needs_kusto = pytest.mark.skipif(
    not os.environ.get("KUSTO_EMULATOR_URL"), reason="KUSTO_EMULATOR_URL is not set"
)

SAFE_FIELDS = {
    *("event", "level", "process", "rule", "kind", "tool", "outcome", "duration_ms"),
    *("error_type", "category", "result"),
    *("students_connected", "students_active_24h", "students_active_7d"),
    *("students_sign_in_needed", "connections_active", "telegram_linked"),
    *("notifications_on", "notifications_stopped"),
}
"""Log fields that hold a total or a fixed word, never who. Think of
docs/engineering/security.md ("Logging rules") before adding one."""

Row = tuple[float, str, str]
"""(age in minutes, process, console line)."""


def line(age: float, process: str, event: str, **fields: Any) -> Row:
    record = logging.LogRecord("giu", logging.INFO, __file__, 1, event, None, None)
    record.__dict__.update(fields)
    return age, process, JsonFormatter(process).format(record)


def snapshot(age: float, connected: int) -> Row:
    return line(
        age,
        "worker",
        "usage_snapshot",
        students_connected=connected,
        students_active_24h=2,
        students_active_7d=3,
        students_sign_in_needed=0,
        connections_active=connected + 1,
        telegram_linked=2,
        notifications_on=1,
        notifications_stopped=0,
    )


def _at(age: float) -> str:
    moment = datetime.now(UTC) - timedelta(minutes=age)
    return f"datetime({moment.strftime('%Y-%m-%dT%H:%M:%S')})"


def run(
    name: str, logs: Iterable[Row], failed_checks: Iterable[float] = ()
) -> list[dict[str, Any]]:
    console = ", ".join(f"{_at(age)}, {json.dumps(text)}" for age, _, text in logs)
    system = ", ".join(
        f"{_at(age)}, 'unimcp-web', 'ProbeFailed'" for age in failed_checks
    )
    query = (
        (QUERIES / f"{name}.kql")
        .read_text(encoding="utf-8")
        .replace("{web_app}", "unimcp-web")
        .replace("{TimeRange:grain}", "1d")
    )
    script = (
        "let ContainerAppConsoleLogs_CL = datatable(TimeGenerated: datetime,"
        f" Log_s: string) [{console}];\n"
        "let ContainerAppSystemLogs_CL = datatable(TimeGenerated: datetime,"
        f" ContainerAppName_s: string, Reason_s: string) [{system}];\n" + query
    )
    request = urllib.request.Request(
        os.environ["KUSTO_EMULATOR_URL"].rstrip("/") + "/v1/rest/query",
        data=json.dumps({"db": "NetDefaultDB", "csl": script}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        table = json.load(response)["Tables"][0]
    columns = [column["ColumnName"] for column in table["Columns"]]
    return [dict(zip(columns, row, strict=True)) for row in table["Rows"]]


def statuses(logs: Iterable[Row], failed_checks: Iterable[float] = ()) -> list[str]:
    """Web, worker, bot, database."""
    return [row["Status"] for row in run("status", logs, failed_checks)]


@pytest.mark.skipif(not INFRA.exists(), reason="infra/ is not in the Docker image")
def test_queries_read_only_fields_that_identify_nobody() -> None:
    files = sorted(QUERIES.glob("*.kql"))
    assert files
    for file in files:
        code = re.sub(r"(?m)^\s*//.*$", "", file.read_text(encoding="utf-8"))
        fields = set(re.findall(r"""\bentry(?:\.|\[")(\w+)""", code))
        assert fields <= SAFE_FIELDS, f"{file.name}: {fields - SAFE_FIELDS}"
        # The whole line is only for filtering, parsing and picking the newest one.
        shown = code.replace("parse_json(Log_s)", "").replace("isnotempty(Log_s)", "")
        shown = shown.replace("arg_max(TimeGenerated, Log_s)", "")
        assert not re.search(r"\bLog_s\b(?! has)", shown), file.name


@needs_kusto
def test_student_tiles_show_the_newest_count_not_a_sum() -> None:
    rows = run("students-now", [snapshot(21, 9), snapshot(11, 4), snapshot(1, 5)])
    values = {row["Title"]: row["Value"] for row in rows}
    assert values["Students connected"] == 5
    assert values["AI app connections"] == 6
    assert len(rows) == 8


@needs_kusto
def test_student_tiles_are_empty_when_the_last_count_is_old() -> None:
    assert run("students-now", [snapshot(90, 5)]) == []


@needs_kusto
def test_trend_does_not_add_up_several_workers() -> None:
    now = datetime.now(UTC)
    if now.hour == 0 and now.minute < 3:
        pytest.skip("the two lines would fall on different days")
    rows = run("students-trend", [snapshot(2, 5), snapshot(1, 5)])
    assert [row["Connected"] for row in rows] == [5]


@needs_kusto
def test_status_is_ok_while_every_part_reports() -> None:
    logs = [snapshot(5, 1), line(1, "notifier", "notify_budget")]
    assert statuses(logs, failed_checks=[1, 1]) == ["OK", "OK", "OK", "OK"]


@needs_kusto
def test_status_shows_a_silent_worker_and_bot_and_a_failing_web_server() -> None:
    logs = [snapshot(45, 1), line(20, "notifier", "notify_budget")]
    assert statuses(logs, failed_checks=[1, 2, 3]) == [
        "Problem",
        "Problem",
        "Problem",
        "No data",
    ]


@needs_kusto
def test_status_blames_the_database_not_the_worker_when_counting_fails() -> None:
    logs = [
        snapshot(15, 1),
        line(5, "worker", "usage_snapshot_failed", error="OperationalError"),
        line(1, "notifier", "notify_budget"),
    ]
    assert statuses(logs) == ["OK", "OK", "OK", "Problem"]


@needs_kusto
def test_a_cancelled_call_is_a_call_but_not_an_error() -> None:
    logs = [
        line(1, "web", "tool_call", tool="search", outcome=outcome, duration_ms=1000)
        for outcome in ("ok", "cancelled", "rate_limited")
    ]
    [tool] = run("tools", logs)
    assert (tool["Calls"], tool["Not completed"], tool["Crashed"]) == (3, 1, 0)
    days = run("tool-calls", logs)
    totals = {
        name: sum(day[name] for day in days)
        for name in ("Worked", "Not completed", "Cancelled", "Crashed")
    }
    assert totals == {"Worked": 1, "Not completed": 1, "Cancelled": 1, "Crashed": 0}


@needs_kusto
def test_last_24_hours_leaves_out_bot_replies_and_older_lines() -> None:
    logs = [
        line(1, "web", "tool_call", tool="search", outcome="ok"),
        line(2, "web", "tool_call", tool="search", outcome="crash"),
        line(3, "web", "tool_call", tool="search", outcome="cms_unavailable"),
        line(3, "web", "tool_call", tool="search", outcome="cancelled"),
        line(60 * 25, "web", "tool_call", tool="search", outcome="crash"),
        line(4, "notifier", "notify_sent", category="command"),
        line(5, "notifier", "notify_sent", category="midterms"),
    ]
    values = {row["Title"]: row["Value"] for row in run("last-24-hours", logs)}
    assert values == {
        "Tool calls": 4,
        "Not completed": 1,
        "Crashes": 1,
        "Sign-ins": 0,
        "Notifications sent": 1,
        "Alerts": 0,
    }
