---
id: T077
title: Admin archive import
status: Ready
milestone: M9
related_prds: [P09, P08]
related_decisions: [D13, D09, D12]
depends_on: [T075, T076, T027]
pr: ""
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
3. Enforce the size limit decided in Q3.
4. Import or skip lecture notes and semester content that duplicate the CMS, as decided in Q4.
5. For each accepted file: store the original once as decided in [T075](T075-archive-storage.md) Q1, create its archive entry with the [T076](T076-archive-manifest.md) mapping, and queue an `extract` job ([T027](T027-job-table-and-worker.md)). The import makes no CMS request and uses no student credentials ([D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)).
6. Follow the personal-data rule decided in Q5, and update [P08](../prd/P08-privacy-and-trust.md) and the privacy page text to match.
7. Print an import report: counts and paths of imported, skipped (with the reason) and unmapped files.
8. Test with a synthetic folder of generated files (no real exams).

## Acceptance criteria

- [ ] Only the admin can run the import, through the mechanism decided in Q1; a student connection can't reach it (test).
- [ ] Importing a synthetic folder stores each accepted file once, records its course, kind and year or semester, and queues one `extract` job per file (test).
- [ ] Files of types not allowed by Q2 are skipped and listed in the import report (test).
- [ ] A folder over the limit decided in Q3 is handled as decided in Q3 (test).
- [ ] CMS-duplicate lecture notes and semester content are handled as decided in Q4 (test).
- [ ] The import makes no CMS request (test with the CMS client set to fail on any call).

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
