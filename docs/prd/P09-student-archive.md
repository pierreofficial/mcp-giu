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
| R1 | Only the admin can import. The owner's local folder is imported **once into the hosted server, for all students**, not attached per student ([D13](../tdr/D13-student-archive-import.md)). The import is a CLI command the operator runs inside the server container against a copy of the folder on the volume; there is no web admin page ([T077](../tasks/T077-archive-import.md)) |
| R2 | Imported files are processed **once** through the same extraction, OCR and search pipeline used for CMS files, in the worker, and shared ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)). Importing and processing make no CMS request |
| R3 | Re-importing (at the end of each semester) processes only new or changed files ([T078](../tasks/T078-archive-incremental-reimport.md)) |
| R4 | Folder entries are mapped to CMS courses. A mapping file (`archive-map.yaml`) at the folder root maps each course folder to a course code as shown by `list_courses`, and sets the kind and the year or semester per folder. Unmapped folders are skipped and reported, never guessed; a file without a semester is labelled "semester unknown" ([T076](../tasks/T076-archive-manifest.md)) |
| R5 | Thesis and internship material go in **their own category**, separate from course material. The kinds are `exam`, `quiz`, `notes`, `course_material`, `thesis` and `internship`; `thesis` and `internship` have no course ([T076](../tasks/T076-archive-manifest.md)) |
| R6 | A tool `search_archive(query, course?, kind?)` returns **only relevant hits**, not whole files, so it doesn't waste tokens ([T081](../tasks/T081-search-archive-tool.md)) |
| R7 | Every hit is labelled **"student archive, may be outdated"**, with its year or semester |
| R8 | The tool description tells the AI to **prefer the CMS**, and to use the archive mainly for past exams and quizzes, or when the CMS has nothing |
| R9 | Archive files that **duplicate a CMS file are hidden** for every student: the same SHA-256 as a CMS file in the shared cache, or the same extracted text after normalising whitespace and case (not by name, no fuzzy threshold). This is checked at search time, so a file is hidden even if the CMS copy arrives after the import ([T080](../tasks/T080-archive-duplicate-hiding.md)) |
| R10 | Students can't upload or change archive content. The archive is read-only for them |
| R11 | M9 can start any time after M5 ([roadmap](../engineering/roadmap.md#m9-student-archive)) |
| R12 | A student sees archive content only for courses they have on the CMS, in any season. Thesis and internship material is visible to every connected student ([T081](../tasks/T081-search-archive-tool.md)) |
| R13 | `search_archive` returns 10 hits per page. `search` stays CMS-only and never returns archive hits ([T081](../tasks/T081-search-archive-tool.md)) |
| R14 | After a hit, `read_file` and `view_page` accept an `archiveId` (shown in each hit) instead of `contentId`, with the same chunking, page markers and on-demand rendering; the output starts with the archive label ([T082](../tasks/T082-archive-file-reading.md)) |
| R15 | Allowed file types are the same as for CMS files ([P04](P04-file-reading.md)): PDF, PPTX, DOCX, XLSX, plain text and code, images and ZIP. Other files are skipped and reported. Everything allowed is imported, including copies of CMS material (hidden by R9). The import refuses a folder above a configurable size limit (for example 10 GB) ([T077](../tasks/T077-archive-import.md)). Each file has the same 100 MB limit as a CMS download ([P04](P04-file-reading.md) R13, `MAX_DOWNLOAD_BYTES`): a larger file is skipped, with its size, and reported, on an import and a re-import (owner, 2026-12-20) |
| R16 | Re-import detects changes by SHA-256: a path-only change updates the metadata without reprocessing; a new hash is processed as a new file. A file no longer in the folder is removed with its entry, page text, page images and kept original ([T075](../tasks/T075-archive-storage.md), [T078](../tasks/T078-archive-incremental-reimport.md)) |
| R17 | The owner removes personal data (names, IDs, grades) from the folder before import. The importer doesn't scan file contents. The privacy page lists the archive as shared content ([P08](P08-privacy-and-trust.md), [T077](../tasks/T077-archive-import.md)) |

## Non-goals

- Per-student uploads or attachments (the alternative the owner rejected, [D13](../tdr/D13-student-archive-import.md)).
- Replacing or overriding CMS content. The CMS stays the primary source.
- Writing anything to the CMS.
- Semantic or embedding-based search (as in [P05](P05-search-and-sync.md)).

## Acceptance criteria

- [ ] An import of a synthetic test folder makes its past-exam text findable with `search_archive`, and no CMS request is made (M9).
- [x] Every `search_archive` hit shows "student archive, may be outdated" and its year or semester.
- [ ] A re-import with one changed file and one unchanged file processes only the changed file.
- [x] An archive file identical to a CMS file in the shared cache is not returned.
- [x] Thesis and internship files carry their own category and can be filtered with `kind`.
- [ ] A student can't import or change archive content.

## Open questions

None open.

### Decided (2026-12-19)

The owner approved every suggested answer. Each is recorded in its task.

| Question | Decision |
|---|---|
| Storage next to the shared file cache, and removal | Reuse `files`, `file_pages` and `jobs` with a `source` column and an `archive:<sha256>` key; an `archive_entries` table; originals kept once. Removal deletes the entry, text, images and original ([T075](../tasks/T075-archive-storage.md)) |
| Course mapping, year or semester, kinds | `archive-map.yaml` per folder; "semester unknown" when missing; six kinds (R4, R5, [T076](../tasks/T076-archive-manifest.md)) |
| Import mechanism, file types, size, CMS duplicates, personal data | CLI command in the container; P04 types; configurable folder limit, and the 100 MB per-file limit of P04 R13 (owner, 2026-12-20); everything imported; owner removes personal data (R1, R15, R17, [T077](../tasks/T077-archive-import.md)) |
| Change detection on re-import | SHA-256 (R16, [T078](../tasks/T078-archive-incremental-reimport.md)) |
| Duplicate detection and timing | Hash or normalised text, at search time, for everyone (R9, [T080](../tasks/T080-archive-duplicate-hiding.md)) |
| Visibility, hits per page, `search`, course matching | Own courses in any season, thesis and internship for all; 10 hits; `search` CMS-only; `course` resolved like other tools then through the mapping, ambiguous names return candidates (R12, R13, [T081](../tasks/T081-search-archive-tool.md)) |
| Reading archive files after a hit | `archiveId` in `read_file` and `view_page` (R14, [T082](../tasks/T082-archive-file-reading.md)) |

## Related

- TDRs: [D13](../tdr/D13-student-archive-import.md), [D05](../tdr/D05-postgres-storage-and-search.md), [D06](../tdr/D06-shared-file-cache-access-rule.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)
- PRDs: [P04](P04-file-reading.md), [P05](P05-search-and-sync.md), [P08](P08-privacy-and-trust.md)
- Engineering: [architecture](../engineering/architecture.md#student-archive-flow), [data-model](../engineering/data-model.md#student-archive), [security](../engineering/security.md#student-archive), [design-system](../engineering/design-system.md#student-archive-hits)
- Milestone: M9 (tasks [T075](../tasks/T075-archive-storage.md) to [T082](../tasks/T082-archive-file-reading.md))
