---
id: T048
title: overview tool
status: Blocked
milestone: M5
related_prds: [P03]
related_decisions: [D10]
depends_on: [T045, T046, T047]
pr: ""
---

# T048: overview tool

**Related:** [P03](../prd/P03-announcements-notifications.md), [D10](../tdr/D10-on-demand-announcement-tracking.md)  
**Engineering:** [design-system: mcp tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T045](T045-announcement-change-tracking.md), [T046](T046-notification-linking.md), [T047](T047-unseen-content-parser.md)

## What

Add `overview(days?)` (default 7): linked notifications, unseen content, announcement changes with diffs, and upcoming deadlines mentioned in announcements.

## Why

This is the "what's new this week?" answer in one call ([P03](../prd/P03-announcements-notifications.md)).

## How

1. Combine the outputs of [T046](T046-notification-linking.md), [T047](T047-unseen-content-parser.md) and [T045](T045-announcement-change-tracking.md) for the period.
2. Produce the deadlines part as decided in Q1.
3. Use the add-mcp-tool skill.

## Acceptance criteria

- [ ] Each of the four parts appears with fixtures (test).
- [ ] `days` limits the period (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How are "upcoming deadlines mentioned in announcements" produced: a server-side date heuristic, or the relevant announcement text for the AI to read? ([P03](../prd/P03-announcements-notifications.md#open-questions)) | Open | |
