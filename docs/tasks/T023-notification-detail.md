---
id: T023
title: get_notification tool
status: Ready
milestone: M2
related_prds: [P03]
related_decisions: [D01]
depends_on: [T014, T015]
pr: ""
issue: 24
---

# T023: get_notification tool

**Related:** [P03](../prd/P03-announcements-notifications.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: notification detail notificationstnaspxid](../engineering/cms-reference.md#notification-detail-notificationstnaspxid)  
**Depends on:** [T014](T014-error-page-detection.md), [T015](T015-tool-output-helpers.md)

## What

Parse `NotificationStn.aspx?id=` and add `get_notification(id)` returning title, summary and details.

## Why

Feed rows are short; the detail holds the full message ([P03](../prd/P03-announcements-notifications.md)).

## How

1. Write the parser with the add-cms-parser skill.
2. Fetching the detail page must not mark anything seen: only the allow-listed GET is made.
3. Add the tool with the add-mcp-tool skill.

## Acceptance criteria

- [ ] The detail parses from fixtures.
- [ ] An unknown ID returns `not_found`.
- [ ] Only one allow-listed GET is made (test).

## Blockers

None.

## Open questions

None.
