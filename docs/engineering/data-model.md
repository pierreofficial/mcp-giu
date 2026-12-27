# Data model (proposed)

Status: **proposed**. Tables are built milestone by milestone (M1–M6, and M9 for the student archive) and this doc is updated as they land. Each table is added by an Alembic revision in `src/giu_cms_mcp/store/migrations/versions/` ([dev-setup](dev-setup.md#database-migrations)). Decisions behind it: [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D05](../tdr/D05-postgres-storage-and-search.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D10](../tdr/D10-on-demand-announcement-tracking.md), [D12](../tdr/D12-keep-originals-render-on-demand.md), [D13](../tdr/D13-student-archive-import.md).

## Principles

1. **Every per-user table has a `user_id`**, and every query on it filters by the caller's `user_id`. Isolation tests check this ([testing](testing.md#security-and-isolation-tests)).
2. **No secret in plain form.** The vault stores only ciphertext; token tables store only token hashes, and `oauth_clients` only hashes of client secrets.
3. **Shared tables contain no personal data**: only file URLs and content derived from course files.
4. Deleting a user cascades to all their per-user rows ([P08](../prd/P08-privacy-and-trust.md)).
5. Timestamps are `timestamptz` in UTC.

## Overview

```mermaid
erDiagram
    users ||--o{ connections : has
    connections ||--o| vault_entries : "encrypted hash"
    connections ||--o{ oauth_tokens : issues
    oauth_clients ||--o{ connections : "registered client"
    users ||--o{ cache_entries : "per-user cache"
    users ||--o{ announcement_versions : history
    users ||--o{ file_access : "may read"
    files ||--o{ file_access : "granted by page fetch"
    files ||--o{ file_pages : contains
    users ||--o{ search_docs : "per-user search"
    jobs }o--|| files : processes
    users ||--o{ sync_state : "paused sync"
    archive_entries }o--|| files : "archive file"
```

## Identity and vault

### `users`

One row per CMS account.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | Internal ID |
| `username_key` | bytea unique | Keyed hash, HMAC-SHA256 with the server's `GIU_HMAC_KEY`, of the normalised CMS username (NFKC, trimmed, case-folded, since Active Directory usernames are case-insensitive). Used for lookups and login-attempt limits ([T054](../tasks/T054-nt-hash-vault.md)) |
| `created_at`, `last_seen_at` | timestamptz | |
| `grade_access_at` | timestamptz null | When the student turned grade access on; null (the default) means off. Every sign-in sets or clears it from the consent page's grades box (ticked when the page opens, the student can untick it, [T109](../tasks/T109-tool-annotations-grades-default.md)), and clearing it deletes the user's `grades:` cache entries. Grade tools check it before any portal request (migration `0016`, [T093](../tasks/T093-get-midterm-results.md)). In dev mode `GIU_GRADE_ACCESS` decides instead |

The plain username is **not** stored here. It is needed for NTLM, so it lives only inside the encrypted vault entry, and the database alone doesn't list who uses the service (decided 2026-12-19, [P08](../prd/P08-privacy-and-trust.md) D1). `users`, `connections` and `vault_entries` are created by migration `0005` ([T054](../tasks/T054-nt-hash-vault.md)); per-user tables of later tasks reference `users` with `ON DELETE CASCADE`.

### `oauth_clients`

Dynamic client registrations (`/register`, [T052](../tasks/T052-oauth-authorization-server.md)).

| Column | Type | Notes |
|---|---|---|
| `client_id` | text PK | |
| `metadata` | jsonb | The SDK's client information: redirect URIs, name, grant types, scope and token endpoint auth method. Never the client secret (check `oauth_clients_no_plain_secret_check`) |
| `client_secret_hash` | bytea null | SHA-256 of a confidential client's secret; null for a public client (`none` auth method). Added by `0009` |
| `created_at` | timestamptz | |

The secret is returned once, in the `/register` response, and never stored. `/token` and `/revoke` hash the presented secret and compare it with `client_secret_hash` in constant time (`giu_cms_mcp.auth.client_auth`). An unkeyed SHA-256 is enough because the SDK issues 32 random bytes as the secret, so it can't be guessed from its hash (the same reasoning as for `oauth_tokens`), and migration `0009` could compute it in SQL without `GIU_HMAC_KEY`. Migration `0009` hashes the secrets of clients registered before it, so they keep working; its downgrade drops the hashes, and clients with a secret must then register again.

### `connections`

One per OAuth grant (one per AI client a student connects). "One login per connection".

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK → users | `ON DELETE CASCADE`. Indexed. `(id, user_id)` is unique, for the `oauth_tokens` FK |
| `client_id` | text FK → oauth_clients | `ON DELETE CASCADE` |
| `created_at`, `last_used_at` | timestamptz | `last_used_at` drives the 90-day expiry. Opening the vault entry updates it, at most once an hour |
| `status` | text | `active`, `invalid` (password changed), `revoked` (check constraint) |

A connection whose token is revoked (the AI app disconnects at `/revoke`, or reuses a spent code or refresh token) is deleted at once, with its vault entry and tokens ([T057](../tasks/T057-disconnect-and-delete.md)). An invalid connection keeps its row, without a vault entry, until its tokens have all expired or been revoked, so the token checks still find it; then it is deleted.

### `vault_entries`

| Column | Type | Notes |
|---|---|---|
| `connection_id` | uuid PK FK → connections | One entry per connection. `ON DELETE CASCADE` |
| `ciphertext` | bytea | NT hash and username, encrypted with AES-256-GCM under the per-connection key, with the connection and user IDs as associated data. The key is **not** stored |
| `nonce` | bytea | 12 random bytes |
| `version` | smallint | Crypto format version: `1` |
| `created_at` | timestamptz | |

Deleted on disconnect, logout, or 90 days unused (checked at each sign-in, `NtHashVault.delete_unused`, and hourly by the worker with `store.vault.delete_expired_connections`, which is safe when several workers run it at once). The "disconnect all devices" page deletes the user with all their connections. The first CMS 401 for a username marks all of that user's connections `invalid` at once ([D04](../tdr/D04-nt-hash-vault-per-connection-key.md)). When a user's last connection is removed, the user row and all their per-user rows are deleted ([P07](../prd/P07-student-login-and-onboarding.md) R16): every table that refers to `users` or `connections` does so with `ON DELETE CASCADE`, and a test checks it for new tables too.

### `oauth_tokens`

Authorization codes, access tokens and refresh tokens ([T052](../tasks/T052-oauth-authorization-server.md)). A token is a random secret followed by the connection's vault key, base64url-encoded behind a kind prefix (`giu_ac_`, `giu_at_`, `giu_rt_`); only its hash is stored.

| Column | Type | Notes |
|---|---|---|
| `token_hash` | bytea PK | SHA-256 of the token. The token (and the key inside it) is never stored |
| `kind` | text | `auth_code`, `access`, `refresh` (check constraint) |
| `client_id` | text FK → oauth_clients | `ON DELETE CASCADE` |
| `connection_id` | uuid | Indexed. With `user_id`, FK → connections `(id, user_id)`, `ON DELETE CASCADE` ([T054](../tasks/T054-nt-hash-vault.md)): a token belongs to a connection of its subject |
| `user_id` | uuid | The token's subject: the connection's user |
| `scopes` | text[] | `cms:read` |
| `resource` | text | `PUBLIC_URL/mcp` (RFC 8707) |
| `code_challenge`, `redirect_uri`, `redirect_uri_provided_explicitly` | text, text, boolean | Authorization codes only (PKCE, redirect URI check) |
| `created_at` | timestamptz | |
| `expires_at` | timestamptz | Indexed. Code: 5 minutes. Access: 1 hour. Refresh: 90 days from when it was issued; each refresh rotates it, so a connection expires after 90 days unused |
| `revoked_at` | timestamptz null | Set when a code or refresh token is spent, on refresh for the connection's earlier access tokens, and on revocation. Reusing a spent code or refresh token revokes the whole connection |

### `login_attempts`

For login-page protection ([security](security.md#login-page-protection)). Migration `0006`, `store/login_attempts.py`; written only by `giu_cms_mcp.auth.login_limiter` ([T055](../tasks/T055-login-attempt-limiter.md)). One row per attempt the limiter let through; blocked attempts aren't stored, so a flood of them writes nothing.

| Column | Type | Notes |
|---|---|---|
| `id` | bigint identity PK | |
| `username_key` | bytea | Same keyed hash as `users.username_key` (`KeyedHasher.username_key`) |
| `ip_key` | bytea | `KeyedHasher.ip_key` of the client IP, or of its /64 for IPv6, or of `unknown` without one |
| `at` | timestamptz | When the attempt was let through; when its outcome is recorded, when the CMS answered |
| `outcome` | text | `pending` (the CMS hasn't answered yet; counts as a failure), `succeeded`, `wrong_credentials`, `cms_unavailable` (check constraint) |

Indexes: `(username_key, at)`, `(ip_key, at)`, `(at)`. No foreign key: an attempt may be for a username that has never signed in.

Limit windows: 5 failed attempts per `username_key` per 15 minutes since its last `succeeded`, 20 attempts per `ip_key` per hour ([security](security.md#login-page-protection)). Rows older than the longest window (1 hour) are deleted.

## Per-user cache

### `cache_entries`

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid FK | `users.id`, `ON DELETE CASCADE` |
| `key` | text | `courses:current`, `courses:all`, `course:<courseId>:<seasonId>`, `notifications`, `notification:<id>`, `chat:<courseId>:<seasonId>:newest:<limit>` or `chat:<courseId>:<seasonId>:before:<postId>:<limit>`, `unseen` (reserved for [T048](../tasks/T048-overview-tool.md)), `grades:midterm` (30 minutes, only while grade access is on, [T093](../tasks/T093-get-midterm-results.md)) |
| `payload` | jsonb | Parsed result (the parser's dataclasses, serialized with pydantic) |
| `fetched_at`, `expires_at` | timestamptz | TTLs from [D05](../tdr/D05-postgres-storage-and-search.md#cache-ttls) |
| PK | (`user_id`, `key`) | |

Index: `(expires_at)`, for the sweep. Added by migration `0010` ([T041](../tasks/T041-per-user-cache.md)); code in `store/cache.py`.

Raw HTML pages are **not** stored; only parsed results (a course's announcements are kept as the parsed announcements fragment that is converted to Markdown on output).

Rules:

- Every read and write is keyed by the calling user's internal ID, so one student's entry is never returned to another. Tools never use the table directly: they call `UserContext.cached(key, ttl, adapter, read)`, which returns the parsed value and its age.
- An expired entry is never returned. The worker's hourly retention sweep deletes expired rows.
- `refresh: true` skips every cached read of the call and stores the fresh results.
- CMS errors are not cached. If the database is unavailable or an entry can't be read back, the call reads the CMS as if nothing were cached.
- In dev mode, every entry belongs to one fixed `users` row (`username_key` `dev-mode`), added on first write.

## Announcement history

### `announcement_versions`

| Column | Type | Notes |
|---|---|---|
| `id` | bigint identity PK | Version order |
| `user_id` | uuid FK | `users.id`, `ON DELETE CASCADE` |
| `course_id`, `season_id` | int | |
| `markdown` | text | Announcements block as Markdown; empty when the course has no announcements |
| `content_hash` | bytea | SHA-256 of `markdown`, to detect changes cheaply |
| `seen_at` | timestamptz | When this user's request, or the notifier's announcement change check ([T119](../tasks/T119-announcement-change-notifications.md)), first fetched this version |
| `diff_from_previous` | text null | Readable diff; null for the first version |
| `shown_at` | timestamptz null | When `get_announcements` last showed the student this version (for "since you last looked") |

Index: `(user_id, course_id, season_id, id)`. Added by migration `0012` ([T045](../tasks/T045-announcement-change-tracking.md)); code in `store/announcements.py`, the diff in `announcement_diff.py`. Kept until the user's data is deleted ([D10](../tdr/D10-on-demand-announcement-tracking.md)).

Rules:

- A version is recorded only when a request of that user fetches the course page from the CMS (any tool that reads it, for example `get_announcements` or `get_course`); a page served from the [per-user cache](#cache_entries) records nothing. There is no background polling (proposed exception: the notifier of [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) also records versions for students who opt in to Telegram notifications).
- A new row is stored only when `content_hash` differs from the user's latest version for the course and season. The first row is the baseline: no diff, and the response says tracking starts now.
- The diff is a Markdown list, one line per change: `Added:`, `Removed:` and `Changed: old → new` for text lines; table rows are matched by their first cell, so a changed cell shows as one line for its row (`Dr. Ahmed row: Sun 10 → Tue 12`), with `Added row:`, `Removed row:` and `Header row:` for the rest. A change in layout only shows as `Only the formatting changed.`
- "Changed since you last looked" lists every diff stored after the last version `get_announcements` showed, oldest first, each with its `seen_at`; showing them sets `shown_at` on the latest version. Other tools don't mark versions as shown.
- Every read and write is keyed by the calling user's internal ID, through `UserContext`. If the database is unavailable, the call still returns the announcements, without change information. In dev mode, rows belong to the same fixed `users` row as the cache.

## Shared file cache

`files` and `file_pages` are created by migration `0003` ([T028](../tasks/T028-file-store-tables.md)), which also adds the foreign key from `jobs.file_id` to `files`. Migration `0008` adds `files.source` for the [student archive](#student-archive) ([T075](../tasks/T075-archive-storage.md)). Migration `0013` adds `file_pages.tsv` and its index ([T043](../tasks/T043-full-text-index.md)). Migration `0014` adds `files.text_sha256` ([T080](../tasks/T080-archive-duplicate-hiding.md)). Paths in these tables are relative to the shared volume's root (`FILE_STORE_DIR`, see [dev setup](dev-setup.md#environment-variables)).

### `files`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial PK | |
| `url` | text unique (`files_url_key`) | `/Uploads/...` path. Carries the upload timestamp. A URL is stored only once. For a student-archive file, the key `archive:<sha256>` instead |
| `source` | text | `cms` (default) or `archive` (check `files_source_check`). `archive` exactly when `url` starts with `archive:` (check `files_source_url_check`). Added by `0008`; inserts that leave it out are CMS files |
| `course_id`, `season_id`, `week_id` | int null | Parsed from the URL |
| `ext`, `size_bytes`, `sha256` | text, bigint, text | |
| `status` | text | `queued` (default), `processing`, `ready`, `failed` (check `files_status_check`). The `extract` job ([T030](../tasks/T030-pdf-text-extraction.md)) sets `processing` while it runs, then `ready`; if it queued `ocr` jobs the file stays `processing` until its last `ocr` batch ([T031](../tasks/T031-pdf-ocr.md), [T101](../tasks/T101-worker-priority-chunked-ocr.md)) has stored the OCR'd text of its pages (`ocr = true`) and of the pages' embedded images ([T074](../tasks/T074-embedded-image-ocr.md)) or of a PNG or JPG file's image, and set `ready`. Each batch stores its own pages when it ends, so `read_file` can read the file in part meanwhile. On failure, either job sets `failed` and `error`, and the file's queued batches are failed too. Pages with no text layer and images not reached within the file's 5 minutes of OCR are noted in the page text; the file still becomes `ready` ([T144](../tasks/T144-complete-file-reading.md)) |
| `page_count` | int null | Pages or slides of the file itself (`inner_path = ''`); null until extracted |
| `error` | text null | Non-sensitive error summary |
| `original_path` | text | The kept original download on the volume, stored once per URL ([D12](../tdr/D12-keep-originals-render-on-demand.md)) |
| `extracted_at` | timestamptz null | |
| `extraction_version` | smallint | Default 0. The `EXTRACTION_VERSION` (`extract/__init__.py`) that wrote the file's text. The idle worker reads files with an older version again ([D14](../tdr/D14-compact-complete-file-reading.md) decision 4). Added by migration `0024` ([T144](../tasks/T144-complete-file-reading.md)) |
| `visual_attempts` | smallint | Default 0. How many times the worker started on this file's important pages without saving anything; after 3 it stops trying. Set back to 0 by progress and when the file is extracted again. Added by migration `0025` ([T145](../tasks/T145-lecture-images-with-text.md)) |
| `text_sha256` | text null | Fingerprint of the file's extracted text: lowercase hex SHA-256 of all its page text (ordered by `inner_path`, `page_no`, joined with spaces) with whitespace runs collapsed to one space, lower-cased and trimmed. Computed in SQL (`store.files.page_text_sha256`) when the file becomes `ready`, reset to null when it is reprocessed; null while not ready, if the file has no text, if a page was not read by OCR, or while pages read again in the background wait for OCR (set again when that OCR finishes, fails or is given up). Used to hide archive files that duplicate CMS files ([T080](../tasks/T080-archive-duplicate-hiding.md)). Added and backfilled by migration `0014`, with partial indexes on CMS files' `sha256` (`files_cms_sha256_idx`) and `text_sha256` (`files_cms_text_sha256_idx`) |

### `file_pages`

| Column | Type | Notes |
|---|---|---|
| `file_id` | bigint FK → `files` | Deleting a file deletes its pages |
| `inner_path` | text | `''` (default) for the file itself; path inside a ZIP otherwise, with `/` separators. A ZIP's own pages (`''`) hold its listing: each inner file's path, size, page count and status ([T036](../tasks/T036-zip-inner-files.md)) |
| `page_no` | int | Page or slide number |
| `text` | text | Extracted (or OCR'd) text, including text OCR'd from embedded images, the large ones and smaller ones that look like content ([T074](../tasks/T074-embedded-image-ocr.md), [T164](../tasks/T164-unread-pictures.md)): at the end of a PDF page or slide under `[Image text, page n]` / `[Image text, slide n]`, and in a Word file after the paragraph or table holding the image under `[Image text]`. A PNG or JPG file (also inside a ZIP) is OCR'd as one large image with the same limits, and its page's text is that text under `[Image text]`. Images over 50 megapixels are not decoded and add no text. Images skipped by the 5-minute OCR limit are noted in their place, for example `[Image text, page 3: 2 images not read, OCR reached the 5-minute limit for this file]`, or `[Image text: not read, OCR reached the 5-minute limit for this file]` in a Word file or as the whole text of a PNG or JPG file. A page with no text layer not reached in time has the whole text `[Page not read: OCR reached the 5-minute limit for this file. view_page can still show it.]` (`PAGE_NOT_READ`), which `read_file` and `outline` turn into a note ([T144](../tasks/T144-complete-file-reading.md)) |
| `ocr` | bool | The whole page's text came from OCR (not set for embedded-image OCR, nor for PNG and JPG files) |
| `has_images` | bool | For the "page has images or drawings" note: a picture, or a drawing, chart, SmartArt or embedded object worth looking at ([T144](../tasks/T144-complete-file-reading.md)). Set at extraction; `read_file` uses it only while the images are [switched off](operations.md#lecture-images-switch) |
| `has_formula` | bool | Default false. A PDF page with a fraction, large operator, root or matrix, whose text is out of order; for the formula note. Added by migration `0024` ([T144](../tasks/T144-complete-file-reading.md)) |
| `visual` | text null | What the page shows: `important` (its image is attached by `read_file`), `maybe` (listed) or `none`. Null until the worker looked at it. Added by migration `0025` ([T145](../tasks/T145-lecture-images-with-text.md)) |
| `visual_queued` | bool | Default false. An important page the worker still has to draw. False for one it gave up on or that is over the 200 images a file may have: `read_file` lists it. The partial index `ix_file_pages_visual_work` finds the pages to check or draw. Added by migration `0025` |
| `image_path` | text null | Rendered image on the volume (about 150 DPI, long side about 1600 px). Null until the worker draws the page because it is important ([T145](../tasks/T145-lecture-images-with-text.md)) or `view_page` first asks for it ([D12](../tdr/D12-keep-originals-render-on-demand.md)). An important page's image is a JPEG when that is under 70% of the PNG's size; the name still ends in `.png`, and the type sent is read from the content. For a PNG or JPG file, set at extraction to the kept original itself (`original_path`), which is returned as-is ([T035](../tasks/T035-plain-text-and-image-files.md)). For a PNG or JPG inside a ZIP, set at extraction to a copy on the volume, `inner/<sha256>.<ext>` ([T036](../tasks/T036-zip-inner-files.md)). A rendered PDF page is `pages/<file_id>/<page_no>.png`, or `pages/<file_id>/<sha256(inner_path)[:16]>-<page_no>.png` for a PDF inside a ZIP ([T037](../tasks/T037-pdf-page-rendering.md)). A rendered PPTX slide uses the same paths, with the slide number as `page_no`. Its deck is converted to PDF once and kept at `converted/<sha256(deck)>.pdf`, or `converted/<sha256(deck)>.error` if conversion failed and the slide was drawn from its embedded pictures ([T038](../tasks/T038-pptx-slide-rendering.md)) |
| `tsv` | tsvector | Generated by Postgres from `text` with the `simple` configuration (the first 100,000 characters), never written; GIN-indexed (`file_pages_tsv_idx`). Added by migration `0013` ([T043](../tasks/T043-full-text-index.md)) |
| PK | (`file_id`, `inner_path`, `page_no`) | |

### `file_access`

The access rule ([D06](../tdr/D06-shared-file-cache-access-rule.md)). Added by migration `0011` ([T042](../tasks/T042-file-access-rule.md)); code in `store/access.py`. Every column is `NOT NULL`.

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid FK | `users.id`, `ON DELETE CASCADE` |
| `file_url` | text | `/Uploads/...` file link seen in a course page fetched with this user's session (video links are not recorded) |
| `content_id` | int | For `contentId` lookups |
| `course_id`, `season_id` | int | The course page that showed the link |
| `week_label` | text | The week's start date (ISO, for example `2026-11-30`) |
| `first_seen_at` | timestamptz | |
| `last_seen_at` | timestamptz | Refreshed each time a course page fetch shows the link again; the other columns are updated to the latest page. A link whose time is older than the newest one of its course is no longer on the page and leaves search (`store.search.on_course_page`, [T163](../tasks/T163-load-course-on-open.md)) |
| PK | (`user_id`, `file_url`) | |

Rows don't expire. They are deleted only with the user's data.

Rules:

- A row is written for every file link each time a course page is read from the CMS for the user (`get_course`, or `read_file` / `view_page` reading the page). A course page answered from the [per-user cache](#per-user-cache) writes nothing. If the row can't be written, the tool still answers and the failure is logged.
- `read_file`, `view_page` and file search hits join through this table. No row → "not found", before anything is downloaded. If the course page came from the cache and has no row for the file (for example a page cached before this table existed), the page is read again from the CMS once.
- In dev mode, every row belongs to the same fixed `users` row as the cache.

## Search

### `search_docs`

Per-user searchable items other than file text. Group-chat messages are never indexed (privacy). The text-search configuration is `simple`. Added by migration `0013` ([T043](../tasks/T043-full-text-index.md)); code in `store/search.py`. Every column is `NOT NULL`.

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid FK | `users.id`, `ON DELETE CASCADE` |
| `key` | text | The document, unique per user: `course:<courseId>:<seasonId>:announcements`, `course:<courseId>:<seasonId>:week:<YYYY-MM-DD>:announcement`, `course:<courseId>:<seasonId>:item:<contentId>` or `notification:<notificationId>` |
| `kind` | text | `announcement`, `item`, `notification` (check constraint `search_docs_kind_check`) |
| `ref` | jsonb | Where the hit is: `courseId`, `seasonId`, `courseCode`, `courseName`, `week`, `contentId`, `fileUrl`, `notificationId`, `type`, `postedAt`, as they apply |
| `title`, `body` | text | Announcements: the block as Markdown. Items: title; type and description. Notifications: title; type and details, or summary and details from the detail page. The poster's name is not indexed |
| `tsv` | tsvector | Generated by Postgres: `title` (first 1,000 characters) weighted `A`, `body` (first 100,000) weighted `B`; GIN-indexed (`search_docs_tsv_idx`) |
| `updated_at` | timestamptz | |
| PK | (`user_id`, `key`) | |

Rules:

- Rows are written only for the user whose CMS session read the page, and never shared. A course page read from the CMS replaces that user's documents of the course and season (an item gone from the page leaves the index); the notifications feed and a notification's detail page add or update theirs, and a feed row doesn't overwrite text from the detail page. Reads answered from the [per-user cache](#per-user-cache) write nothing, so pages cached before migration `0013` are indexed on their next CMS read. If the index can't be written, the tool still answers and the failure is logged.
- In dev mode, every row belongs to the same fixed `users` row as the cache.

A `search` query unions `search_docs` (filtered by `user_id`) with `file_pages` joined through `file_access` (filtered by `user_id`, `store.access.readable_by`), so a file the student can't read never appears. A file that is no longer on the course page doesn't either ([T163](../tasks/T163-load-course-on-open.md)). Queries go through `websearch_to_tsquery('simple', ...)` (`store.search.search_query`). `SearchIndex.search` ([T044](../tasks/T044-search-tool.md)):

- Runs the query as written first. If it has fewer than 10 hits, and no quotes, `or` or `-word`, it runs a looser one (`_relaxed`, [T151](../tasks/T151-skills-and-search.md)) that puts the exact matches first, then texts with all the words in any form, then texts with some of them. English stop words don't count. A word's other forms are found with its English stem as a prefix (`'trees' | 'tree':*`), so the index stays the same; words in other scripts match exactly. The access rule is the same in both.
- Ranks with `ts_rank` (weights: title `A` 1.0, body `B` and file text 0.4; length normalization 1), so a title match comes first. Ties are broken by document key, then page, so pages of results never overlap.
- Builds each snippet with `ts_headline` on the first 100,000 characters (up to 2 fragments of 12–30 words).
- With a `course`, keeps that `courseId`'s documents (from `ref`) and the files whose `file_access` row names it, in any season.
- Also counts what is covered: the user's course pages (with their course codes), notifications, and readable files with text.

## Jobs

### `jobs`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial PK | |
| `kind` | text | `extract`, `ocr`, `render` (check constraint) |
| `file_id` | bigint FK → `files` | The FK (`jobs_file_id_fkey`) is added with `files` by [T028](../tasks/T028-file-store-tables.md) |
| `payload` | jsonb | Default `{}`. Volume path of the downloaded bytes, page ranges. **Never credentials**. An `extract` job reads the file's `original_path`, not the payload. An `ocr` job (queued by `extract` in batches of at most `OCR_BATCH_SIZE` = 5 pages or images, [T101](../tasks/T101-worker-priority-chunked-ocr.md)) lists the pages with no text layer and the number of embedded images to read on the other pages, slides and Word pages ([T074](../tasks/T074-embedded-image-ocr.md)), a PNG or JPG file's page counting as one image, each key only when not empty, and the seconds left of the file's 5-minute OCR limit: `{"pages": [{"inner_path": "", "page_no": 2}, ...], "images": [{"inner_path": "", "page_no": 3, "count": 1}, ...], "ocr_seconds_left": 300}`. A page's images stay in one batch. When a batch ends, the seconds it used are taken off the file's queued batches; the file's queued and running `ocr` jobs are its pages still waiting for OCR, which `read_file` lists. A `render` job (one per page, queued by `request_render` for `view_page`) names its page: `{"inner_path": "", "page_no": 2}`. `request_render` takes a transaction advisory lock on the page, so concurrent requests queue at most one job while one is queued or running ([T037](../tasks/T037-pdf-page-rendering.md)). The worker claims the queued pages of one document together ([T149](../tasks/T149-fast-page-images.md)) |
| `status` | text | `queued` (default), `running`, `done`, `failed` (check constraint) |
| `priority` | smallint | Default 0. Set from `kind` by `queue_job`: `extract` 0, `render` 1, `ocr` 2; lower is claimed first ([T101](../tasks/T101-worker-priority-chunked-ocr.md)). The files of a course that loads by itself have 3 (`extract`) and 4 (`ocr`), and get the normal priority when a student asks for one ([T163](../tasks/T163-load-course-on-open.md)). Jobs queued to read an older file again have 5, behind all of these ([T144](../tasks/T144-complete-file-reading.md)) |
| `attempts` | int | Default 0. Times the job was claimed |
| `run_after` | timestamptz | Default `now()`. The job is not claimed before this time |
| `locked_at` | timestamptz null | When a worker claimed the job |
| `locked_by` | text null | Worker ID (`hostname:pid`) |
| `heartbeat_at` | timestamptz null | The running job's lease, renewed by its worker every `JOB_LEASE_SECONDS` / 6 while the handler runs; set by the claim and cleared when the job is queued again. Added by migration `0018` ([T110](../tasks/T110-worker-crash-reclaim.md)) |
| `error` | text null | Non-sensitive failure reason: a handler's own message, or only the exception type |

A partial index on `(priority, run_after, id)` where `status = 'queued'` serves the claim. The worker claims the due job with the lowest priority, the oldest first, with `SELECT ... FOR UPDATE SKIP LOCKED`, so two workers never get the same job, and marks it `done` or `failed`. A partial index on `(file_id, kind)` where `status` is `queued` or `running` serves the lookup of a file's pending OCR batches. A failed job is not retried automatically. `queue_job` also sends the notification `NOTIFY giu_jobs` with the job's kind, which wakes the worker when the transaction commits; `render` jobs are claimed by the worker's page lane only ([T149](../tasks/T149-fast-page-images.md)).

A `running` job whose lease is older than `JOB_LEASE_SECONDS` (default 180 s; `locked_at` for a job claimed before `0018`) was left by a worker that died. Every worker looks for such jobs at startup and then every minute, through the partial index `jobs_running_idx` on `heartbeat_at` where `status = 'running'`, with `FOR UPDATE SKIP LOCKED`, so a job is reclaimed once. A job claimed fewer than `JOB_MAX_ATTEMPTS` (default 3) times is queued again, due now, with its priority. Otherwise it is failed with "The worker stopped 3 times while reading this file, so it was not tried again."; an `extract` or `ocr` job also fails its file, if still queued or processing, and the file's queued OCR batches, so `read_file` reports the failure. A `render` job fails alone, and `view_page` reports it. A worker records an outcome, or renews a lease, only while the row is still its own claim: the same `locked_by` and `attempts`, so a reclaimed job's late result is dropped ([T110](../tasks/T110-worker-crash-reclaim.md)). `sync` progress is computed from `files` and `jobs` for the user's accessible files.

### `sync_state`

Where a student's `sync` is ([P05](../prd/P05-search-and-sync.md) R11), created by migration `0015` ([T049](../tasks/T049-sync-tool.md)). A sync runs in the `sync` call, then for a short time after the replies to the student's later calls ([T163](../tasks/T163-load-course-on-open.md)). It pauses when that time is up, when it would use the last few requests of the student's rate limit, or when the CMS session expires, the kill switch is on or the CMS doesn't answer. It then resumes on the student's next tool call. No vault key or NT hash is stored or kept for background work. Store helpers are in `giu_cms_mcp.store.sync`.

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid FK | Deleted with the user |
| `scope` | jsonb | The courses (id, season, code, name, current) and `include_files` |
| `position` | jsonb | Next course index, next file index within it (null until the course page is read), files skipped so far, and why it paused |
| `status` | text | `paused`, `done` |
| `updated_at` | timestamptz | |
| PK | (`user_id`) | One sync per student |

## Student archive

M9 ([P09](../prd/P09-student-archive.md), [D13](../tdr/D13-student-archive-import.md)). Created by migration `0008` ([T075](../tasks/T075-archive-storage.md), shape decided in its Q1 on 2026-12-19). Archive files reuse the shared file tables, so extraction, OCR, rendering and the full-text index work unchanged. Archive rows have no `user_id` and are never linked to a student. Store helpers are in `giu_cms_mcp.store.archive`.

- `files.source` is `archive` for archive files, and `url` holds the key `archive:<sha256>` (lowercase hex SHA-256 of the content) instead of an `/Uploads/...` path. The CMS course, season and week columns are null. Identical content in several folder paths is one `files` row with several entries, so it is processed once.
- `file_pages` and `jobs` are used as for CMS files. The original is kept once on the volume ([D12](../tdr/D12-keep-originals-render-on-demand.md)). Its volume path may also be used by a CMS file with the same content (for example a content-addressed `originals/<sha256>.<ext>`); removal never deletes a path that another row still uses.
- Archive page text is searched through `file_pages.tsv` (`simple` configuration, GIN `file_pages_tsv_idx`) once the file is `ready` ([T079](../tasks/T079-archive-processing.md)). `giu_cms_mcp.store.archive_search.archive_page_matches` is the composable query (one row per entry and page, best match first). It already leaves out duplicates of CMS files ([T080](../tasks/T080-archive-duplicate-hiding.md), below); visibility and paging are added on top by [T081](../tasks/T081-search-archive-tool.md).

### `archive_entries`

One row per file in the owner's folder.

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial PK | Shown to the AI as `archiveId` ([T082](../tasks/T082-archive-file-reading.md)) |
| `file_id` | bigint FK → `files` (`archive_entries_file_id_fkey`) | Processed text and pages. Indexed (`archive_entries_file_id_idx`). No cascade: an archive file is removed through its entries (below) |
| `rel_path` | text unique (`archive_entries_rel_path_key`) | Path inside the folder; not empty and not starting with `/` (check `archive_entries_rel_path_check`) |
| `sha256` | text | Lowercase hex SHA-256 of the content, equal to the file's `files.sha256` (check `archive_entries_sha256_check`). Indexed (`archive_entries_sha256_idx`) for change and move detection on re-import ([T078](../tasks/T078-archive-incremental-reimport.md)) |
| `course_code` | text null | From `archive-map.yaml` (for example `CSEN 401`; format in [operations](operations.md#the-mapping-file-archive-mapyaml)). Null exactly for `thesis` and `internship` (check `archive_entries_course_check`, [T076](../tasks/T076-archive-manifest.md)) |
| `kind` | text | `exam`, `quiz`, `notes`, `course_material`, `thesis`, `internship` (check `archive_entries_kind_check`) |
| `semester` | text null | From the mapping file; null is shown as "semester unknown" |
| `imported_at`, `updated_at` | timestamptz | Default `now()`. `updated_at` changes when the mapping or path is updated |

A path whose content changed is not updated in place: the old entry is removed (below) and a new one is created ([T078](../tasks/T078-archive-incremental-reimport.md) Q1). A moved file with unchanged content keeps its entry, `id` and file; only the path and mapping change.

**Removal** ([T075](../tasks/T075-archive-storage.md) Q2). Removing an entry deletes it and, unless another entry still points to the same file, the file's `jobs`, its `files` row and its page text (`file_pages` cascade), so it disappears from search. After the commit, its page images and kept original are deleted from the volume, except a path that another `files` or `file_pages` row still uses (for example a CMS file with the same content sharing the original).

Duplicates of CMS files are not stored as a flag: they are detected at search and read time, for every student, so an archive file is hidden as soon as a matching CMS file is in the shared cache, even if it arrived after the import ([T080](../tasks/T080-archive-duplicate-hiding.md)). An archive file is a duplicate if a CMS `files` row has the same `sha256` (in any status, since its bytes are already in the cache), or a `ready` CMS row has the same non-null `text_sha256` (the same text after normalising whitespace and case). File names are never compared. The predicate is `giu_cms_mcp.store.archive.cms_duplicate(files)`: queries over archive files add `~cms_duplicate(files)`. `is_hidden_duplicate(connection, file_id)` checks one file, and `get_visible_archive_entry(connection, entry_id)` returns an entry only if its file is not hidden, for archive search ([T081](../tasks/T081-search-archive-tool.md)) and reading ([T082](../tasks/T082-archive-file-reading.md)).

## Notifications (D18)

For M14 ([P13](../prd/P13-telegram-notifications.md), [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md), accepted 2026-12-22). Created by migration `0019` ([T113](../tasks/T113-notifications-data-model.md)); the queries are in `giu_cms_mcp.store.notifications` and the keyed hashes in `giu_cms_mcp.notify.keys.NotifyHasher`. Every per-user table references `users.id` with `ON DELETE CASCADE`. No table stores a grade value, a message text or a plain username. Every HMAC column holds exactly 32 bytes (a check constraint).

The notifier connects as its own role, `unimcp_notifier`, created by `mcp-giu migrate` when `NOTIFIER_DB_PASSWORD` is set (`giu_cms_mcp.store.notifier_role`, [security review F11](security-review-T111.md#f11-low-planned-o4-the-notifier-would-use-the-role-that-can-change-every-table)). It gets no default privileges, so a later table is out of its reach until it is added to `NOTIFIER_GRANTS`. Its rights:

| Table | Rights |
|---|---|
| The nine tables below | `SELECT`, `INSERT`, `UPDATE`, `DELETE` |
| `users` | `SELECT` on `id`, `grade_access_at`, `rearmed_at` and the five columns below; `UPDATE` on the five columns below |
| `connections` | `SELECT` on `id`, `user_id`, `status`, `last_used_at`; `UPDATE` on `status` (to invalidate them on a CMS 401) |
| `vault_entries` | `SELECT` on `connection_id`; `DELETE` |
| `announcement_versions`, `settings` | `SELECT`, `INSERT`, `UPDATE` |

New `users` columns, for **every** student:

| Column | Type | Notes |
|---|---|---|
| `last_auth_ok_at` | timestamptz null | Last successful NTLM login (CMS or portal) by `web` or the notifier; not every request |
| `cms_auth_failed_at`, `portal_auth_failed_at` | timestamptz null | First 401 from that system since the last successful sign-in. A CMS 401 sets both (an expired password fails everywhere), a portal 401 only the portal one. `web` and the notifier read them under a per-student advisory lock before an NTLM login and don't log in to a system whose flag is set; a new sign-in clears both ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 2.4) |
| `password_changed_at` | timestamptz null | Estimated password change: on a sign-in while `cms_auth_failed_at` or `portal_auth_failed_at` is set, the `last_auth_ok_at` before the 401. Next expiry = this + the `password_cycle_days` setting (default 30, [T123](../tasks/T123-password-expiry-estimate.md)). Null in the first cycle |
| `notify_state` | text null | Null (never turned on), `pending` (waiting for Start in Telegram), `on`, `auth_stopped` (first 401) or `off`. Only `on` students are checked; an expired unused link code turns a `pending` student `off` |
| `rearmed_at` | timestamptz null | Added by migration `0022` ([T123](../tasks/T123-password-expiry-estimate.md)). When a sign-in after a 401 turned notifications back on (`auth_stopped` to `on`, the student left the consent page's box ticked). The notifier only reads it (`SELECT`): it keys the "✅ Notifications are back on." message by it and holds what the first round after it finds as one catch-up summary (P13 R20, R25) |

### `telegram_links`

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid PK → users, cascade | One linked chat per student |
| `chat_id` | bigint unique | Telegram private chat ID |
| `linked_at` | timestamptz | |
| `display_name` | text null | Added by migration `0021` ([T115](../tasks/T115-telegram-link-flow.md)). The Telegram first and last name sent with `/start <code>`, so the student can check which account got linked ([security review F4](security-review-T111.md)). Untrusted text: at most 64 characters, control characters removed (`clean_display_name`); escaped in tool output and sent to Telegram as plain text. Null when Telegram sent none |

### `telegram_link_codes`

| Column | Type | Notes |
|---|---|---|
| `code_hash` | bytea PK | SHA-256 of the one-time code in the `t.me/<bot>?start=<code>` link; the code itself is not stored. Redeeming deletes the row, so a code works once; a new code deletes the student's earlier ones |
| `user_id` | uuid → users, cascade | Indexed |
| `expires_at` | timestamptz | Indexed. 30 minutes after creation. The worker's hourly sweep deletes expired codes, and the pending notifications copy of a student left with no code |

### `notification_settings`

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid PK → users, cascade | |
| `categories` | text[] | Categories turned on ([P13](../prd/P13-telegram-notifications.md) R9–R15); grade categories also need grade access |
| `quiet_start`, `quiet_end` | time null | Quiet hours, Africa/Cairo; default 00:00 and 07:00; null means turned off. No check runs for the student then; what changed is sent at the first check after they end (no message is stored) |
| `show_grade_values` | boolean, default false | The student's `/grades on` ([T136](../tasks/T136-grade-values-in-telegram.md)): new midterm and course grades show in the message, as spoilers. Only counts with grade access; turning grade access off sets it back to false. A yes or no, never a grade |
| `updated_at` | timestamptz | |

### `notifier_vault`

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid PK → users, cascade | One notifications copy per student |
| `id` | uuid unique | Part of the associated data |
| `ciphertext`, `nonce` | bytea | AES-256-GCM of the username and NT hash |
| `wrapped_key` | bytea | Data key wrapped with RSA-OAEP-256 under `notifier-vault-key` |
| `key_version` | text | Key Vault key version used to wrap |
| `created_at` | timestamptz | |

### `notify_schedule`

| Column | Type | Notes |
|---|---|---|
| `user_id`, `category` | PK; `user_id` → users, cascade | |
| `next_due_at` | timestamptz | Indexed. The notifier claims due rows with `FOR UPDATE SKIP LOCKED` |
| `last_run_at`, `last_result` | timestamptz null, text null | `ok`, `baseline`, `closed`, `locked` (transcript), `rate_limited` or `error` |

### `notify_fingerprints`

| Column | Type | Notes |
|---|---|---|
| `user_id`, `category`, `item_key` | PK; `user_id` → users, cascade | `item_key`: HMAC-SHA256 with `notifier-hmac-key` of a purpose tag, the user ID, the category and the item's identity (for example course and grade element), each length-prefixed |
| `fingerprint` | bytea | HMAC-SHA256 of a purpose tag, the user ID, the category, the item and what was seen (for a grade, the value too), each length-prefixed, so equal grades of two students differ; no value is stored. Written only after the message is sent |
| `seen_at` | timestamptz | |

### `notify_seen_feed`

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid PK → users, cascade | |
| `max_notification_id` | bigint | Highest CMS notificationId seen in the feed. The `cms_content` check (T118) stores it at its baseline and moves it up only past rows whose message was sent, never past one still to send; a row at or below it is never news |
| `updated_at` | timestamptz | |

### `notify_sent_log`

| Column | Type | Notes |
|---|---|---|
| `user_id`, `event_key` | PK; `user_id` → users, cascade | `event_key`: HMAC of a purpose tag, the user ID, the category and the event, so it is never sent twice. Written only after the message is sent |
| `sent_at` | timestamptz | Indexed; rows older than 90 days are deleted by the worker's hourly sweep |

### `rate_budget`

Shared by `web` and the notifier ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 5); no personal data.

One token-bucket row per upstream ([T116](../tasks/T116-shared-rate-budget.md) Q1, migration `0020`), seeded for `cms` and `portal`. Every slot is taken in one transaction that locks the row (`SELECT ... FOR UPDATE`), reads the Postgres clock after the lock, decides and writes back (`giu_cms_mcp.cms.rate_budget`). Times are seconds since the Unix epoch on that clock, so every process agrees on them. Nothing grows: the arrays keep at most one second's worth of slots.

| Column | Type | Notes |
|---|---|---|
| `upstream` | text PK | `cms` or `portal` |
| `tokens`, `tokens_at` | float8 null | The whole cap's bucket (`GIU_CMS_GLOBAL_RPS` or `GIU_PORTAL_GLOBAL_RPS`) and when it was last counted; null is a full bucket |
| `sends` | float8[] | The last slots of either kind, up to the cap's burst, some maybe ahead of now for live requests that wait |
| `live_sends` | float8[] | Live slots in the last second, so background requests can see whether live used half the cap |
| `background_tokens`, `background_tokens_at`, `background_sends` | float8 null, float8[] | The same bucket and slots for background requests (`NOTIFY_CMS_RPS` or `NOTIFY_PORTAL_RPS`) |
| `live_sent`, `live_refused`, `background_sent` | bigint | Totals since the migration, never reset; for checks, not alerts |

## Settings

### `settings`

One row per server-wide setting. Created by migration `0007` ([T060](../tasks/T060-kill-switch.md)).

| Column | Type | Notes |
|---|---|---|
| `key` | text PK | The setting's name |
| `value` | jsonb | The setting's value |
| `updated_at` | timestamptz | Default `now()`; set on every write |

| Key | Value |
|---|---|
| `cms_paused` | `true` or `false`; seeded `false` by the migration. Kill switch ([operations](operations.md#kill-switch)); a missing row counts as off. The `CMS_PAUSED` environment variable can force it on |
| `portal_paused` | `true` or `false`. The student portal's own kill switch ([operations](operations.md#portal-kill-switch), [T088](../tasks/T088-portal-client.md)); not seeded: a missing row counts as off, and `mcp-giu kill-switch --portal` creates it. The `PORTAL_PAUSED` environment variable can force it on |
| `lecture_images_paused` | `true` or `false`. While `true`, `read_file` attaches no images and the worker chooses and draws none ([operations](operations.md#lecture-images-switch), [T145](../tasks/T145-lecture-images-with-text.md)). Not seeded: a missing row counts as `false`. No environment variable |
| `course_loading_paused` | `true` or `false`. While `true`, nothing is downloaded after a reply ([operations](operations.md#course-loading), [T163](../tasks/T163-load-course-on-open.md)). Not seeded: a missing row counts as `false`. No environment variable |
| `study_skills_paused` | `true` or `false`. While `true`, `outline` ignores `task` and the study prompts have their steps from before T148 ([operations](operations.md#study-skills-switch), [T148](../tasks/T148-study-skills.md)). Not seeded: a missing row counts as `false`. No environment variable |
| `notifications_paused` | Planned (M14, [D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md)): `true` or `false`; stops every notifier check and message. A missing row counts as off. The `NOTIFICATIONS_PAUSED` environment variable can force it on |
| `notify_fast` | Planned (M14): for `exam_seats` and `transcript`, when the notifier last found a new item for any student. The faster cadence applies until that time plus the quiet window ([D18](../tdr/D18-opt-in-notifications-key-and-background-checks.md) decision 4.1). No personal data |

## Retention summary

| Data | Retention |
|---|---|
| `users` and all per-user rows | Deleted when the user's last connection is removed |
| `vault_entries` | Until disconnect or 90 days unused (checked hourly by the worker, [T058](../tasks/T058-vault-expiry-cleanup.md)) |
| `oauth_tokens` | Until expiry. Revoked rows are kept until then so a reused code or refresh token is recognised; expired rows are deleted each time a client connects ([T052](../tasks/T052-oauth-authorization-server.md)). Deleted with their connection |
| `cache_entries` | Expire by TTL (expired rows deleted by the worker's hourly retention sweep); deleted with the user |
| `announcement_versions` | Kept; deleted with the user |
| `file_access`, `search_docs`, `sync_state` | Deleted with the user |
| `files`, `file_pages`, images | Permanent (shared, no personal data), except student-archive files removed as below |
| `login_attempts` | 1 hour |
| Notifications tables ([above](#notifications-d18)) | Deleted with the user. `notifier_vault` also at once when notifications are turned off, Telegram is unlinked or the first 401 is seen; `telegram_link_codes` after 30 minutes (with a pending copy left without a code); `notify_sent_log` after 90 days (both by the worker's hourly retention sweep); `rate_budget` after a minute |
| Downloaded original bytes | Permanent, once per URL (shared, no personal data; [D12](../tdr/D12-keep-originals-render-on-demand.md)) |
| Student archive: `archive_entries` and the archive's `files` and `file_pages` rows, page images and originals (M9) | Shared; kept until the file is removed from the owner's folder and the folder is re-imported. That deletes the entry and, when no other entry has the same content, the file's row, jobs, page text, page images and original (an original also used by a CMS file is kept) ([T075](../tasks/T075-archive-storage.md) Q2) |
