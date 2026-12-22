---
id: P08
title: Privacy and trust
status: Approved
last_updated: 2026-12-21
related_tdrs: [D04, D06, D08, D09, D11, D17]
---

# P08: Privacy and trust

## Problem

Students are asked to give a third-party server their university password. The server then reads their courses, files and group chats, which include other students' names. Students need to understand what is stored, where, for how long, who can see it, and what the risks are, in plain language, before they connect. The server must also handle personal data in line with Egypt's Personal Data Protection Law (Law No. 151 of 2020) and, because it is hosted in Europe, the GDPR.

## Users

All students, before connecting and any time after. Also anyone reviewing the project before the repository is made public.

## User stories

1. As a student, before typing my password, I read a short explanation on the login page: the server stores an encrypted form of my password (not the password itself), what that means, and how to delete it.
2. As a student, I open the privacy page and see a table of what is stored, for how long, and why.
3. As a student, I learn that whatever CMS content I ask about, including group-chat messages with other students' names, goes to my AI provider (for example Anthropic for Claude), under that provider's terms.
4. As a student, I disconnect and the server deletes my stored hash for that connection. I know how to have all my data deleted.
5. As a student, I know this is not an official university service and that the university has not approved it.

## Requirements

### What is stored

| # | Data | Scope | Retention |
|---|---|---|---|
| D1 | CMS username: stored only as a keyed hash. The plain username, needed for NTLM, is only inside the encrypted vault entry (D2) | Per user | Until the user's data is deleted |
| D2 | NT hash of the password (with the username), **encrypted** with a per-connection key that is **not stored on the server** | Per connection | Until disconnect, or 90 days unused |
| D3 | OAuth client registrations and token records (no plain tokens) | Per connection | Until revoked or expired |
| D4 | Cached CMS pages: course list, course pages, notifications, unseen list, group chat | Per user | TTLs in [D05](../tdr/D05-postgres-storage-and-search.md) (5 min to 7 days) |
| D5 | Announcement version history | Per user | Kept until the user's data is deleted |
| D6 | Original file downloads, extracted file text, OCR and page images | **Shared** by file URL | Permanent. Each original is kept once (not per user) so pages can be rendered on demand ([D12](../tdr/D12-keep-originals-render-on-demand.md)) |
| D7 | Record of which files each user may access | Per user | Doesn't expire; refreshed on each course page fetch; deleted with the user's data |
| D8 | Failed-login counters | Per username and per IP | Short-lived (hours) |
| D9 | Logs and metrics | Service | Never contain passwords, hashes, tokens or message contents |
| D10 | Sync position, saved when a `sync` stops because the CMS session expired ([P05](P05-search-and-sync.md) R11) | Per user | Until the user's data is deleted (a finished sync keeps its row, marked `done`) |
| D11 | Student archive (M9): files the owner imports from their own folder, with their text and page images ([P09](P09-student-archive.md)). Shared, the owner consents to sharing. The owner removes personal data (names, IDs, grades) before import; the importer doesn't scan file contents ([T077](../tasks/T077-archive-import.md)) | Shared | Until removed from the folder and re-imported, which deletes its entry, text, images and original ([T075](../tasks/T075-archive-storage.md)) |
| D12 | Grades (M11): parsed student portal grade pages, such as the midterm results ([P11](P11-student-portal.md)). Read and cached **only with grade access**, which is on when the student signs in with the "Let my assistant read my grades" box ticked. The box is ticked when the sign-in page opens and the student can untick it (opt-out, [T109](../tasks/T109-tool-annotations-grades-default.md)); the latest sign-in decides, for every connection, and no tool can change it ([T093](../tasks/T093-get-midterm-results.md)). Stored as `users.grade_access_at` and `grades:` cache entries | Per user | 30 minutes, never shared. Signing in again without the box deletes the cached grades at once |
| D13 | Telegram link (M14, planned, [P13](P13-telegram-notifications.md)): the Telegram chat ID and when it was linked; pending link codes, stored only as a hash | Per user | Until unlinked or the user's data is deleted; link codes 30 minutes |
| D14 | Notification settings (M14, planned): categories on or off, quiet hours, state (on, stopped after a 401) | Per user | Until the user's data is deleted |
| D15 | Notifications copy (M14, planned, [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)): the username and NT hash, **encrypted** under a Key Vault key that only the `notifier` process can use. Only for students who turn notifications on; a student who signs in with the "Notify me on Telegram" box ticked (ticked when the page opens since [T132](../tasks/T132-sign-in-page-redesign.md)) gets a **pending** copy until they press Start in Telegram | Per user | Deleted at once when notifications are turned off, Telegram is unlinked, the first 401 is seen, or the user's data is deleted; a pending copy after 30 minutes without Start |
| D16 | What the notifier last saw (M14, planned): keyed fingerprints of each item (no grade values) and the CMS notification IDs already seen | Per user | Until the user's data is deleted |
| D17 | Sent-message log (M14, planned): an event fingerprint and the time; no message text | Per user | 90 days |
| D18 | Password dates (M14, planned), for **every** student: last successful university login, the time of the first 401, and the estimated password change time ([P13](P13-telegram-notifications.md) level 2) | Per user | Until the user's data is deleted |

When a student's last connection is removed (disconnect, "disconnect all devices", or 90 days unused), all their per-user data (D1, D3, D4, D5, D7, D10, D12, and D13 to D18 once M14 ships) is deleted. Shared data (D6, D11) is kept ([P07](P07-student-login-and-onboarding.md) R16).

### Rules

| # | Requirement |
|---|---|
| R1 | The plain password is never stored, logged or written anywhere. Only the encrypted NT hash is stored ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)) |
| R2 | The login page explains, in plain words, that the server stores an encrypted form of the university password; that it could still be used to log in to NTLM services if both the database and the student's token were stolen; and how to disconnect and delete it |
| R3 | A public **privacy page** covers: what is stored (the table above), for how long, where it is hosted (Europe), that CMS content the student asks about is sent to the student's AI provider (including group-chat messages with other students' names), the read-only guarantee, how to disconnect and delete, that the student archive (D11) is shared content the owner imported with personal data removed, and a contact |
| R4 | A **risk disclosure** says plainly that this is an independent student project, not endorsed by GIU; that the university was not asked; and that the university could block the service at any time |
| R5 | Per-user data is never visible to another student ([D06](../tdr/D06-shared-file-cache-access-rule.md)) |
| R6 | The server is read-only toward the CMS and can't post, rate, delete or mark content as seen ([D08](../tdr/D08-read-only-request-allow-list.md)) |
| R7 | Backups contain vault entries only in encrypted form; they are useless without the students' tokens |
| R8 | Hosting is in Europe ([D11](../tdr/D11-hosting-region-and-provider.md)) |
| R9 | The privacy page and the login page are written with Egypt's PDPL (151/2020) and the GDPR in mind: a clear purpose, data minimisation, retention limits, and access and deletion on request |
| R10 | No analytics, trackers or third-party scripts on the login page or anywhere on the public website, privacy page included ([P12](P12-public-website.md)) |
| R11 | Before the repository is made public, a security review checks the code and history for secrets and personal data ([operations](../engineering/operations.md#launch-checklist)) |

## Non-goals

- Formal legal certification. The pages are written with the laws in mind; they are not a legal opinion.
- Controlling what the student's AI provider does with content the student sends to it.

## Acceptance criteria

- [ ] The privacy page and the risk disclosure are live on the public website before the first beta student connects (M13, [T070](../tasks/T070-privacy-and-risk-page.md)).
- [ ] Every stored data item in [data-model](../engineering/data-model.md) appears in the privacy page table.
- [ ] A log review of a full test session finds no password, hash, token or message content (M7).
- [ ] Disconnecting deletes the vault entry; a test checks the row is gone.
- [ ] The repository security review is done and recorded before it is made public (M8).

## Open questions

| Question | Owner / when to decide |
|---|---|
| _None open._ | |

### Decided (2026-12-21, [T070](../tasks/T070-privacy-and-risk-page.md))

| Question | Decision |
|---|---|
| Who is named as the operator | Pierre, as an unofficial, independent student project, not affiliated with or endorsed by GIU |
| Contact channel for privacy and deletion requests | E-mail pierre.remon.raafat@gmail.com for privacy, deletion and support; GitHub Issues for bugs |
| Whether a legal review of the privacy page is needed, and by whom | None for now: publish, and revisit later if needed |

### Decided (2026-12-19)

| Question | Decision |
|---|---|
| Retention after the last connection is gone | Delete all personal data; keep the shared file cache |
| Whether the AI client shows a notice the first time group-chat content is returned | No. The privacy page covers it |
| Whether the username is stored in plain text | No. Keyed hash only; the plain username is only inside the encrypted vault entry (D1) |
| How personal data in the student archive (names, IDs or grades in old files) is kept out | The owner removes it before import; the importer doesn't scan contents; the privacy page lists the archive as shared content ([T077](../tasks/T077-archive-import.md)) |

## Related

- TDRs: [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D08](../tdr/D08-read-only-request-allow-list.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D11](../tdr/D11-hosting-region-and-provider.md)
- Engineering: [security](../engineering/security.md), [design-system](../engineering/design-system.md#privacy-page), [data-model](../engineering/data-model.md)
- PRD: [P09](P09-student-archive.md) (student archive, D11), [P12](P12-public-website.md) (the public website that hosts the privacy page)
- TDR: [D17](../tdr/D17-static-website-on-azure-static-web-apps.md) (website hosting)
- Milestones: M6 (vault, disconnect), M8 (security review), M9 (student archive), M13 (privacy page on the website)
