"""Dry runs of the notifier's alert queries (T126, infra/modules/notifier-alerts/*.kql)
against sample log lines, on the Kusto emulator named by KUSTO_EMULATOR_URL.

Skipped without it. To run them:

    docker run -d --name kusto -e ACCEPT_EULA=Y -m 4G -p 18080:8080 \
        mcr.microsoft.com/azuredataexplorer/kustainer-linux:latest
    KUSTO_EMULATOR_URL=http://localhost:18080 uv run pytest \
        tests/integration/test_notifier_alert_queries.py

Each test puts sample rows in place of `ContainerAppConsoleLogs_CL` and
`AzureDiagnostics` (`let` tables) and runs the query file as the alert rule does,
with its placeholders replaced. A rule fires when its query returns a row. The
console lines are made by the app's own `JsonFormatter`, so they match production.
"""

import json
import logging
import os
import urllib.request
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from giu_cms_mcp.logs import JsonFormatter

QUERIES = Path(__file__).parents[2] / "infra" / "modules" / "notifier-alerts"
NOTIFIER_APP = "unimcp-notifier"
NOTIFIER_PRINCIPAL = "11111111-2222-3333-4444-555555555555"
OTHER_PRINCIPAL = "99999999-8888-7777-6666-555555555555"
KEY_URI = "https://kv-unimcp-prod-x.vault.azure.net/keys/notifier-vault-key/abc123"
OTHER_KEY_URI = "https://kv-unimcp-prod-x.vault.azure.net/keys/other-key/def456"

pytestmark = pytest.mark.skipif(
    not os.environ.get("KUSTO_EMULATOR_URL"), reason="KUSTO_EMULATOR_URL is not set"
)

Row = tuple[timedelta, str, str]
"""(age, container app, console line)."""


def line(event: str, level: int = logging.INFO, **fields: Any) -> str:
    record = logging.LogRecord("giu", level, __file__, 1, event, None, None)
    record.__dict__.update(fields)
    return JsonFormatter("notifier").format(record)


def _at(age: timedelta) -> str:
    return f"datetime({(datetime.now(UTC) - age).strftime('%Y-%m-%dT%H:%M:%S')})"


def _string(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def console(rows: Iterable[Row]) -> str:
    values = ", ".join(
        f"{_at(age)}, {_string(app)}, {_string(text)}" for age, app, text in rows
    )
    return (
        "let ContainerAppConsoleLogs_CL = datatable(TimeGenerated: datetime,"
        f" ContainerAppName_s: string, Log_s: string) [{values}];\n"
    )


def audit(rows: Iterable[Mapping[str, Any]], *, oid_column: str) -> str:
    values = ", ".join(
        ", ".join(
            [
                _at(row.get("age", timedelta(minutes=1))),
                "'MICROSOFT.KEYVAULT'",
                "'AuditEvent'",
                _string(row.get("operation", "KeyUnwrap")),
                _string(row.get("key", KEY_URI)),
                _string(row.get("key", KEY_URI) + "/unwrapkey?api-version=7.4"),
                f"guid({row.get('caller', NOTIFIER_PRINCIPAL)})",
                f"real({row.get('status', 200)})",
                _string("OK" if row.get("status", 200) == 200 else "Forbidden"),
                "'10.0.0.4'",
            ]
        )
        for row in rows
    )
    return (
        "let AzureDiagnostics = datatable(TimeGenerated: datetime,"
        " ResourceProvider: string, Category: string, OperationName: string,"
        f" id_s: string, requestUri_s: string, {oid_column}: guid,"
        " httpStatusCode_d: real, ResultSignature: string, CallerIPAddress: string)"
        f" [{values}];\n"
    )


def run(
    query_file: str,
    logs: Iterable[Row] = (),
    unwraps: Iterable[Mapping[str, Any]] = (),
    *,
    oid_column: str = "identity_claim_oid_g",
) -> list[dict[str, Any]]:
    """The rows the alert rule's query returns: the rule fires on one or more."""
    query = (
        (QUERIES / query_file)
        .read_text(encoding="utf-8")
        .replace("{notifier_app}", NOTIFIER_APP)
        .replace("{notifier_principal}", NOTIFIER_PRINCIPAL)
    )
    script = console(logs) + audit(unwraps, oid_column=oid_column) + query
    request = urllib.request.Request(
        os.environ["KUSTO_EMULATOR_URL"].rstrip("/") + "/v1/rest/query",
        data=json.dumps({"db": "NetDefaultDB", "csl": script}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        table = json.load(response)["Tables"][0]
    columns = [column["ColumnName"] for column in table["Columns"]]
    return [dict(zip(columns, row, strict=True)) for row in table["Rows"]]


def minutes(*ages: float) -> list[timedelta]:
    return [timedelta(minutes=age) for age in ages]


def budget_lines(
    upstream: str, slots: int, *, busy: int = 0, skip: range = range(0)
) -> list[Row]:
    """One `notify_budget` line a minute for the last hour, as the notifier logs."""
    return [
        (
            timedelta(minutes=age + 0.5),
            NOTIFIER_APP,
            line(
                "notify_budget",
                upstream=upstream,
                slots=0 if age in skip else slots,
                waited=0,
                busy=0 if age in skip else busy,
                background_rps=2.5,
                window_seconds=60.0,
            ),
        )
        for age in range(60)
    ]


# Notifier down: no notify_budget line for 10 minutes


def test_notifier_down_is_quiet_while_the_heartbeat_arrives() -> None:
    logs = [
        (age, NOTIFIER_APP, line("notify_budget", upstream="cms", slots=0))
        for age in minutes(1, 2, 3)
    ]
    assert run("notifier-down.kql", logs) == []


@pytest.mark.parametrize(
    "logs",
    [
        [],
        [(timedelta(minutes=15), NOTIFIER_APP, line("notify_budget", slots=0))],
        [(timedelta(minutes=1), "unimcp-web", line("notify_budget", slots=0))],
        [(timedelta(minutes=1), NOTIFIER_APP, line("notify_round", ran=True))],
    ],
    ids=["no-lines", "only-old-lines", "other-app", "other-event"],
)
def test_notifier_down_fires_without_a_recent_heartbeat(logs: list[Row]) -> None:
    assert run("notifier-down.kql", logs) == [{"lines": 0}]


# Capacity: the background budget at its cap for an hour


def test_budget_at_cap_fires_for_the_upstream_full_all_hour() -> None:
    # 2.5 a second for 60 seconds allows 150; 140 is above 90% of that.
    logs = budget_lines("cms", 140) + budget_lines("portal", 10)
    [row] = run("budget-at-cap.kql", logs)
    assert row["upstream"] == "cms"
    assert row["at_cap"] == row["bins"] >= 11


def test_budget_at_cap_counts_requests_that_gave_up() -> None:
    assert len(run("budget-at-cap.kql", budget_lines("portal", 5, busy=1))) == 1


def test_budget_at_cap_is_quiet_after_5_minutes_below_the_cap() -> None:
    logs = budget_lines("cms", 140, skip=range(20, 25))
    assert run("budget-at-cap.kql", logs) == []


def test_budget_at_cap_is_quiet_without_an_hour_of_lines() -> None:
    logs = budget_lines("cms", 140)[:30]
    assert run("budget-at-cap.kql", logs) == []


# Unwraps by another identity, refused or failed


def test_unwraps_by_the_notifier_raise_nothing() -> None:
    unwraps = [
        {},
        {"operation": "KeyDecrypt"},
        {"caller": OTHER_PRINCIPAL, "key": OTHER_KEY_URI},
    ]
    assert run("unwrap-by-other.kql", unwraps=unwraps) == []


@pytest.mark.parametrize(
    "oid_column",
    [
        "identity_claim_oid_g",
        "identity_claim_http_schemas_microsoft_com_identity_claims_objectidentifier_g",
    ],
)
def test_an_unwrap_by_another_identity_fires(oid_column: str) -> None:
    unwraps = [{}, {"caller": OTHER_PRINCIPAL, "status": 403}]
    [row] = run("unwrap-by-other.kql", unwraps=unwraps, oid_column=oid_column)
    assert row["caller"] == OTHER_PRINCIPAL
    assert row["status"] == 403
    assert row["ResultSignature"] == "Forbidden"


def test_a_refused_unwrap_by_the_notifier_fires() -> None:
    [row] = run("unwrap-by-other.kql", unwraps=[{"status": 429}])
    assert row["caller"] == NOTIFIER_PRINCIPAL


def test_unwraps_before_the_window_are_left_to_their_own_check() -> None:
    unwraps = [{"caller": OTHER_PRINCIPAL, "age": timedelta(minutes=30)}]
    assert run("unwrap-by-other.kql", unwraps=unwraps) == []


# Unwraps above what the notifier's rounds explain


def expected_logs(rounds: int, rewrapped: int, failed: int) -> list[Row]:
    logs = [
        (timedelta(minutes=50 - i % 50), NOTIFIER_APP, line("notify_round", ran=True))
        for i in range(rounds)
    ]
    logs.append(
        (
            timedelta(minutes=40),
            NOTIFIER_APP,
            line(
                "notify_rewrap_done", rewrapped=rewrapped, failed=failed, version="v2"
            ),
        )
    )
    # Lines that explain no unwrap.
    logs.append((timedelta(minutes=5), NOTIFIER_APP, line("notify_round_failed")))
    logs.append((timedelta(minutes=5), "unimcp-web", line("notify_round", ran=True)))
    return logs


def test_unwraps_the_rounds_explain_raise_nothing() -> None:
    # 10 rounds and 6 re-wrapped or failed copies: 16 expected, firing above 39.2.
    unwraps: list[dict[str, Any]] = [{}] * 39 + [{"age": timedelta(hours=2)}] * 50
    assert run("unwraps-above-expected.kql", expected_logs(10, 5, 1), unwraps) == []


def test_unwraps_above_the_expected_rate_fire() -> None:
    [row] = run("unwraps-above-expected.kql", expected_logs(10, 5, 1), [{}] * 40)
    assert (row["unwraps"], row["expected"]) == (40, 16)


def test_unwraps_with_no_rounds_fire_above_the_slack() -> None:
    assert run("unwraps-above-expected.kql", [], [{}] * 20) == []
    [row] = run("unwraps-above-expected.kql", [], [{}] * 21)
    assert (row["unwraps"], row["expected"]) == (21, 0)
