---
id: D10
title: On-demand announcement tracking
status: Accepted
date: 2026-12-19
related_prds: [P03, P05]
---

# D10: On-demand announcement tracking

## Context

When an instructor edits a course's announcements block, the CMS notification feed only says "Update: Announcement", with no detail of what changed. Students want to know *what* changed ("quiz moved from Sunday to Tuesday").

To produce a diff, the server needs the previous version. Two ways to get versions:

- **Background polling:** periodically fetch every course page for every student.
- **On demand:** store the version whenever a student's own request fetches the course page.

The vault design ([D04](D04-nt-hash-vault-per-connection-key.md)) means the server **can't log in as a student without that student's token**, which it only sees during a request. Background polling is therefore impossible without weakening the vault. Polling would also multiply traffic toward the CMS from one IP, which is a known risk.

## Decision

**Announcement change tracking is on demand only. There is no background polling.**

1. Each time a student's request fetches a course page (any tool that loads it: `get_course`, `get_announcements`, `overview`, `sync`), the server compares the announcements Markdown with the last version stored for that student and course.
2. If it differs, the server stores the new version and a dated, readable diff.
3. `get_announcements` and `overview` show diffs since the last version the student was shown.
4. Tracking starts the first time the student's request fetches the course. The first response says history starts now.
5. Version history is per user and kept until the user's data is deleted.

The same rule applies to the whole server: **the CMS is contacted only while serving a student's request** (or finishing work that request started, like `sync`).

> **Amended 2026-12-27** ([T163](../tasks/T163-load-course-on-open.md), owner decision): work a request started includes loading the rest of the opened course's files. It uses the session already open for the student, ends 30 seconds after their last call, and never starts without a call ([operations](../engineering/operations.md#course-loading)).

> **Note (2026-12-22, [D18](D18-opt-in-notifications-key-and-background-checks.md), accepted):** D18 adds an exception for students who opt in to Telegram notifications: a `notifier` process checks the CMS and the portal on a schedule for them, and stores announcement versions in the same table. On-demand tracking stays as it is for every student.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: On demand, per user** | Works with the per-connection vault; no extra CMS traffic; simple | Diffs merge all edits since the student last looked; no alerts when the student isn't asking | **Chosen** |
| B: Background polling per student | Fine-grained history; could alert | Needs credentials without the token (breaks D04); much more CMS traffic | Rejected |
| C: Shared per-course history (one student's fetch updates everyone's history) | Finer history for popular courses | Cross-user data flow; a student could learn about changes in courses through other students' fetches; isolation harder to prove | Rejected |

## Consequences

- **Positive:** Keeps the vault strong and CMS traffic low. Per-user history is easy to isolate and delete.
- **Negative / trade-offs:** A diff covers changes since that student's previous fetch, possibly several edits merged into one, and edits that were reverted in between are invisible. No push alerts.
- **Follow-up work:** Version storage and diff in M5; edited-announcement fixture test.

## Evidence

None beyond the CMS behaviour ("Update: Announcement" only) observed on 2026-12-19.

## Open points

- Whether to keep every version or only the last N (default: keep all, per the plan).

Resolved (2026-12-19):
- Table changes are shown per row, for example `Dr. Ahmed row: Sun 10 → Tue 12` ([T045](../tasks/T045-announcement-change-tracking.md)).

## Related

- PRDs: [P03](../prd/P03-announcements-notifications.md), [P05](../prd/P05-search-and-sync.md)
- TDRs: [D04](D04-nt-hash-vault-per-connection-key.md), [D05](D05-postgres-storage-and-search.md)
- Engineering: [data-model](../engineering/data-model.md#announcement-history)
