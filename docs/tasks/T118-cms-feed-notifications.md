---
id: T118
title: CMS new-content and announcement notifications
status: In Review
milestone: M14
related_prds: [P13, P03]
related_decisions: [D18, D10]
depends_on: [T117]
pr: "https://github.com/pierreofficial/mcp-giu/pull/299"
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

- [x] A new feed row sends one message; the same row never sends twice; the first run sends nothing (tests): `tests/integration/test_notifier_rounds.py` (`test_a_new_feed_row_is_sent_once_and_the_first_check_sends_nothing`, `test_old_feed_rows_and_announcement_updates_are_not_news`, `test_a_feed_row_whose_send_failed_is_sent_by_the_next_check`, `test_many_new_feed_rows_send_one_summary`), `tests/unit/test_notifier_cms_feed.py` (`test_content_and_week_rows_read_as_in_p13`, `test_a_new_announcement_reads_with_its_title`, `test_odd_rows_still_read`, `test_announcement_updates_are_left_to_t119`).
- [x] Only the feed page is requested (allow-list test): `tests/unit/test_notifier_cms_feed.py` (`test_a_check_reads_only_the_feed_page`), `tests/integration/test_notifier_rounds.py` (`test_a_new_feed_row_is_sent_once_and_the_first_check_sends_nothing`).

### How it was built

- The check is `CmsFeedCheck` in `src/giu_cms_mcp/notify/cms_feed.py`, registered for `cms_content` in `notify/service.py`. It requests only `AllNotification.aspx` (no redirects followed) through the notifier's allow-list, which refuses the detail page, and reads it with the existing parser. Each row is one item keyed by its notificationId; the message is the `cms_feed_row` template (`📢 {course}: {kind}: {item}`), and more than five in one check become the usual summary.
- Kinds: Content reads "new content", Announcement "new announcement", and a Week row (the CMS's "a new week was added") reads "new week" with its date. Any other type reads "new" and the type (e.g. "new quiz"). "Update: Announcement" rows (an announcement type whose title starts with "Update:" or whose details say it "was updated") are dropped here and left to [T119](T119-announcement-change-notifications.md).
- The watermark is a small addition to the T117 framework (`notify/checks.py`): an item may carry a `feed_id`. The baseline stores the highest one in `notify_seen_feed` and sends nothing; after that, a row at or below the stored ID is never news, so an old row sliding back into the feed's window stays quiet. Each check moves the stored ID up past the rows whose message was sent and drops their fingerprints (which kept them from being sent twice until then), but never past a row still to send, so a failed send is found again by the next check. Because the check runs before the round's sends, the ID catches up one check after a send. `notify_seen_feed` has one row per student, so only this category may use `feed_id`.
- No migration: `notify_seen_feed` came with [T113](T113-notifications-data-model.md).

## Blockers

None. [T117](T117-notifier-service-and-scheduler.md) is merged.

## Open questions

None.
