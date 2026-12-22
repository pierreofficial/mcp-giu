---
id: T127
title: Per-session attendance notifications (phase 2)
status: Blocked
milestone: M14
related_prds: [P13, P11]
related_decisions: [D18, D16]
depends_on: [T120]
pr: ""
issue: 283
---

# T127: Per-session attendance notifications (phase 2)

**Related:** [P13](../prd/P13-telegram-notifications.md), [P11](../prd/P11-student-portal.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D16](../tdr/D16-portal-access.md)  
**Engineering:** [cms-reference: read-only postbacks](../engineering/cms-reference.md#student-portal-read-only-postbacks)  
**Depends on:** [T120](T120-attendance-and-exam-seat-notifications.md)

## What

Tell a student when a session is recorded as absent ("CSEN 401 lab, Mon 12 Jan: marked absent"), using the per-session attendance page of [T098](T098-get-attendance-detail.md).

## Why

Phase 2 of [P13](../prd/P13-telegram-notifications.md) (owner, 2026-12-22): warnings come only after several absences, and a per-session notice lets the student catch a wrong record early.

## How

1. Not planned yet. It starts after phase 1 runs in production and its request use is measured, because it adds one postback per course per check.

## Acceptance criteria

- [ ] Defined when the task is planned.

## Blockers

Phase 2: waits for phase 1 in production and the owner's go-ahead. Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Cadence and capacity: one postback per course per check; how often, and within which budget | Open |  |
