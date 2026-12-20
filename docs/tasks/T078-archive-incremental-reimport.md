---
id: T078
title: Incremental archive re-import
status: Done
milestone: M9
related_prds: [P09]
related_decisions: [D13]
depends_on: [T077]
pr: "https://github.com/pierreofficial/mcp-giu/pull/142"
issue: 79
---

# T078: Incremental archive re-import

**Related:** [P09](../prd/P09-student-archive.md) (R3), [D13](../tdr/D13-student-archive-import.md)  
**Engineering:** [architecture: student archive flow](../engineering/architecture.md#student-archive-flow), [operations: student archive import](../engineering/operations.md#student-archive-import)  
**Depends on:** [T077](T077-archive-import.md)

## What

Re-running the import at the end of a semester processes only new or changed files. Unchanged files are skipped, and files that are no longer in the folder are handled as decided in [T075](T075-archive-storage.md) Q2.

## Why

The owner re-imports the folder at the end of each semester, and only new or changed files may be processed ([P09](../prd/P09-student-archive.md) R3, [D13](../tdr/D13-student-archive-import.md) point 3).

## How

1. Compare each file in the folder with the existing archive entries, using the method decided in Q1.
2. Skip unchanged files: no new original and no job.
3. Store and queue new or changed files as in [T077](T077-archive-import.md).
4. Handle a file whose path changed but whose content didn't, as decided in Q1.
5. Handle files no longer in the folder as decided in [T075](T075-archive-storage.md) Q2.
6. Add counts of new, changed, unchanged and removed files to the import report.
7. Test with a synthetic folder imported twice.

## Acceptance criteria

- [x] A re-import of a synthetic folder with one unchanged, one changed, one new and one removed file queues jobs only for the changed and new files (test): `tests/integration/test_archive_reimport.py::test_reimport_queues_jobs_only_for_changed_and_new_files`; running again with nothing changed queues nothing: `tests/integration/test_archive_import.py::test_running_again_queues_nothing_and_reports_unchanged`. New files are imported before old versions are removed, so content still in the folder at another path is not processed again: `test_old_version_kept_at_a_new_path_is_not_processed_again`.
- [x] The removed file is handled as decided in [T075](T075-archive-storage.md) Q2 (test). Its entry, file row, jobs, page text, page images and original are deleted, and so is the old version of a changed file (Q1): `tests/integration/test_archive_reimport.py::test_removed_and_replaced_files_lose_entry_text_images_and_original`. Content another path still has is kept: `test_copies_move_one_by_one_and_keep_shared_content`. A volume file that can't be deleted is listed in the report: `test_a_failed_volume_deletion_is_shown_in_the_report`. Files that are still in the folder are never removed: `test_files_of_a_folder_dropped_from_the_map_are_kept_and_reported`, `test_files_in_an_unreadable_folder_are_not_removed`. A file over the per-file limit ([T077](T077-archive-import.md) Q6, owner 2026-12-20) is skipped and reported on a re-import too, and the version imported before at its path is kept: `test_a_reimport_skips_files_over_the_per_file_limit_and_keeps_old_versions`.
- [x] A moved file with unchanged content is handled as decided in Q1 (test). It keeps its entry id, file and pages, gets the new path and mapping, and queues no job: `tests/integration/test_archive_reimport.py::test_a_moved_file_keeps_its_entry_and_is_not_processed_again`, `test_a_move_and_a_removal_together`, `test_copies_move_one_by_one_and_keep_shared_content`. Unchanged files follow a changed map without processing: `test_unchanged_files_follow_a_changed_map_without_processing`.
- [x] The import report shows the new, changed, unchanged and removed counts, and the moved ones: `tests/integration/test_archive_reimport.py::test_report_shows_new_changed_unchanged_and_removed_counts`, `test_a_moved_file_keeps_its_entry_and_is_not_processed_again`; the report is in [operations: student archive import](../engineering/operations.md#student-archive-import).
- [x] An empty or partial copy of the folder can't silently delete the archive (Q2). `--dry-run` prints the plan and changes nothing: `tests/integration/test_archive_import_guard.py::test_dry_run_changes_nothing_and_prints_the_plan`, `test_dry_run_of_a_first_import_stores_nothing`. Over the deletion limits the import asks on a terminal and is refused otherwise, changing nothing: `test_over_the_percentage_without_a_terminal_is_refused`, `test_over_the_file_count_without_a_terminal_is_refused`, `test_on_a_terminal_yes_imports`, `test_on_a_terminal_anything_else_changes_nothing`; `--yes` goes on: `test_yes_imports_over_the_limits`; below the limits there is no question: `test_below_the_limits_the_import_runs_without_asking`. The limits' settings: `tests/unit/test_archive_import_cli.py::test_deletion_limits_default_to_20_percent_or_50_files` and the tests after it.

## Blockers

None. The questions it waited for were answered on 2026-12-19.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How is a new or changed file detected? Suggested: by the SHA-256 of its content. The same hash as an existing entry means unchanged; if only the path changed, update the path and mapping without reprocessing. A new hash is processed as a new file, and the old version at that path is treated as removed ([T075](T075-archive-storage.md) Q2). | Answered | Approved as suggested (owner, 2026-12-19): by the SHA-256 of its content. The same hash as an existing entry means unchanged; if only the path changed, update the path and mapping without reprocessing. A new hash is processed as a new file, and the old version at that path is treated as removed ([T075](T075-archive-storage.md) Q2). |
| Q2 | An empty or partial folder with a valid map deletes every entry missing from it. How is that guarded? | Answered | Owner, 2026-12-20: add `--dry-run`, which prints the plan and changes nothing; and ask for confirmation when the import would delete more than 20% of the existing entries or more than 50 files (both configurable by flag or `GIU_ARCHIVE_MAX_DELETE_*` on the `app` container). On a terminal it asks y/N; otherwise it is refused unless `--yes` is given. A refusal changes nothing. Deletions count the removed entries and the old versions of changed files ([operations](../engineering/operations.md#student-archive-import)). |
