---
id: T028
title: Shared file store tables and image volume
status: In Review
milestone: M4
related_prds: [P04]
related_decisions: [D05, D06, D12]
depends_on: [T004]
pr: "https://github.com/pierreofficial/mcp-giu/pull/98"
issue: 29
---

# T028: Shared file store tables and image volume

**Related:** [P04](../prd/P04-file-reading.md), [D05](../tdr/D05-postgres-storage-and-search.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)  
**Engineering:** [data-model: shared file cache](../engineering/data-model.md#shared-file-cache)  
**Depends on:** [T004](T004-database-access-and-migrations.md)

## What

Add the `files` and `file_pages` tables and the shared disk volume used for downloaded originals and rendered images.

## Why

Extracted text and images are shared by file URL and kept permanently ([D06](../tdr/D06-shared-file-cache-access-rule.md)). The original download is kept too, once per file, so pages can be rendered on demand ([D12](../tdr/D12-keep-originals-render-on-demand.md)). The access rule table comes in [T042](T042-file-access-rule.md).

## How

1. Add migrations for `files` and `file_pages` as in [data-model](../engineering/data-model.md#shared-file-cache).
2. Add the volume to docker compose for both `web` and `worker`.
3. Add a small storage module for writing and reading files on the volume.

## Acceptance criteria

- [x] Migrations create both tables. Migration `0003` creates `files` and `file_pages` and adds `jobs_file_id_fkey`; `tests/integration/test_file_store.py::test_migration_creates_both_tables` checks the columns, keys and foreign keys, and `test_downgrade_removes_the_tables_and_upgrade_restores_them` downgrades to `0002` and back. In docker compose, `migrate` leaves the database at `0003` with both tables (checked on a GitHub runner).
- [x] Both containers can read and write the volume in docker compose. Checked on a GitHub runner with `docker compose up -d --build`: the `worker` wrote `originals/from-worker.txt` with `FileStore`, `app` (uid 10001) read it and wrote `pages/from-app.txt`, and the `worker` (uid 10001, no `GIU_*` variables) read that back. `/data/files` on the `filestore` volume is owned by `app`. `tests/unit/test_file_store_volume.py` covers the storage module.
- [x] A file URL can be stored only once (unique constraint test). `tests/integration/test_file_store.py::test_a_file_url_is_stored_only_once` inserts the same URL twice and expects `files_url_key` to reject the second row.

## Blockers

None.

## Open questions

None.
