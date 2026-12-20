---
id: T076
title: Archive course mapping, kind and semester
status: Done
milestone: M9
related_prds: [P09]
related_decisions: [D13]
depends_on: [T075]
pr: "https://github.com/pierreofficial/mcp-giu/pull/138"
issue: 77
---

# T076: Archive course mapping, kind and semester

**Related:** [P09](../prd/P09-student-archive.md) (R4, R5, R7), [D13](../tdr/D13-student-archive-import.md)  
**Engineering:** [data-model: student archive](../engineering/data-model.md#student-archive), [architecture: student archive flow](../engineering/architecture.md#student-archive-flow)  
**Depends on:** [T075](T075-archive-storage.md)

## What

Work out, for every entry in the owner's folder, which CMS course it belongs to, its year or semester, and its kind (with thesis and internship material in their own category), so every imported file carries these labels.

## Why

Folder entries are mapped to CMS courses, thesis and internship material form their own category, and every `search_archive` hit shows its year or semester ([P09](../prd/P09-student-archive.md) R4, R5, R7, [D13](../tdr/D13-student-archive-import.md) point 4). The way to do this from a folder is not decided.

## How

1. Read the mapping in the form decided in Q1.
2. Map each folder entry to a CMS course as decided in Q1. Handle entries that can't be mapped as decided in Q1, and list them in the import report.
3. Find each file's year or semester as decided in Q2.
4. Set each file's `kind` as decided in Q3, with thesis and internship material in their own category (R5).
5. Return the mapping to the import ([T077](T077-archive-import.md)), which stores it in the archive tables ([T075](T075-archive-storage.md)).
6. Test with a synthetic folder tree (generated files, public course codes only).

## Acceptance criteria

- [x] A synthetic folder tree is mapped to courses, years or semesters and kinds as decided in Q1–Q3 (test). `giu_cms_mcp.archive.mapping` reads `archive-map.yaml` at the folder root (`load_archive_map`); each top-level folder maps to a course code as shown by `list_courses`, a kind and an optional semester. `tests/unit/test_archive_mapping.py::test_a_synthetic_tree_gets_courses_kinds_and_semesters` maps a generated tree (public course codes only), including nested files and a folder without a semester (`None`, shown as "semester unknown" by `semester_label`). `test_every_bad_entry_is_named_in_one_error`, `test_invalid_files_are_rejected`, `test_a_missing_mapping_file_is_an_error` and `test_anchors_and_merge_keys_work_without_counting_as_duplicates` cover validation: every bad entry is named (unknown kind or field, missing kind, bad semester, non-text folder name, key given twice, invalid YAML, unsafe YAML tags).
- [x] Thesis and internship entries get their own category (test). `test_thesis_and_internship_get_their_own_category_without_a_course` checks that `thesis` and `internship` folders map with no course, and that the file is refused when a thesis or internship entry has a course or another kind has none (the same rule as `upsert_archive_entry`, [T075](T075-archive-storage.md)).
- [x] An entry that can't be mapped is handled as decided in Q1 and listed in the import report (test). `test_unmapped_entries_are_skipped_and_listed_in_the_report` checks that files in a folder not in the map, and files directly at the root, are unmapped (`ArchiveMap.lookup` returns `None`), that near matches of a mapped name (other case, missing space) are not guessed, and that `ArchiveMap.map_paths(...).report_lines()` lists every unmapped path for the [T077](T077-archive-import.md) import report. `test_map_entries_with_no_files_are_reported` lists map entries that match no folder. `test_paths_outside_the_folder_are_refused` covers invalid paths.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How are folder entries mapped to CMS courses? Suggested: a small mapping file (for example `archive-map.yaml`) at the folder root, written by the owner, maps each top-level course folder to a course code as shown by `list_courses` (for example `CSEN 401`), not to a numeric `courseId`. Folders not in the file are skipped and listed in the import report; nothing is guessed from folder names. | Answered | Approved as suggested (owner, 2026-12-19): a small mapping file (for example `archive-map.yaml`) at the folder root, written by the owner, maps each top-level course folder to a course code as shown by `list_courses` (for example `CSEN 401`), not to a numeric `courseId`. Folders not in the file are skipped and listed in the import report; nothing is guessed from folder names. |
| Q2 | How is a file's year or semester found? Suggested: set per folder in the same mapping file (for example `semester: Spring 2025`). Files without one are labelled "semester unknown". | Answered | Approved as suggested (owner, 2026-12-19): set per folder in the same mapping file (for example `semester: Spring 2025`). Files without one are labelled "semester unknown". |
| Q3 | Which `kind` values exist, and how is a file's kind set? Suggested: `exam` (midterm and final), `quiz`, `notes`, `course_material` (semester content), `thesis` and `internship`, set per folder in the mapping file. `thesis` and `internship` have no course. | Answered | Approved as suggested (owner, 2026-12-19): `exam` (midterm and final), `quiz`, `notes`, `course_material` (semester content), `thesis` and `internship`, set per folder in the mapping file. `thesis` and `internship` have no course. |
