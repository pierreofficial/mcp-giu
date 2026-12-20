---
id: T062
title: Metrics, error tracking and alerts
status: Done
milestone: M7
related_prds: [P01]
related_decisions: [D11]
depends_on: [T061]
pr: "https://github.com/pierreofficial/mcp-giu/pull/152"
issue: 63
---

# T062: Metrics, error tracking and alerts

**Related:** [P01](../prd/P01-product-overview.md), [D11](../tdr/D11-hosting-region-and-provider.md)  
**Engineering:** [operations: monitoring](../engineering/operations.md#monitoring), [operations: alerts](../engineering/operations.md#alerts), [operations: parser breakage](../engineering/operations.md#parser-breakage)  
**Depends on:** [T061](T061-structured-logging.md)

## What

Add request metrics, error tracking, and alerts when CMS errors or 401s spike, when a parser reports `layout_changed`, and when a blocked request is attempted (the blocked-request count from [T008](T008-cms-ntlm-client.md) is above zero).

## Why

Parser breakage and CMS problems must be noticed, not silent ([operations](../engineering/operations.md#monitoring)).

## How

1. Use structured logs ([T061](T061-structured-logging.md)) plus the hosting platform's built-in alerts ([D11](../tdr/D11-hosting-region-and-provider.md)) for metrics, error tracking and alerts (Q1). No Sentry, Prometheus or Grafana.
2. Send alerts by email, Telegram, SMS or phone, and WhatsApp (Q2).
3. Metrics and error reports must follow the logging rules (no secrets, no CMS content).
4. Alert when the blocked-request count from [T008](T008-cms-ntlm-client.md) is above zero, as decided in Q3. A blocked request is always a bug ([security](../engineering/security.md#request-allow-list)).

## Acceptance criteria

- [x] A forced `layout_changed` fires an alert. Evidence: `tests/unit/test_alerts.py::test_a_layout_change_in_a_tool_alerts_and_is_counted_as_a_tool_outcome` calls `list_courses` through the MCP client on a page without the expected elements; an `alert` line with rule `cms_layout_changed` and the page type follows the `cms_layout_changed` event, and `tool_call` logs the outcome `layout_changed`. `test_each_page_alerts_at_most_once_per_cooldown` covers the per-page cooldown.
- [x] A burst of 401s fires an alert. Evidence: `test_a_spike_of_rejected_logins_alerts_once` sends wrong-password logins through the NTLM client to the fake CMS: no alert after 9 rejected logins, one `cms_auth_rejected_spike` alert at the 10th (10 within 5 minutes), and no second one at the 11th. `test_a_spike_counts_only_events_inside_its_window` checks the window, and `test_server_errors_and_failed_requests_make_an_errors_spike` the CMS errors spike (503s and unreachable CMS).
- [x] A blocked request (count above zero) fires an alert. Evidence: `test_a_blocked_request_alerts_with_the_blocked_total` sends a request outside the allow-list (with a query token); the alert carries the method, the path without the query and `blocked_total`, and the token appears nowhere in the logs.
- [x] No secret appears in metrics or error reports (test). Evidence: `tests/unit/test_logs.py::test_a_full_fake_session_logs_no_secret_or_content` now also expects `tool_call` and `alert` lines in the scanned session and finds no username, password, hash, token, cookie or query. `test_an_alert_copies_only_its_own_fields`, `test_a_crashing_tool_is_logged_with_its_error_type`, `test_a_401_is_logged_with_its_path_only` and `test_tool_calls_are_logged_with_their_outcome` (a caller-chosen tool name is logged as `unknown`) cover the new fields.

Wiring the four channels to the platform's alert is done at deploy time with [T064](T064-staging-deployment.md) ([operations: alerts](../engineering/operations.md#wiring-the-channels-at-deploy-time)).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which metrics and error-tracking tools are used? | Answered | Structured logs ([T061](T061-structured-logging.md)) plus the hosting platform's built-in alerts. No Sentry, no Prometheus or Grafana. (owner, 2026-12-20) |
| Q2 | Where do alerts go (email, chat, phone)? | Answered | Email, Telegram, SMS or phone, and WhatsApp. (owner, 2026-12-20) |
| Q3 | Which task logs, counts and alerts on a blocked request? [security](../engineering/security.md#request-allow-list) asks for all three, and [T007](T007-cms-request-allow-list.md) only raises the error. | Answered | Split: [T008](T008-cms-ntlm-client.md) logs every blocked request (method and path only) and counts it; T062 adds the alert. (2026-12-19) |
