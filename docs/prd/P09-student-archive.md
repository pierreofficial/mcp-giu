---
id: P09
title: Student archive
status: Approved
last_updated: 2026-12-19
owner: pierreofficial
related_tdrs: [D05, D06, D07, D09, D13]
supersedes: null
superseded_by: null
---

# P09: Student archive

## Problem

The material students need most before an exam is often **not on the CMS**: past quizzes and past midterm and final exams. The project owner keeps a local folder with this material, along with semester content (for example semesters 5 and 6), Bachelor thesis and internship material, and lecture notes for some courses. Today the only way to use it with an assistant is to upload files into each chat, which wastes tokens and works only for the owner.

Much of the folder duplicates the CMS, and the CMS copy is newer. The assistant must never prefer an outdated archive copy over the CMS.

## Users

- **All students:** use the archive through their assistant, mainly for past exams and quizzes.
- **The owner (admin):** imports the folder once and re-imports it at the end of each semester. The owner consents to sharing the folder with the service's students.

## User stories

1. As a student preparing for the CSEN 401 midterm, I ask "Show me past midterm questions on recursion" and the assistant searches the archive. Each hit says it comes from the student archive, may be outdated, and which year or semester it is from.
2. As a student, I ask "Summarise the Week 5 lecture" and the assistant reads the CMS copy, not an older copy from the archive.
3. As a student, I ask "Is there a past quiz on pipelining?" for a course where the CMS has nothing like it, and the assistant finds a quiz in the archive.
4. As a student writing my Bachelor thesis, I ask for examples of how a thesis is structured, and the assistant searches the thesis category.
5. As the owner, at the end of a semester I re-import my folder and only new or changed files are processed.

## Requirements

| # | Requirement |
|---|---|
| R1 | Only the admin can import. The owner's local folder is imported **once into the hosted server, for all students**, not attached per student ([D13](../tdr/D13-student-archive-import.md)). The import mechanism is open ([T077](../tasks/T077-archive-import.md) Q1) |
| R2 | Imported files are processed **once** through the same extraction, OCR and search pipeline used for CMS files, in the worker, and shared ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)). Importing and processing make no CMS request |
| R3 | Re-importing (at the end of each semester) processes only new or changed files ([T078](../tasks/T078-archive-incremental-reimport.md)) |
| R4 | Folder entries are mapped to CMS courses. Each archive file carries its year or semester ([T076](../tasks/T076-archive-manifest.md)) |
| R5 | Thesis and internship material go in **their own category**, separate from course material ([T076](../tasks/T076-archive-manifest.md)) |
| R6 | A tool `search_archive(query, course?, kind?)` returns **only relevant hits**, not whole files, so it doesn't waste tokens ([T081](../tasks/T081-search-archive-tool.md)) |
| R7 | Every hit is labelled **"student archive, may be outdated"**, with its year or semester |
| R8 | The tool description tells the AI to **prefer the CMS**, and to use the archive mainly for past exams and quizzes, or when the CMS has nothing |
| R9 | Archive files that **duplicate a CMS file are hidden** ([T080](../tasks/T080-archive-duplicate-hiding.md)) |
| R10 | Students can't upload or change archive content. The archive is read-only for them |
| R11 | M9 can start any time after M5 ([roadmap](../engineering/roadmap.md#m9-student-archive)) |

## Non-goals

- Per-student uploads or attachments (the alternative the owner rejected, [D13](../tdr/D13-student-archive-import.md)).
- Replacing or overriding CMS content. The CMS stays the primary source.
- Writing anything to the CMS.
- Semantic or embedding-based search (as in [P05](P05-search-and-sync.md)).

## Acceptance criteria

- [ ] An import of a synthetic test folder makes its past-exam text findable with `search_archive`, and no CMS request is made (M9).
- [ ] Every `search_archive` hit shows "student archive, may be outdated" and its year or semester.
- [ ] A re-import with one changed file and one unchanged file processes only the changed file.
- [ ] An archive file identical to a CMS file in the shared cache is not returned.
- [ ] Thesis and internship files carry their own category and can be filtered with `kind`.
- [ ] A student can't import or change archive content.

## Open questions

Each question is asked, with a suggested answer, in the task that needs it. The tasks stay `Blocked` until they are answered.

| Question | Owner / when to decide |
|---|---|
| How archive files are stored next to the shared file cache, and what happens to files removed from the folder | Before M9, [T075](../tasks/T075-archive-storage.md) Q1–Q2 |
| How folder entries map to CMS courses, how the year or semester is found, and which `kind` values exist | Before M9, [T076](../tasks/T076-archive-manifest.md) Q1–Q3 |
| Import mechanism (CLI command or admin upload page), allowed file types, expected size, whether CMS duplicates are imported at all, personal data in archive files | Before M9, [T077](../tasks/T077-archive-import.md) Q1–Q5 |
| How a changed file is detected on re-import | Before M9, [T078](../tasks/T078-archive-incremental-reimport.md) Q1 |
| How duplicates of CMS files are detected, and when they are hidden | Before M9, [T080](../tasks/T080-archive-duplicate-hiding.md) Q1–Q2 |
| Which students see which archive content; hits per page; whether `search` also covers the archive; how `course` is matched | Before M9, [T081](../tasks/T081-search-archive-tool.md) Q1–Q4 |
| Whether the AI can read a whole archive file or view a page after a hit | Before M9, [T082](../tasks/T082-archive-file-reading.md) Q1 |

## Related

- TDRs: [D13](../tdr/D13-student-archive-import.md), [D05](../tdr/D05-postgres-storage-and-search.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)
- PRDs: [P04](P04-file-reading.md), [P05](P05-search-and-sync.md), [P08](P08-privacy-and-trust.md)
- Engineering: [architecture](../engineering/architecture.md#student-archive-flow), [data-model](../engineering/data-model.md#student-archive), [security](../engineering/security.md#student-archive), [design-system](../engineering/design-system.md#student-archive-hits)
- Milestone: M9 (tasks [T075](../tasks/T075-archive-storage.md) to [T082](../tasks/T082-archive-file-reading.md))
