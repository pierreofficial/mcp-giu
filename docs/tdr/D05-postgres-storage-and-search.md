---
id: D05
title: Postgres for storage, jobs and search
status: Accepted
date: 2026-12-19
superseded_by: D12 (only the sentence on original downloads)
related_prds: [P02, P03, P05, P08]
---

# D05: Postgres for storage, jobs and search

## Context

The hosted server needs to store, for many students:

- users, OAuth clients and tokens, and the encrypted vault ([D04](D04-nt-hash-vault-per-connection-key.md));
- a per-user cache of CMS pages with different TTLs;
- a **shared** cache of extracted file text, OCR results and page-image metadata ([D06](D06-shared-file-cache-access-rule.md));
- announcement version history with diffs ([D10](D10-on-demand-announcement-tracking.md));
- full-text search across announcements, items, notifications and file text ([P05](../prd/P05-search-and-sync.md));
- a job queue for the worker (extraction, OCR, rendering).

The service starts small (roughly 5–20 USD a month) with one `web` and one `worker` container.

## Decision

We use **one Postgres database** for all of it:

| Use | How |
|---|---|
| Users, connections, vault, OAuth | Ordinary tables |
| Per-user cache | Rows keyed by user and cache key, with an expiry time |
| Shared file cache | Rows keyed by file URL (text per page, OCR flag, image paths) |
| Announcement history | Versions and diffs per user and course, kept |
| Full-text search | `tsvector` columns with GIN indexes. The stored index keeps the exact words (`simple`). When a query finds fewer than 10 hits as written, looser matches follow them: all its words in any form, then only some of them. English forms are worked out from the query, so the index is the same (**Amended 2026-12-27**, [T151](../tasks/T151-skills-and-search.md)) |
| Job queue | A job table read by the worker with `SELECT ... FOR UPDATE SKIP LOCKED` (no extra queue service). A new job wakes it with `NOTIFY`; it also looks every second, in case a notification is lost (**Amended 2026-12-27**, [T149](../tasks/T149-fast-page-images.md)) |

Rendered page images go on a **disk volume** (object storage later if needed). Original downloads are also kept on the volume, once per file URL (this sentence was changed by [D12](D12-keep-originals-render-on-demand.md); originally they were deleted after extraction).

Dev mode runs the same Postgres in Docker, so caching behaves the same everywhere.

### Cache TTLs

| Data | Scope | TTL |
|---|---|---|
| Course list | Per user | 24 h |
| Course page (incl. announcements) | Per user | 30 min |
| Previous-season course pages | Per user | 7 days |
| Notifications feed, unseen list | Per user | 10 min |
| Group chat | Per user | 5 min |
| Notification detail | Per user | 24 h (added by [T041](../tasks/T041-per-user-cache.md) Q1; the plan set none) |
| Announcement version history | Per user | Kept |
| Extracted file text, OCR, page/slide images | Shared by file URL | Permanent |
| Portal attendance warnings | Per user | 30 min ([T091](../tasks/T091-get-attendance-warnings.md) Q3) |
| Portal service status, open or closed, per service | Per user | 15 min ([T095](../tasks/T095-get-portal-service-status.md) Q3) |
| Portal timetable | Per user | 6 h ([T090](../tasks/T090-get-my-schedule.md) Q3) |
| Portal pending evaluations, staff and course | Per user | 15 min, not cached while closed ([T094](../tasks/T094-get-pending-evaluations.md) Q2) |
| Portal course grades (quizzes and assignments), per course | Per user, only with grade access | 30 min ([T097](../tasks/T097-get-course-grades.md), [T093](../tasks/T093-get-midterm-results.md) Q4) |
| Portal transcript, per study year (grade access only) | Per user | 30 min, not cached while locked; deleted when grade access is turned off ([T099](../tasks/T099-get-transcript.md)) |
| Portal attendance detail | Per user and course | 30 min, the warnings TTL ([T098](../tasks/T098-get-attendance-detail.md)) |
| Portal previous-semester grades, per season and course | Per user, only with grade access | 30 min ([T100](../tasks/T100-get-previous-semester-grades.md), [T093](../tasks/T093-get-midterm-results.md) Q4) |

Every tool accepts `refresh: true` to bypass the cache.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Postgres for everything** | One service to run and back up; transactions across vault, cache and jobs; good full-text search; managed options everywhere | Full-text search is less advanced than a search engine; job queue in a table needs care | **Chosen** |
| B: SQLite | Zero setup | Weak with two processes writing; no managed hosting; harder to scale | Rejected |
| C: Postgres + Redis (cache/queue) + a search engine | Specialised tools | Three services to run, secure and back up for a small project | Rejected for now |
| D: Files on disk for cache (as in the first CMS investigation) | Simple for one user | No per-user isolation guarantees, no search, no multi-process safety | Rejected |

## Consequences

- **Positive:** Simple operations; one daily backup covers everything; isolation can be enforced in SQL (every per-user query filters by user).
- **Negative / trade-offs:** Postgres becomes the single critical dependency. Search quality depends on the text-search configuration (mixed English, Arabic and German content).
- **Follow-up work:** Schema in M1–M6 ([data-model](../engineering/data-model.md)); search configuration in M5; daily backups in M7.

## Evidence

None at first beyond the expected scale: revisit if search quality or job throughput becomes a problem.

Search quality was measured on 2026-12-27 with 84 questions in English, Arabic and Franco over 18 public PDFs ([T151](../tasks/T151-skills-and-search.md), which has the tables). `simple` with every word required found no page at all for most queries that weren't copied from the page. The looser matches fixed that without a migration, an extension or a larger index. Rejected with numbers there: a second, stemmed `tsvector` column (a few more first places, no more pages in the first 10, and it needs a migration) and weighting rare words (no gain above the noise). Semantic search wasn't tried: with the AI writing the query, the right page was in the first 10 results for almost every question, Arabic and Franco included.

## Open points

- When to move page images and originals to object storage.

Resolved (2026-12-19):
- Text-search configuration: `simple`, with looser matches at query time since [T151](../tasks/T151-skills-and-search.md). Group-chat messages are not indexed ([T043](../tasks/T043-full-text-index.md)).
- Database access and migrations: SQLAlchemy Core with psycopg 3; Alembic ([T004](../tasks/T004-database-access-and-migrations.md)).
- Notification-detail cache TTL: 24 hours ([T041](../tasks/T041-per-user-cache.md)).

## Related

- PRDs: [P02](../prd/P02-courses-and-content.md), [P03](../prd/P03-announcements-notifications.md), [P05](../prd/P05-search-and-sync.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D04](D04-nt-hash-vault-per-connection-key.md), [D06](D06-shared-file-cache-access-rule.md), [D09](D09-web-owns-cms-worker-has-no-credentials.md), [D10](D10-on-demand-announcement-tracking.md)
- Engineering: [data-model](../engineering/data-model.md)
