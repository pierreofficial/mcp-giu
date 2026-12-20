---
id: T080
title: Hide archive files that duplicate CMS files
status: In Review
milestone: M9
related_prds: [P09]
related_decisions: [D13, D06]
depends_on: [T079, T028, T043]
pr: "https://github.com/pierreofficial/mcp-giu/pull/167"
issue: 81
---

# T080: Hide archive files that duplicate CMS files

**Related:** [P09](../prd/P09-student-archive.md) (R8, R9), [D13](../tdr/D13-student-archive-import.md), [D06](../tdr/D06-shared-file-cache-access-rule.md)  
**Engineering:** [data-model: student archive](../engineering/data-model.md#student-archive), [data-model: shared file cache](../engineering/data-model.md#shared-file-cache)  
**Depends on:** [T079](T079-archive-processing.md), [T028](T028-file-store-tables.md), [T043](T043-full-text-index.md)

## What

Archive files that duplicate a CMS file are hidden, so the assistant gets the newer CMS copy and never an outdated archive copy of the same file.

## Why

Much of the owner's folder duplicates the CMS, and the CMS copy is newer. Archive files that duplicate a CMS file are hidden ([P09](../prd/P09-student-archive.md) R9, [D13](../tdr/D13-student-archive-import.md) point 6).

## How

1. Detect duplicates of CMS files in the shared file cache ([T028](T028-file-store-tables.md)) as decided in Q1.
2. Hide duplicates at the time and for the students decided in Q2.
3. Hidden archive files are not returned by `search_archive` ([T081](T081-search-archive-tool.md)) or by archive file reading ([T082](T082-archive-file-reading.md)).
4. Test with a synthetic archive file identical to a CMS file fixture in the shared cache, and one that differs.

## Acceptance criteria

- [x] An archive file that is a duplicate (by Q1) of a CMS file in the shared cache is not returned (test). An archive file with the same bytes as a CMS file under another name, and one whose text differs from a CMS file's only in spacing and case, are left out of archive search and are hidden (`is_hidden_duplicate`, `get_visible_archive_entry`): `tests/integration/test_archive_duplicates.py::test_duplicates_of_cms_files_are_hidden_and_others_returned`.
- [x] An archive file that is not a duplicate is still returned (test). A file with the CMS file's name but different content is still found and visible in the same test. Files with no text are never duplicates by text: `test_files_with_no_text_are_not_duplicates_by_text`. A CMS file is never hidden: `test_a_cms_file_is_never_a_hidden_duplicate`.
- [x] When the matching CMS file reaches the shared cache after the import, the archive file is handled as decided in Q2 (test). The check runs at query time with no per-student state. A CMS file with the same bytes that arrives after the import hides the archive copy at once, even before it is extracted. A CMS file with the same text hides it once it is `ready`: `test_a_cms_file_arriving_after_the_import_hides_the_archive_copy`.

Text is compared through a stored fingerprint, `files.text_sha256` (migration `0014`), computed in SQL by `store.files.page_text_sha256` when a file becomes `ready`. The migration backfills it with the same SQL: `test_migration_fills_the_same_fingerprint_as_the_worker`. The predicate `store.archive.cms_duplicate` is applied in `archive_page_matches` and is reusable by [T081](T081-search-archive-tool.md) and [T082](T082-archive-file-reading.md) ([data-model: student archive](../engineering/data-model.md#student-archive)).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How is a duplicate detected: content hash, file name or text similarity? Suggested: an exact content match (the same SHA-256 as a CMS file in the shared file cache), or the same extracted text after normalising whitespace and case. Not by file name, which often differs between the CMS and the folder, and no fuzzy similarity threshold. | Answered | Approved as suggested (owner, 2026-12-19): an exact content match (the same SHA-256 as a CMS file in the shared file cache), or the same extracted text after normalising whitespace and case. Not by file name, which often differs between the CMS and the folder, and no fuzzy similarity threshold. |
| Q2 | When, and for whom, is a duplicate hidden? Suggested: checked at search time, so an archive file is hidden as soon as a matching CMS file is in the shared cache, even if the CMS file arrives after the import; hidden for every student, since the CMS copy is newer. | Answered | Approved as suggested (owner, 2026-12-19): checked at search time, so an archive file is hidden as soon as a matching CMS file is in the shared cache, even if the CMS file arrives after the import; hidden for every student, since the CMS copy is newer. |
