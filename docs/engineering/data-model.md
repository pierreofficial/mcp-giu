# Data model (proposed)

Status: **proposed**. Tables are built milestone by milestone (M1–M6) and this doc is updated as they land. Decisions behind it: [T04](../tdr/T04-nt-hash-vault-per-connection-key.md), [T05](../tdr/T05-postgres-storage-and-search.md), [T06](../tdr/T06-shared-file-cache-access-rule.md), [T10](../tdr/T10-on-demand-announcement-tracking.md).

## Principles

1. **Every per-user table has a `user_id`**, and every query on it filters by the caller's `user_id`. Isolation tests check this ([testing](testing.md#security-and-isolation-tests)).
2. **No secret in plain form.** The vault stores only ciphertext; token tables store only token hashes.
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
```

## Identity and vault

### `users`

One row per CMS account.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | Internal ID |
| `username_key` | bytea unique | Keyed hash (HMAC with a server secret) of the normalised CMS username. Used for lookups and login-attempt limits |
| `created_at`, `last_seen_at` | timestamptz | |

Open: whether the plain username is stored here or only inside the encrypted vault entry (it is needed for NTLM). Proposed: inside the vault, so the database alone doesn't list who uses the service ([P08](../prd/P08-privacy-and-trust.md#open-questions)).

### `oauth_clients`

Dynamic client registrations (`/register`).

| Column | Type | Notes |
|---|---|---|
| `client_id` | text PK | |
| `metadata` | jsonb | Redirect URIs, name, grant types |
| `created_at` | timestamptz | |

### `connections`

One per OAuth grant (one per AI client a student connects). "One login per connection".

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `user_id` | uuid FK → users | |
| `client_id` | text FK → oauth_clients | |
| `created_at`, `last_used_at` | timestamptz | `last_used_at` drives the 90-day expiry |
| `status` | text | `active`, `invalid` (password changed), `revoked` |

### `vault_entries`

| Column | Type | Notes |
|---|---|---|
| `connection_id` | uuid PK FK → connections | One entry per connection |
| `ciphertext` | bytea | NT hash (and username, if adopted) encrypted with the per-connection key. The key is **not** stored |
| `nonce` | bytea | |
| `version` | smallint | Crypto format version |
| `created_at` | timestamptz | |

Deleted on disconnect, logout, or 90 days unused.

### `oauth_tokens`

| Column | Type | Notes |
|---|---|---|
| `token_hash` | bytea PK | Hash of the token. The token (and the key inside it) is never stored |
| `connection_id` | uuid FK | |
| `kind` | text | `access`, `refresh`, `auth_code` |
| `expires_at` | timestamptz | Refresh: 90 days. Access: to set in M6 |
| `revoked_at` | timestamptz null | |

### `login_attempts`

For login-page protection ([security](security.md#login-page-protection)).

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial PK | |
| `username_key` | bytea | Same keyed hash as `users.username_key` |
| `ip_key` | bytea | Keyed hash of the source IP |
| `at` | timestamptz | |
| `outcome` | text | `ok`, `bad_credentials`, `blocked` |

Rows older than the longest limit window (hours) are deleted.

## Per-user cache

### `cache_entries`

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid FK | |
| `key` | text | For example `courses:current`, `course:2617:70`, `notifications`, `unseen`, `chat:2617:70` |
| `payload` | jsonb | Parsed result |
| `fetched_at`, `expires_at` | timestamptz | TTLs from [T05](../tdr/T05-postgres-storage-and-search.md#cache-ttls) |
| PK | (`user_id`, `key`) | |

Raw HTML is **not** stored; only parsed results.

## Announcement history

### `announcement_versions`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial PK | |
| `user_id` | uuid FK | |
| `course_id`, `season_id` | int | |
| `markdown` | text | Announcements block as Markdown |
| `content_hash` | bytea | To detect changes cheaply |
| `seen_at` | timestamptz | When this user's request fetched it |
| `diff_from_previous` | text null | Readable diff; null for the first version |
| `shown_at` | timestamptz null | When it was last returned to the student (for "since last seen") |

Kept until the user's data is deleted ([T10](../tdr/T10-on-demand-announcement-tracking.md)).

## Shared file cache

### `files`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial PK | |
| `url` | text unique | `/Uploads/...` path. Carries the upload timestamp |
| `course_id`, `season_id`, `week_id` | int | Parsed from the URL |
| `ext`, `size_bytes`, `sha256` | | |
| `status` | text | `queued`, `processing`, `ready`, `failed` |
| `page_count` | int | Pages or slides |
| `error` | text null | Non-sensitive error summary |
| `extracted_at` | timestamptz | |

### `file_pages`

| Column | Type | Notes |
|---|---|---|
| `file_id` | bigint FK | |
| `inner_path` | text | `''` for the file itself; path inside a ZIP otherwise |
| `page_no` | int | Page or slide number |
| `text` | text | Extracted (or OCR'd) text |
| `ocr` | bool | Text came from OCR |
| `has_images` | bool | For the "page has images" note |
| `image_path` | text null | Rendered PNG on the volume |
| `tsv` | tsvector | GIN-indexed |
| PK | (`file_id`, `inner_path`, `page_no`) | |

### `file_access`

The access rule ([T06](../tdr/T06-shared-file-cache-access-rule.md)).

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid FK | |
| `file_url` | text | Seen in a course page fetched with this user's session |
| `content_id` | int | For `contentId` lookups |
| `course_id`, `season_id`, `week_label` | | For linking and search hits |
| `first_seen_at` | timestamptz | |
| PK | (`user_id`, `file_url`) | |

`read_file`, `view_page` and file search hits join through this table. No row → "not found".

## Search

### `search_docs`

Per-user searchable items other than file text.

| Column | Type | Notes |
|---|---|---|
| `user_id` | uuid FK | |
| `kind` | text | `announcement`, `item`, `notification` |
| `ref` | jsonb | Course, season, week, `contentId` or `notificationId` |
| `title`, `body` | text | |
| `tsv` | tsvector | GIN-indexed |
| `updated_at` | timestamptz | |

A `search` query unions `search_docs` (filtered by `user_id`) with `file_pages` joined through `file_access` (filtered by `user_id`).

## Jobs

### `jobs`

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial PK | |
| `kind` | text | `extract`, `ocr`, `render` |
| `file_id` | bigint FK | |
| `payload` | jsonb | Volume path of the downloaded bytes, page ranges. **Never credentials** |
| `status` | text | `queued`, `running`, `done`, `failed` |
| `attempts` | int | |
| `run_after`, `locked_at` | timestamptz | |
| `locked_by` | text | Worker ID |
| `error` | text null | |

The worker claims jobs with `SELECT ... FOR UPDATE SKIP LOCKED`. `sync` progress is computed from `files` and `jobs` for the user's accessible files.

## Settings

### `settings`

| Key | Value |
|---|---|
| `cms_paused` | Kill switch ([operations](operations.md#kill-switch)). Also overridable by an environment variable |

## Retention summary

| Data | Retention |
|---|---|
| `vault_entries` | Until disconnect or 90 days unused |
| `oauth_tokens` | Until expiry or revocation |
| `cache_entries` | Expire by TTL; deleted with the user |
| `announcement_versions` | Kept; deleted with the user |
| `file_access`, `search_docs` | Deleted with the user |
| `files`, `file_pages`, images | Permanent (shared, no personal data) |
| `login_attempts` | Hours |
| Downloaded original bytes | Deleted after extraction |
