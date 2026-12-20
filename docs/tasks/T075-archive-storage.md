---
id: T075
title: Archive storage tables
status: Done
milestone: M9
related_prds: [P09, P08]
related_decisions: [D13, D05, D06, D12]
depends_on: [T004, T028]
pr: "https://github.com/pierreofficial/mcp-giu/pull/137"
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

- [x] The migration creates the tables decided in Q1 and upgrades and downgrades cleanly on the test Postgres (test). Migration `0008` adds `files.source` (`cms` by default, or `archive`; checks `files_source_check` and `files_source_url_check`) and creates `archive_entries` (no `user_id`). `tests/integration/test_archive_store.py::test_migration_adds_source_and_the_archive_table` checks the columns, foreign key, unique key and indexes; `test_downgrade_removes_the_archive_and_upgrade_restores_it` downgrades to `0007` (archive rows go, CMS rows stay) and upgrades back; `test_a_cms_insert_without_source_is_a_cms_file` and `test_source_and_key_must_agree` cover the `files` change. `tests/integration/test_file_store.py::test_downgrade_removes_the_tables_and_upgrade_restores_them` still downgrades through `0008` to `0002` and back. Run on Postgres 18.
- [x] An archive file can be stored with its path, course mapping, kind, year or semester and content hash, and linked to its page text (test). `test_an_archive_file_is_stored_with_its_mapping_and_linked_to_its_pages` stores a file with `get_or_create_archive_file` and `upsert_archive_entry` (key `archive:<sha256>`, `source = 'archive'`) and reads its page text through `archive_entries.file_id`. `test_thesis_and_internship_entries_have_no_course`, `test_the_store_refuses_an_invalid_mapping`, `test_the_database_refuses_an_invalid_entry`, `test_identical_content_is_one_file_with_two_entries`, `test_upsert_updates_the_mapping_and_keeps_id_and_imported_at`, `test_upsert_refuses_other_content_at_the_same_path`, `test_upsert_needs_the_file_first` and `test_a_moved_file_keeps_its_entry_and_file` cover the helpers [T077](T077-archive-import.md) and [T078](T078-archive-incremental-reimport.md) use.
- [x] Removing an archive file follows Q2 (test). `test_removing_an_archive_file_deletes_entry_text_images_and_original` checks that `remove_archive_entry` deletes the entry, the `files` row, its jobs, its page text, its page images and its kept original, and leaves another archive file alone. `test_removing_one_copy_keeps_the_file_for_the_other`, `test_removal_keeps_an_original_shared_with_a_cms_file` and `test_removal_tolerates_missing_and_undeletable_volume_files` cover shared content, a shared original and volume errors; `tests/unit/test_file_store_volume.py` covers the new `FileStore.delete`.
- [x] [data-model](../engineering/data-model.md#student-archive) matches the migration: `files.source`, the `archive_entries` columns, keys, checks and indexes, removal, and the retention summary.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How are archive files stored next to the shared file cache? Suggested: reuse `files`, `file_pages` and `jobs`, so extraction, OCR, rendering and the full-text index work unchanged. Add a `source` column to `files` (`cms` or `archive`) and use a key like `archive:<sha256>` instead of the `/Uploads/...` URL. Add an `archive_entries` table with the archive metadata (relative path, course, kind, year or semester, content hash, imported and updated times) pointing to `files`. Keep originals once on the volume, as for CMS files ([D12](../tdr/D12-keep-originals-render-on-demand.md)). | Answered | Approved as suggested (owner, 2026-12-19): reuse `files`, `file_pages` and `jobs`, so extraction, OCR, rendering and the full-text index work unchanged. Add a `source` column to `files` (`cms` or `archive`) and use a key like `archive:<sha256>` instead of the `/Uploads/...` URL. Add an `archive_entries` table with the archive metadata (relative path, course, kind, year or semester, content hash, imported and updated times) pointing to `files`. Keep originals once on the volume, as for CMS files ([D12](../tdr/D12-keep-originals-render-on-demand.md)). |
| Q2 | What happens to an archive file that is no longer in the folder at re-import? Suggested: delete its archive entry, its page text, its page images and its kept original, so it disappears from search. | Answered | Approved as suggested (owner, 2026-12-19): delete its archive entry, its page text, its page images and its kept original, so it disappears from search. |
