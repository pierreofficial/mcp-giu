---
id: T076
title: Archive course mapping, kind and semester
status: Ready
milestone: M9
related_prds: [P09]
related_decisions: [D13]
depends_on: [T075]
pr: ""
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

- [ ] A synthetic folder tree is mapped to courses, years or semesters and kinds as decided in Q1–Q3 (test).
- [ ] Thesis and internship entries get their own category (test).
- [ ] An entry that can't be mapped is handled as decided in Q1 and listed in the import report (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How are folder entries mapped to CMS courses? Suggested: a small mapping file (for example `archive-map.yaml`) at the folder root, written by the owner, maps each top-level course folder to a course code as shown by `list_courses` (for example `CSEN 401`), not to a numeric `courseId`. Folders not in the file are skipped and listed in the import report; nothing is guessed from folder names. | Answered | Approved as suggested (owner, 2026-12-19): a small mapping file (for example `archive-map.yaml`) at the folder root, written by the owner, maps each top-level course folder to a course code as shown by `list_courses` (for example `CSEN 401`), not to a numeric `courseId`. Folders not in the file are skipped and listed in the import report; nothing is guessed from folder names. |
| Q2 | How is a file's year or semester found? Suggested: set per folder in the same mapping file (for example `semester: Spring 2025`). Files without one are labelled "semester unknown". | Answered | Approved as suggested (owner, 2026-12-19): set per folder in the same mapping file (for example `semester: Spring 2025`). Files without one are labelled "semester unknown". |
| Q3 | Which `kind` values exist, and how is a file's kind set? Suggested: `exam` (midterm and final), `quiz`, `notes`, `course_material` (semester content), `thesis` and `internship`, set per folder in the mapping file. `thesis` and `internship` have no course. | Answered | Approved as suggested (owner, 2026-12-19): `exam` (midterm and final), `quiz`, `notes`, `course_material` (semester content), `thesis` and `internship`, set per folder in the mapping file. `thesis` and `internship` have no course. |
