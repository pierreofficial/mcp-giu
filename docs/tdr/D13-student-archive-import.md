---
id: D13
title: Student archive imported once into the shared pipeline
status: Accepted
date: 2026-12-19
deciders: pierreofficial
related_prds: [P09, P05, P08]
supersedes: null
superseded_by: null
---

# D13: Student archive imported once into the shared pipeline

## Context

The owner has a local folder with past exams and quizzes (not on the CMS), semester content, lecture notes, and Bachelor thesis and internship material ([P09](../prd/P09-student-archive.md)). Students should be able to use it through their assistant without wasting tokens, and the assistant must never prefer an outdated archive copy over the CMS.

The server already has a shared file cache processed once per file ([D06](D06-shared-file-cache-access-rule.md)), a worker pipeline for extraction and OCR with no credentials ([D07](D07-hybrid-file-reading-libreoffice.md), [D09](D09-web-owns-cms-worker-has-no-credentials.md)), and Postgres full-text search ([D05](D05-postgres-storage-and-search.md)).

The owner decided this on 2026-12-19 ("option 1").

## Decision

1. **Admin-only import, once, for all students.** The admin imports the owner's folder into the hosted server. The owner consents to sharing it. Students never upload.
2. **Same pipeline, processed once.** Imported files go through the same extraction, OCR and full-text indexing as CMS files, in the worker, and the result is shared. Import and processing make no CMS request and need no student credentials.
3. **Incremental re-import.** At the end of each semester the admin re-imports the folder, and only new or changed files are processed.
4. **Mapped to CMS courses.** Folder entries are mapped to CMS courses; each file carries its year or semester. Thesis and internship material form their own category.
5. **A separate tool, CMS first.** `search_archive(query, course?, kind?)` returns only relevant hits, each labelled "student archive, may be outdated" with its year or semester. Its description tells the AI to prefer the CMS and to use the archive mainly for past exams and quizzes, or when the CMS has nothing.
6. **Duplicates hidden.** Archive files that duplicate a CMS file are hidden.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Import once into the hosted server, for all students** | Processed once; only relevant hits reach the AI; every student benefits | Needs an admin import path, storage and re-imports | **Chosen** ("option 1") |
| B: Per-student attachments | No server work | Each student needs the files; whole files are attached and waste tokens; no shared search | Rejected |

## Consequences

- **Positive:** Past exams and quizzes become searchable for every student with no CMS traffic. The existing pipeline is reused.
- **Negative / trade-offs:** The archive is shared content from one person and may be outdated; the label and the CMS-first tool description manage that. Storage grows with the folder. The owner removes personal data before import; the importer doesn't scan contents ([T077](../tasks/T077-archive-import.md) Q5).
- **Follow-up work:** [T075](../tasks/T075-archive-storage.md) to [T082](../tasks/T082-archive-file-reading.md) (milestone M9, after M5).

## Evidence

None. This is a product decision by the owner.

## Open points

None. The owner answered every follow-up question on 2026-12-19, approving the suggested answers ([P09](../prd/P09-student-archive.md#decided-2026-12-19)):

- **Storage:** reuse `files`, `file_pages` and `jobs` with a `source` column (`cms` or `archive`) and an `archive:<sha256>` key, plus an `archive_entries` table; originals kept once on the volume ([D12](D12-keep-originals-render-on-demand.md)). A file removed from the folder is deleted with its entry, text, images and original ([T075](../tasks/T075-archive-storage.md)).
- **Mapping:** `archive-map.yaml` at the folder root maps course folders to course codes and sets kind and year or semester per folder; nothing is guessed ([T076](../tasks/T076-archive-manifest.md)).
- **Import:** a CLI command run inside the server container against a copy of the folder on the volume, with no web admin page; P04 file types; a configurable size limit; copies of CMS material are imported and hidden; the owner removes personal data before import ([T077](../tasks/T077-archive-import.md)). Added by the owner on 2026-12-20: each archive file has the same 100 MB per-file limit as a CMS download ([P04](../prd/P04-file-reading.md) R13, `MAX_DOWNLOAD_BYTES`); a larger file is skipped and reported, not stored or queued ([T077](../tasks/T077-archive-import.md) Q6).
- **Re-import:** changes detected by SHA-256 ([T078](../tasks/T078-archive-incremental-reimport.md)).
- **Duplicates:** same hash or same normalised text as a CMS file, checked at search time, hidden for everyone ([T080](../tasks/T080-archive-duplicate-hiding.md)).
- **Tool:** visible for the student's own courses in any season, thesis and internship for everyone; 10 hits per page; `search` stays CMS-only ([T081](../tasks/T081-search-archive-tool.md)).
- **Reading:** `read_file` and `view_page` accept an `archiveId` ([T082](../tasks/T082-archive-file-reading.md)).

## Related

- PRDs: [P09](../prd/P09-student-archive.md), [P05](../prd/P05-search-and-sync.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D05](D05-postgres-storage-and-search.md), [D06](D06-shared-file-cache-access-rule.md), [D07](D07-hybrid-file-reading-libreoffice.md), [D09](D09-web-owns-cms-worker-has-no-credentials.md), [D12](D12-keep-originals-render-on-demand.md)
- Engineering: [architecture](../engineering/architecture.md#student-archive-flow), [data-model](../engineering/data-model.md#student-archive), [security](../engineering/security.md#student-archive)
