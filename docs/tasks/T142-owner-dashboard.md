---
id: T142
title: Owner dashboard on Azure
status: In Review
milestone: M8
related_prds: [P01, P08]
related_decisions: [D11, D15]
depends_on: [T062]
pr: "https://github.com/pierreofficial/mcp-giu/pull/344"
issue: 343
---

# T142: Owner dashboard on Azure

**Related:** [P01](../prd/P01-product-overview.md), [P08](../prd/P08-privacy-and-trust.md), [D11](../tdr/D11-hosting-region-and-provider.md), [D15](../tdr/D15-azure-container-apps-hosting.md)  
**Engineering:** [operations: owner dashboard](../engineering/operations.md#owner-dashboard), [security: logging rules](../engineering/security.md#logging-rules)  
**Depends on:** [T062](T062-metrics-and-alerts.md)

## What

One page in the Azure Portal where the owner sees how the service is doing: students connected and active, Telegram, tool use and speed, errors, sign-ins, notifications, the health of each part, and alerts. Totals only.

## Why

The owner asked on 2026-12-23 for a dashboard to manage the project: who is connected, who is using the server now, and the logs. Until now each number needed a log query, and no log line said how many students there are. "Who" stays a number: students are promised that the logs never name them ([P08](../prd/P08-privacy-and-trust.md)).

## How

1. **Totals** ([`store/usage.py`](../../src/giu_cms_mcp/store/usage.py)): one SQL statement counts students and connections. The worker logs them as `usage_snapshot` when it starts and every 10 minutes ([`worker/loop.py`](../../src/giu_cms_mcp/worker/loop.py), `UsageSnapshot`), about 144 short lines a day. A failure logs only the exception type and waits for the next turn. The app's database role can already read these tables, so no privilege changes.
2. **"Active" is `connections.last_used_at`**, not `users.last_seen_at`, which only a sign-in updates. It is written when the saved login is opened, at most once an hour, so answers from saved data aren't seen. The dashboard says so.
3. **Dashboard** ([`infra/modules/dashboard.bicep`](../../infra/modules/dashboard.bicep), queries in `infra/modules/dashboard/`): a shared Azure Monitor Workbook on the existing workspace, with Azure's free metrics for the servers and the database. It takes the latest count, or the highest in each step of a chart, so several workers or a restart never add up.
4. **Health without new checks:** the worker's line also shows that the worker runs and reaches Postgres; the bot already logs a line every minute; Azure already checks `/healthz`.
5. **The Infra what-if shows it:** `main.bicep` builds the resource IDs from names, because what-if skips a module that needs another module's outputs.

No migration, setting, alert rule or paid resource.

## Acceptance criteria

- [x] The dashboard is created by Bicep on the existing workspace, with no new alert rule, service or cost: `az bicep build` and `bicep lint` pass, and the workbook content evaluated with `bicep snapshot` is valid JSON.
- [x] It shows students connected and active (24 hours, 7 days) with a trend, AI app connections, and Telegram linked and on: `test_students_are_counted_once_and_by_their_latest_use`, `test_disconnected_refused_and_expired_connections_are_not_connected`, `test_notifications_are_counted_by_link_and_state`.
- [x] It shows tool calls over time, the most used tools with p50 and p95, how calls ended, crashes, sign-ins, and notifications by kind: each query ran read-only against the production logs on 2026-12-23.
- [x] It shows whether web, worker, bot and database work, and the latest alerts: `test_status_is_ok_while_every_part_reports`, `test_status_shows_a_silent_worker_and_bot_and_a_failing_web_server`, `test_status_blames_the_database_not_the_worker_when_counting_fails`.
- [x] No log line or panel holds anything that identifies a student: `test_queries_read_only_fields_that_identify_nobody`, `test_snapshot_line_has_totals_only`.
- [x] A failed count doesn't disturb the worker, and several workers or a restart don't inflate a number: `test_a_failed_snapshot_does_not_stop_the_worker`, `test_student_tiles_show_the_newest_count_not_a_sum`, `test_trend_does_not_add_up_several_workers`.

## Notes

- Rollout: Deploy first (the worker starts to log the totals), then Infra with `apply`. The other order works too; the student numbers and the worker and database status say "No data" until the deploy.
- The look of the page in the portal can be checked only after the first apply.

## Blockers

None.

## Open questions

None.
