---
id: T077
title: Admin archive import
status: Done
milestone: M9
related_prds: [P09, P08]
related_decisions: [D13, D09, D12]
depends_on: [T075, T076, T027]
pr: "https://github.com/pierreofficial/mcp-giu/pull/141"
issue: 78
---

# T077: Admin archive import

**Related:** [P09](../prd/P09-student-archive.md) (R1, R2, R10), [P08](../prd/P08-privacy-and-trust.md), [D13](../tdr/D13-student-archive-import.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md), [D12](../tdr/D12-keep-originals-render-on-demand.md)  
**Engineering:** [architecture: student archive flow](../engineering/architecture.md#student-archive-flow), [security: student archive](../engineering/security.md#student-archive), [operations: student archive import](../engineering/operations.md#student-archive-import)  
**Depends on:** [T075](T075-archive-storage.md), [T076](T076-archive-manifest.md), [T027](T027-job-table-and-worker.md)

## What

An admin-only import that brings the owner's folder into the hosted server once: it stores each accepted file once, records its archive entry with the course, kind and year or semester from [T076](T076-archive-manifest.md), queues it for processing, and reports what was imported, skipped or unmapped.

## Why

The owner chose to import the folder once into the hosted server for all students, rather than per-student attachments, and only the admin can import ([P09](../prd/P09-student-archive.md) R1, R10, [D13](../tdr/D13-student-archive-import.md) point 1). Processing reuses the shared pipeline (R2).

## How

1. Provide the import through the mechanism decided in Q1, reachable only by the admin. Students can't reach it (R10).
2. Walk the folder and accept only the file types decided in Q2. Skip other files and list them in the import report.
3. Enforce the size limit decided in Q3, and the per-file limit decided in Q6.
4. Import or skip lecture notes and semester content that duplicate the CMS, as decided in Q4.
5. For each accepted file: store the original once as decided in [T075](T075-archive-storage.md) Q1, create its archive entry with the [T076](T076-archive-manifest.md) mapping, and queue an `extract` job ([T027](T027-job-table-and-worker.md)). The import makes no CMS request and uses no student credentials ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)).
6. Follow the personal-data rule decided in Q5, and update [P08](../prd/P08-privacy-and-trust.md) and the privacy page text to match.
7. Print an import report: counts and paths of imported, skipped (with the reason) and unmapped files.
8. Test with a synthetic folder of generated files (no real exams).

## Acceptance criteria

- [x] Only the admin can run the import, through the mechanism decided in Q1; a student connection can't reach it (test). The import is the `mcp-giu archive import <folder>` command run inside the server container; no MCP tool or web route reaches it: `tests/unit/test_archive_import_cli.py::test_no_mcp_tool_reaches_the_import`, `test_only_the_cli_entry_point_imports_the_importer`, `test_cli_runs_the_import`, `test_cli_rejects_an_incomplete_archive_command`.
- [x] Importing a synthetic folder stores each accepted file once, records its course, kind and year or semester, and queues one `extract` job per file (test). Identical files share one stored original and one job: `tests/integration/test_archive_import.py::test_import_stores_each_file_once_with_its_mapping_and_one_job`, `test_running_again_queues_nothing_and_reports_unchanged`.
- [x] Files of types not allowed by Q2 are skipped and listed in the import report (test): `tests/integration/test_archive_import.py::test_unsupported_types_are_skipped_and_listed_in_the_report`, `test_report_lists_imported_and_unmapped_files_with_counts`; `tests/unit/test_archive_import_cli.py::test_scan_accepts_the_p04_types`, `test_scan_skips_other_types_with_the_reason`.
- [x] A folder over the limit decided in Q3 is handled as decided in Q3 (test). It is refused with the total size, and nothing is stored (`GIU_ARCHIVE_MAX_GB`, default 10): `tests/integration/test_archive_import.py::test_folder_over_the_limit_is_refused_and_nothing_is_stored`; `tests/unit/test_archive_import_cli.py::test_folder_over_the_limit_is_refused_before_anything_is_stored`, `test_settings_default_to_a_10_gb_limit`.
- [x] A file over the per-file limit decided in Q6 is skipped with its size and the limit, and listed in the report; it is not hashed, copied or queued, and a file at the limit is imported (test): `tests/integration/test_archive_import.py::test_a_file_over_the_per_file_limit_is_skipped_before_it_is_stored`, `test_cli_reads_the_per_file_limit_from_max_download_bytes`; `tests/unit/test_archive_import_cli.py::test_the_per_file_limit_is_max_download_bytes_like_cms_downloads`. On a re-import too, and an entry already at that path keeps its old version: `tests/integration/test_archive_reimport.py::test_a_reimport_skips_files_over_the_per_file_limit_and_keeps_old_versions`.
- [x] CMS-duplicate lecture notes and semester content are handled as decided in Q4 (test). They are imported and queued like other kinds: `tests/integration/test_archive_import.py::test_notes_and_course_material_are_imported_like_other_kinds`.
- [x] The import makes no CMS request (test with the CMS client set to fail on any call): `tests/integration/test_archive_import.py::test_cli_import_makes_no_cms_request`; `tests/unit/test_archive_import_cli.py::test_import_command_does_not_load_the_cms_client`, `test_import_source_has_no_path_to_the_cms_client_or_credentials`, `test_import_settings_do_not_read_the_cms_credentials`.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which import mechanism: a CLI command or an admin upload page? Suggested: a CLI command (for example `giu-cms-mcp archive import <folder>`) that the operator runs inside the server container against a copy of the folder on the volume. No web admin page, so there is no new login or public endpoint to protect. | Answered | Approved as suggested (owner, 2026-12-19): a CLI command (for example `giu-cms-mcp archive import <folder>`) that the operator runs inside the server container against a copy of the folder on the volume. No web admin page, so there is no new login or public endpoint to protect. |
| Q2 | Which file types are allowed? Suggested: the same types as CMS file reading ([P04](../prd/P04-file-reading.md)): PDF, PPTX, DOCX, XLSX, plain text and code, images and ZIP. Other files are skipped and listed in the import report. | Answered | Approved as suggested (owner, 2026-12-19): the same types as CMS file reading ([P04](../prd/P04-file-reading.md)): PDF, PPTX, DOCX, XLSX, plain text and code, images and ZIP. Other files are skipped and listed in the import report. |
| Q3 | How large is the folder (total size and file count), and what limit should the import enforce? Suggested: the owner reports the current size; the import refuses a folder above a configurable limit (for example 10 GB) and reports the total size; storage is watched as in [operations](../engineering/operations.md#monitoring). | Answered | Approved as suggested (owner, 2026-12-19): the owner reports the current size; the import refuses a folder above a configurable limit (for example 10 GB) and reports the total size; storage is watched as in [operations](../engineering/operations.md#monitoring). |
| Q4 | Are lecture notes and semester content that duplicate the CMS imported at all? Suggested: yes, import them; duplicates of CMS files are hidden by [T080](T080-archive-duplicate-hiding.md), so copies of material that is no longer on the CMS stay usable. | Answered | Approved as suggested (owner, 2026-12-19): yes, import them; duplicates of CMS files are hidden by [T080](T080-archive-duplicate-hiding.md), so copies of material that is no longer on the CMS stay usable. |
| Q5 | Archive files may contain personal data (names, student IDs or grades on graded exams; thesis and internship details). How is this handled? Suggested: the owner removes it before import; the importer doesn't scan file contents; the privacy page lists the archive as shared content. | Answered | Approved as suggested (owner, 2026-12-19): the owner removes it before import; the importer doesn't scan file contents; the privacy page lists the archive as shared content. |
| Q6 | Is there a limit per archive file? Only the folder total was limited (Q3), and the worker reads each whole original into memory. | Answered | Owner, 2026-12-20: the same per-file limit as CMS downloads ([P04](../prd/P04-file-reading.md) R13): 100 MB, the `MAX_DOWNLOAD_BYTES` setting (no new variable). A larger file is skipped at import time, before it is hashed, copied or queued, and listed under "Skipped" with its size and the limit; a re-import ([T078](T078-archive-incremental-reimport.md)) does the same, and an entry already imported at that path is kept as it was. |
