---
id: T028
title: Shared file store tables and image volume
status: In Progress
milestone: M4
related_prds: [P04]
related_decisions: [D05, D06, D12]
depends_on: [T004]
pr: ""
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

- [ ] Migrations create both tables.
- [ ] Both containers can read and write the volume in docker compose.
- [ ] A file URL can be stored only once (unique constraint test).

## Blockers

None.

## Open questions

None.
