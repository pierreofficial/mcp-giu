---
id: T045
title: Announcement change tracking
status: In Progress
milestone: M5
related_prds: [P03]
related_decisions: [D10]
depends_on: [T041, T021]
pr: ""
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

- [ ] An edited announcement fixture shows a readable diff (M5 milestone check).
- [ ] A changed table cell shows as one line for its row, in the form `Dr. Ahmed row: Sun 10 → Tue 12` (test).
- [ ] No version is stored when nothing changed (test).
- [ ] A first fetch stores a baseline and shows no diff.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How are changes in a table (for example one cell of the TA office-hours table) shown in the diff? ([D10](../tdr/D10-on-demand-announcement-tracking.md#open-points)) | Answered | Per row, for example: `Dr. Ahmed row: Sun 10 → Tue 12`. (2026-12-19) |
