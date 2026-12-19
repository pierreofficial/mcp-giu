---
id: T078
title: Incremental archive re-import
status: Ready
milestone: M9
related_prds: [P09]
related_decisions: [D13]
depends_on: [T077]
pr: ""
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

- [ ] A re-import of a synthetic folder with one unchanged, one changed, one new and one removed file queues jobs only for the changed and new files (test).
- [ ] The removed file is handled as decided in [T075](T075-archive-storage.md) Q2 (test).
- [ ] A moved file with unchanged content is handled as decided in Q1 (test).
- [ ] The import report shows the new, changed, unchanged and removed counts.

## Blockers

None. The questions it waited for were answered on 2026-12-19.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | How is a new or changed file detected? Suggested: by the SHA-256 of its content. The same hash as an existing entry means unchanged; if only the path changed, update the path and mapping without reprocessing. A new hash is processed as a new file, and the old version at that path is treated as removed ([T075](T075-archive-storage.md) Q2). | Answered | Approved as suggested (owner, 2026-12-19): by the SHA-256 of its content. The same hash as an existing entry means unchanged; if only the path changed, update the path and mapping without reprocessing. A new hash is processed as a new file, and the old version at that path is treated as removed ([T075](T075-archive-storage.md) Q2). |
