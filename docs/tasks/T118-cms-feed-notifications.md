---
id: T118
title: CMS new-content and announcement notifications
status: Blocked
milestone: M14
related_prds: [P13, P03]
related_decisions: [D18, D10]
depends_on: [T117]
pr: ""
issue: 274
---

# T118: CMS new-content and announcement notifications

**Related:** [P13](../prd/P13-telegram-notifications.md), [P03](../prd/P03-announcements-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D10](../tdr/D10-on-demand-announcement-tracking.md)  
**Engineering:** [cms-reference: notification feed](../engineering/cms-reference.md#notification-feed-allnotificationaspx)  
**Depends on:** [T117](T117-notifier-service-and-scheduler.md)

## What

Every 15 minutes the notifier reads the student's CMS notification feed and sends one message per new row: new content or a new announcement ([P13](../prd/P13-telegram-notifications.md) R9).

## Why

The feed already lists what the student would see in the CMS; diffing it by notificationId costs one request per check.

## How

1. Fetch `AllNotification.aspx` with the existing parser.
2. New rows are notificationIds above the highest stored in `notify_seen_feed`; the first run stores the baseline only.
3. Message: course code, kind (content or announcement) and title, as in P13 R9. "Update: Announcement" rows go to [T119](T119-announcement-change-notifications.md).
4. Never request the notification detail page or anything that could mark a notification as seen.

## Acceptance criteria

- [ ] A new feed row sends one message; the same row never sends twice; the first run sends nothing (tests).
- [ ] Only the feed page is requested (allow-list test).

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

None.
