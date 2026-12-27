---
id: D06
title: Shared file cache with an access rule
status: Accepted
date: 2026-12-19
superseded_by: D12 (point 5 only)
related_prds: [P04, P05, P08]
---

# D06: Shared file cache with an access rule

## Context

Course files (lecture PDFs, slides, lab manuals) are identical for every student in a course. Downloading, extracting, OCR'ing and rendering them separately for each student would multiply CMS traffic, CPU and storage by the number of students, and make the server more visible to the university.

But students must never see content they couldn't see in the CMS themselves. A student in one course must not read another course's files through our cache.

File URLs look like `/Uploads/{seasonId}/{courseId}/{weekId}/GIU_{courseId}_{seasonId}_{weekId}_{timestamp}.{ext}`. The timestamp changes when a file is re-uploaded, so **a changed file gets a new URL**.

## Decision

1. Extracted file text, OCR results and page/slide images are cached **once, shared, keyed by the file URL**, and kept permanently.
2. **Access rule:** a student only receives a cached file if the file's link appeared in a course page fetched **with their own CMS session**. Each course page fetch records the file URLs the student can see.
3. A request for a file the student has no recorded access to returns "not found", the same as a file that doesn't exist, so the response doesn't reveal that the file is cached.
4. Search hits from file text ([P05](../prd/P05-search-and-sync.md)) obey the same rule.
   - **Amended 2026-12-27** ([T163](../tasks/T163-load-course-on-open.md)): search uses only the files that are on the course page now. Each fetch refreshes `last_seen_at` of the links it shows, so a link with an older time than the newest one of its course was replaced or removed, and leaves search. It returns when the link does. A page with no items at all, a failed fetch and a changed layout change nothing. The access rule stays as it is: a removed file can still be read when the student asks for it by name, and the reply says it is no longer on the course page.
5. ~~Original downloads are deleted after extraction. Only derived text and images are kept.~~ Superseded by [D12](D12-keep-originals-render-on-demand.md): originals are kept once in the shared cache, and pages are rendered on demand (important pages in advance since 2026-12-24).
6. Per-user data (course pages, notifications, chat, announcement history) is **never shared**.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Shared by URL + per-user access rule** | Each file processed once; less CMS traffic; access matches the CMS | Need to record access per user; access rule must be applied on every path (read, view, search) | **Chosen** |
| B: Per-user file cache | Simplest isolation | N times the downloads, OCR and storage; more CMS load | Rejected |
| C: Shared without access check | Simplest | Lets students read courses they're not in; breaks isolation | Rejected |
| D: Check access live with the CMS on each read | Always current | A CMS request per read; slow; more traffic | Rejected. The recorded access from the student's own page fetch is enough |

## Consequences

- **Positive:** Popular lecture files cost one download for the whole cohort. Fewer CMS requests from our IP ([D11](D11-hosting-region-and-provider.md) known risks).
- **Negative / trade-offs:** Access is "seen at least once in your own page fetch". If an instructor later removes a file, a student who already saw its link can still read the cached text. This matches what they could have downloaded already. Since 2026-12-27 it no longer appears in their searches (decision 4).
- **Follow-up work:** Isolation tests for read, view and search across two fake users (M5, [testing](../engineering/testing.md#security-and-isolation-tests)).

## Evidence

- File URLs carry an upload timestamp (CMS investigation, 2026-12-19), so URL-keyed caching doesn't go stale.

## Open points

None.

Resolved (2026-12-19):
- Access records don't expire. They are refreshed whenever the course page is fetched again, and deleted only with the student's data ([T042](../tasks/T042-file-access-rule.md)).
- Files are rendered on demand, important pages in advance; originals are kept ([D12](D12-keep-originals-render-on-demand.md)).

## Related

- PRDs: [P04](../prd/P04-file-reading.md), [P05](../prd/P05-search-and-sync.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D05](D05-postgres-storage-and-search.md), [D07](D07-hybrid-file-reading-libreoffice.md), [D09](D09-web-owns-cms-worker-has-no-credentials.md)
- Engineering: [data-model](../engineering/data-model.md#shared-file-cache), [security](../engineering/security.md)
