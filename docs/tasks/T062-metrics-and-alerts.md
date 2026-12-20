---
id: T062
title: Metrics, error tracking and alerts
status: Ready
milestone: M7
related_prds: [P01]
related_decisions: [D11]
depends_on: [T061]
pr: ""
issue: 63
---

# T062: Metrics, error tracking and alerts

**Related:** [P01](../prd/P01-product-overview.md), [D11](../tdr/D11-hosting-region-and-provider.md)  
**Engineering:** [operations: monitoring](../engineering/operations.md#monitoring), [operations: parser breakage](../engineering/operations.md#parser-breakage)  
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

- [ ] A forced `layout_changed` fires an alert.
- [ ] A burst of 401s fires an alert.
- [ ] A blocked request (count above zero) fires an alert.
- [ ] No secret appears in metrics or error reports (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which metrics and error-tracking tools are used? | Answered | Structured logs ([T061](T061-structured-logging.md)) plus the hosting platform's built-in alerts. No Sentry, no Prometheus or Grafana. (owner, 2026-12-20) |
| Q2 | Where do alerts go (email, chat, phone)? | Answered | Email, Telegram, SMS or phone, and WhatsApp. (owner, 2026-12-20) |
| Q3 | Which task logs, counts and alerts on a blocked request? [security](../engineering/security.md#request-allow-list) asks for all three, and [T007](T007-cms-request-allow-list.md) only raises the error. | Answered | Split: [T008](T008-cms-ntlm-client.md) logs every blocked request (method and path only) and counts it; T062 adds the alert. (2026-12-19) |
