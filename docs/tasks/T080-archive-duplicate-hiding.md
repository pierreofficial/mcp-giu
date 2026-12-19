---
id: T080
title: Hide archive files that duplicate CMS files
status: Ready
milestone: M9
related_prds: [P09]
related_decisions: [D13, D06]
depends_on: [T079, T028, T043]
pr: ""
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

- [ ] An archive file that is a duplicate (by Q1) of a CMS file in the shared cache is not returned (test).
- [ ] An archive file that is not a duplicate is still returned (test).
- [ ] When the matching CMS file reaches the shared cache after the import, the archive file is handled as decided in Q2 (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How is a duplicate detected: content hash, file name or text similarity? Suggested: an exact content match (the same SHA-256 as a CMS file in the shared file cache), or the same extracted text after normalising whitespace and case. Not by file name, which often differs between the CMS and the folder, and no fuzzy similarity threshold. | Answered | Approved as suggested (owner, 2026-12-19): an exact content match (the same SHA-256 as a CMS file in the shared file cache), or the same extracted text after normalising whitespace and case. Not by file name, which often differs between the CMS and the folder, and no fuzzy similarity threshold. |
| Q2 | When, and for whom, is a duplicate hidden? Suggested: checked at search time, so an archive file is hidden as soon as a matching CMS file is in the shared cache, even if the CMS file arrives after the import; hidden for every student, since the CMS copy is newer. | Answered | Approved as suggested (owner, 2026-12-19): checked at search time, so an archive file is hidden as soon as a matching CMS file is in the shared cache, even if the CMS file arrives after the import; hidden for every student, since the CMS copy is newer. |
