---
id: T023
title: get_notification tool
status: Done
milestone: M2
related_prds: [P03]
related_decisions: [D01]
depends_on: [T014, T015]
pr: "https://github.com/pierreofficial/mcp-giu/pull/127"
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

- [x] The detail parses from fixtures: `tests/unit/parsers/test_notification.py` (normal, empty, edge, error page, layout changed, and 9 structure changes that must raise `LayoutChanged`), from synthetic fixtures in `tests/fixtures/cms/notification/`.
- [x] An unknown ID returns `not_found`: the CMS answers an unknown ID with its generic error page (checked live), which T014's detection turns into `NotFound`; `test_unknown_id_is_not_found`. An ID below 1 is `not_found` with no request.
- [x] Only one allow-listed GET is made (test): `test_shows_the_notification_with_one_allow_listed_get` checks the single page request is `GET /apps/student/NotificationStn.aspx?id=50123`, that every request is a GET, and that it passes `check_request` (the fixture also checks every request at teardown). The path was already allowed by `GET /apps/student/*.aspx` with a query; no allow-list change.

## Notes

- Live check (2026-12-20, read-only, counts only): 2 logins, 6 page GETs (2 feed, 3 details, 1 unknown ID). The detail page has no redirect and no seen calls; findings are in [cms-reference](../engineering/cms-reference.md#notification-detail-notificationstnaspxid).
- The Summary is the notification's type and the page has no date, course or poster, so the tool shows the title, summary, flag and details only.
- If the page's hidden ID doesn't match the requested ID, the tool reports `layout_changed` rather than showing another notification.
- The 24-hour cache in P03 R12 comes with T041, like the feed's cache (T022).

## Blockers

None.

## Open questions

None.
