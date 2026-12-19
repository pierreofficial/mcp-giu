---
id: T075
title: Archive storage tables
status: Ready
milestone: M9
related_prds: [P09, P08]
related_decisions: [D13, D05, D06, D12]
depends_on: [T004, T028]
pr: ""
issue: 76
---

# T075: Archive storage tables

**Related:** [P09](../prd/P09-student-archive.md) (R1–R5, R9), [P08](../prd/P08-privacy-and-trust.md), [D13](../tdr/D13-student-archive-import.md), [D05](../tdr/D05-postgres-storage-and-search.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)  
**Engineering:** [data-model: student archive](../engineering/data-model.md#student-archive), [data-model: shared file cache](../engineering/data-model.md#shared-file-cache)  
**Depends on:** [T004](T004-database-access-and-migrations.md), [T028](T028-file-store-tables.md)

## What

Add the Postgres tables that record student-archive files (path in the folder, course, kind, year or semester, content hash) and link each one to its processed text, so archive files can go through the shared pipeline and be searched.

## Why

The owner's folder is imported once into the hosted server and processed through the same pipeline as CMS files ([P09](../prd/P09-student-archive.md) R1–R2, [D13](../tdr/D13-student-archive-import.md)). Each file must carry its course mapping, category and year or semester (R4, R5, R7), and duplicates of CMS files must be detectable (R9). None of this has a table yet ([data-model](../engineering/data-model.md#student-archive)).

## How

1. Add an Alembic migration ([T004](T004-database-access-and-migrations.md)) for the archive tables in the shape decided in Q1.
2. Store, for each archive file: its relative path in the folder, its course mapping, `kind`, year or semester (values from [T076](T076-archive-manifest.md)), its content hash, and import and update times.
3. Link each archive file to its processed page text as decided in Q1, so the full-text index ([T043](T043-full-text-index.md)) covers it.
4. Implement removal of an archive file as decided in Q2.
5. The archive tables are shared, like the file cache: no `user_id` column ([data-model principles](../engineering/data-model.md#principles)).
6. Update [data-model](../engineering/data-model.md#student-archive) to match the migration (replace the "proposed" note with the decided shape) and the retention summary.
7. Test the migration upgrade and downgrade on the test Postgres.

## Acceptance criteria

- [ ] The migration creates the tables decided in Q1 and upgrades and downgrades cleanly on the test Postgres (test).
- [ ] An archive file can be stored with its path, course mapping, kind, year or semester and content hash, and linked to its page text (test).
- [ ] Removing an archive file follows Q2 (test).
- [ ] [data-model](../engineering/data-model.md#student-archive) matches the migration.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How are archive files stored next to the shared file cache? Suggested: reuse `files`, `file_pages` and `jobs`, so extraction, OCR, rendering and the full-text index work unchanged. Add a `source` column to `files` (`cms` or `archive`) and use a key like `archive:<sha256>` instead of the `/Uploads/...` URL. Add an `archive_entries` table with the archive metadata (relative path, course, kind, year or semester, content hash, imported and updated times) pointing to `files`. Keep originals once on the volume, as for CMS files ([D12](../tdr/D12-keep-originals-render-on-demand.md)). | Answered | Approved as suggested (owner, 2026-12-19): reuse `files`, `file_pages` and `jobs`, so extraction, OCR, rendering and the full-text index work unchanged. Add a `source` column to `files` (`cms` or `archive`) and use a key like `archive:<sha256>` instead of the `/Uploads/...` URL. Add an `archive_entries` table with the archive metadata (relative path, course, kind, year or semester, content hash, imported and updated times) pointing to `files`. Keep originals once on the volume, as for CMS files ([D12](../tdr/D12-keep-originals-render-on-demand.md)). |
| Q2 | What happens to an archive file that is no longer in the folder at re-import? Suggested: delete its archive entry, its page text, its page images and its kept original, so it disappears from search. | Answered | Approved as suggested (owner, 2026-12-19): delete its archive entry, its page text, its page images and its kept original, so it disappears from search. |
