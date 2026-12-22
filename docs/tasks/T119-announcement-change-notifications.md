---
id: T119
title: Announcement change notifications
status: In Review
milestone: M14
related_prds: [P13, P03]
related_decisions: [D18, D10]
depends_on: [T118]
pr: "https://github.com/pierreofficial/mcp-giu/pull/302"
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

- [x] An edited announcement sends one message with the change, never longer than the excerpt limit (tests on the existing diff fixtures): `tests/unit/test_notifier_announcement_changes.py` (`test_an_edit_reads_as_a_short_plain_excerpt`, `test_a_long_change_is_cut_at_about_300_characters`, `test_with_no_known_change_only_the_course_is_named`, `test_each_course_with_edits_is_one_item_with_its_newest_row`), `tests/integration/test_notifier_rounds.py` (`test_an_edited_announcement_is_sent_once_with_what_changed`, `test_an_edit_with_no_earlier_version_names_only_the_course`, `test_a_failed_announcement_send_is_retried_with_its_change`, `test_a_course_page_that_fails_leaves_the_edit_for_the_next_check`).
- [x] A version stored by the notifier is shown by `get_announcements` as a change (test): `tests/integration/test_notifier_rounds.py` (`test_an_edited_announcement_is_sent_once_with_what_changed`, through `AnnouncementHistory.take_changes`, which `get_announcements` uses).

### How it was built

- The check is `AnnouncementChangesCheck` in `src/giu_cms_mcp/notify/announcement_changes.py`, registered for `announcement_changes` in `notify/service.py` (every 15 minutes). It reads the feed through `cms_feed.read_feed`, which keeps the parsed feed for the round's client, so a round checking new content too requests `AllNotification.aspx` once. It returns one item per course and season with "Update: Announcement" rows; the item's `seen` is the newest such row's notificationId (and time), so each new edit is news once per course, an edit already in the feed at the first check is the silent baseline, and a row leaving the feed's window is not news.
- Only for news is the course page read: a small, additive hook in the T117 framework (`notify/checks.py` `Details`, `notify/round.py` `_detailed`). After the check's result is stored, a check with `details` gets the news about to be queued (not news already waiting to send) and returns the final messages. A failure there is the check's failure (nothing is sent and no fingerprint is written), so the next check finds the edit again. With no update row, no course page is requested; with news, one per course.
- `details` reads `CourseViewStn.aspx` (no redirects followed) with the existing parser and stores the announcements block with `AnnouncementHistory.record`, the same store and diff (`announcement_diff.py`) the tools use, so `get_announcements` later shows the change as not yet seen. The message is the `announcement_changed` template, `✏️ {course}: announcement changed`, then an excerpt of the diff and "Ask your AI app for the full announcement." (Q1). The excerpt (`messages.announcement_excerpt`) is the diff's lines as plain text (no list markers, link targets, emphasis or escapes), cut to 300 characters with "…".
- With no earlier version (the first time the course is seen), the message is "announcement changed" only. When the page's block is already stored (the student read it through their AI app first, or the last send failed and this is the retry), the latest stored diff is used if it was stored at or after the update row's time (CMS time, Africa/Cairo); otherwise no excerpt. `AnnouncementHistory.latest` reads the latest version without marking it shown. A course page the CMS no longer shows keeps the "announcement changed" message.
- The notifier stores the same Markdown as the tools without loading them (the MCP server stays out of its process, T117's isolation test): `history_markdown` moved from `tools/courses.py` to `parsers/announcements.py`, and the Markdown helpers that parser uses (`Markdown`, `escape_markdown`, `code`, `heading`) moved from `tools/output.py`, which re-exports them, to `giu_cms_mcp/markdown.py`.
- No migration: `announcement_versions` came with [T045](T045-announcement-change-tracking.md) (migration `0012`), and [T113](T113-notifications-data-model.md) already lets the notifier's role read and write it.

## Blockers

None. [T118](T118-cms-feed-notifications.md) is merged.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Telegram text: a short excerpt of what changed (about 300 characters, proposed) or only "announcement changed" | Answered | Owner, 2026-12-22: a short, bounded excerpt of what changed, for example "Quiz moved from Sunday to Tuesday" ([P13](../prd/P13-telegram-notifications.md#decisions-2026-12-22) R10). |
