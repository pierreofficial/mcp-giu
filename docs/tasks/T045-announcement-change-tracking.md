---
id: T045
title: Announcement change tracking
status: In Review
milestone: M5
related_prds: [P03]
related_decisions: [D10]
depends_on: [T041, T021]
pr: "https://github.com/pierreofficial/mcp-giu/pull/160"
issue: 46
---

# T045: Announcement change tracking

**Related:** [P03](../prd/P03-announcements-notifications.md), [D10](../tdr/D10-on-demand-announcement-tracking.md)  
**Engineering:** [data-model: announcement history](../engineering/data-model.md#announcement-history)  
**Depends on:** [T041](T041-per-user-cache.md), [T021](T021-get-announcements-tool.md)

## What

Each time a student's request fetches a course page, store the announcements version if it changed and record a dated, readable diff; show changes in `get_announcements`.

## Why

The CMS only says "Update: Announcement"; students need to see what changed, for example a quiz moved from Sunday to Tuesday ([D10](../tdr/D10-on-demand-announcement-tracking.md)).

## How

1. Add the migration for `announcement_versions`.
2. Compare the new Markdown with the user's last version; store a new version and diff only when it changed. Keep all versions (plan: "Kept").
3. Show table changes per row, for example `Dr. Ahmed row: Sun 10 → Tue 12` (Q1).
4. No background polling; tracking starts on the student's first fetch.
5. Show "changed since you last looked" in `get_announcements`.

## Acceptance criteria

- [x] An edited announcement fixture shows a readable diff (M5 milestone check). Evidence: `tests/unit/test_announcements_tool.py::test_an_edit_shows_as_a_dated_diff_once` serves the synthetic `announcements/normal` fixture, then `announcements/edited` (quiz moved from Sunday to Tuesday, a TA's day changed, a line added), and checks `get_announcements` shows exactly "Seen 2026-12-02 11:00 UTC:" with `Changed: … Sunday … → … Tuesday …`, `Dr. Example row: Monday → Wednesday` and `Added: The quiz covers lectures 1 to 4.`, before the current announcements, and only once. `test_every_change_since_the_last_look_is_listed_in_order` (two edits fetched by `get_course` are both listed, dated, oldest first) and `test_all_courses_lead_with_a_summary_of_what_changed` cover the other views.
- [x] A changed table cell shows as one line for its row, in the form `Dr. Ahmed row: Sun 10 → Tue 12` (test). Evidence: `tests/unit/test_announcement_diff.py::test_a_changed_table_cell_is_one_line_for_its_row` asserts the diff is exactly `- Dr. Ahmed row: Sun 10 → Tue 12`; the same line is stored on Postgres in `tests/integration/test_announcement_history.py::test_a_baseline_then_only_changes_are_stored`.
- [x] No version is stored when nothing changed (test). Evidence: `tests/integration/test_announcement_history.py::test_a_baseline_then_only_changes_are_stored` (recording the same Markdown again returns False and adds no row) and `tests/unit/test_announcements_tool.py::test_an_edit_shows_as_a_dated_diff_once` (a refetch of the same page keeps two versions).
- [x] A first fetch stores a baseline and shows no diff. Evidence: `tests/unit/test_announcements_tool.py::test_first_look_stores_a_baseline_and_shows_no_diff` (one version with no diff, and "Change tracking starts now" instead of a diff) and `tests/integration/test_announcement_history.py::test_a_baseline_then_only_changes_are_stored` (first row has a null `diff_from_previous`).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How are changes in a table (for example one cell of the TA office-hours table) shown in the diff? ([D10](../tdr/D10-on-demand-announcement-tracking.md#open-points)) | Answered | Per row, for example: `Dr. Ahmed row: Sun 10 → Tue 12`. (2026-12-19) |
