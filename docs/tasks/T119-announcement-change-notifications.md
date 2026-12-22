---
id: T119
title: Announcement change notifications
status: Blocked
milestone: M14
related_prds: [P13, P03]
related_decisions: [D18, D10]
depends_on: [T118]
pr: ""
issue: 275
---

# T119: Announcement change notifications

**Related:** [P13](../prd/P13-telegram-notifications.md), [P03](../prd/P03-announcements-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), [D10](../tdr/D10-on-demand-announcement-tracking.md)  
**Engineering:** [data-model: announcement_versions](../engineering/data-model.md#announcement_versions)  
**Depends on:** [T118](T118-cms-feed-notifications.md)

## What

When the feed shows "Update: Announcement" for a course, the notifier fetches that course page once, diffs its announcements with the last stored version, and sends what changed ([P13](../prd/P13-telegram-notifications.md) R10).

## Why

"Something changed" is not useful on its own; the student needs to know what changed (owner, 2026-12-22).

## How

1. Fetch only that course's page, with the existing course-page parser.
2. Compare with the student's latest `announcement_versions` row using the existing diff (`announcement_diff.py`), and store the new version, so `get_announcements` shows the same change later.
3. Message: the course code and a short excerpt of the change from the diff's lines, cut at about 300 characters, then "Ask your AI app for the full announcement." (Q1). With no stored version, "announcement changed" only.
4. One course page per update row, and none when the feed shows no update.

## Acceptance criteria

- [ ] An edited announcement sends one message with the change, never longer than the excerpt limit (tests on the existing diff fixtures).
- [ ] A version stored by the notifier is shown by `get_announcements` as a change (test).

## Blockers

Blocked until the owner accepts [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) after the security review ([T111](T111-d18-security-review.md)).

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Telegram text: a short excerpt of what changed (about 300 characters, proposed) or only "announcement changed" | Answered | Owner, 2026-12-22: a short, bounded excerpt of what changed, for example "Quiz moved from Sunday to Tuesday" ([P13](../prd/P13-telegram-notifications.md#decisions-2026-12-22) R10). |
