---
id: D12
title: Keep original downloads and render pages on demand
status: Accepted
date: 2026-12-19
deciders: pierreofficial
related_prds: [P04, P08]
supersedes: D06 point 5 (and the matching sentence in D05)
superseded_by: null
---

# D12: Keep original downloads and render pages on demand

## Context

[D06](D06-shared-file-cache-access-rule.md) (point 5) and [D05](D05-postgres-storage-and-search.md) said original downloads are deleted after text extraction, keeping only derived text and images. That left an open question in [P04](../prd/P04-file-reading.md#open-questions), [D06](D06-shared-file-cache-access-rule.md#open-points) and [D07](D07-hybrid-file-reading-libreoffice.md#open-points): are page and slide images rendered for every page at extraction time, or only when `view_page` asks for a page?

- Rendering every page eagerly costs CPU and storage for pages nobody looks at. Most reads are text only ([D07](D07-hybrid-file-reading-libreoffice.md)).
- Rendering on demand needs the original file. If the original is deleted, a later render needs a new download, and only the web process, during a student's request, can download ([D09](D09-web-owns-cms-worker-has-no-credentials.md)).

The owner decided this on 2026-12-19 ([T037](../tasks/T037-pdf-page-rendering.md) Q1).

## Decision

We **keep each original download** on the shared volume and **render page and slide images on demand**.

1. The original is stored **once per file URL** in the shared file cache, not per user, and is kept permanently like the derived text ([D06](D06-shared-file-cache-access-rule.md) points 1–4 still apply, including the access rule).
2. When `view_page` asks for a page with no image yet, the web process queues a `render` job for that page. The worker renders it from the kept original. No CMS request is needed.
3. This supersedes [D06](D06-shared-file-cache-access-rule.md) point 5 ("original downloads are deleted after extraction") and the matching sentence in [D05](D05-postgres-storage-and-search.md).

**Amended 2026-12-24 (owner decision): important pages are drawn in advance** ([T145](../tasks/T145-lecture-images-with-text.md), [D07](D07-hybrid-file-reading-libreoffice.md)).

- When the worker has no job, it takes one stored file at a time, chooses its important pages and draws them from the kept original, so `read_file` can attach them. All other pages are still drawn on demand.
- There is one image per page, shared by `read_file` and `view_page`, at the size `view_page` always had. It is a PNG, or a JPEG of quality 85 when that is under 70% of the PNG's size.
- The work stops between two short steps when a job arrives, so a student's new file waits for at most the step in progress. It runs in a child process at the lowest CPU priority. LibreOffice does too.
- Limits: 200 images a file, 5 minutes to choose a file's pages, 60 seconds for one page, 3 attempts a file without progress. What a limit leaves out is listed by `read_file`, not dropped.
- Files stored before this change are done the same way, newest first, without CMS requests, and stay readable meanwhile.
- **Amended 2026-12-25** ([T147](../tasks/T147-images-per-part.md)): `read_file` waits up to 8 seconds when the worker is about to choose or draw the pages it returns. It queues nothing and changes no order.
- **Amended 2026-12-27 (owner request): pages a student waits for are drawn first** ([T149](../tasks/T149-fast-page-images.md)). In production a `view_page` call took 7.9 s (p50) and 20.7 s (p95): a page waited for the running OCR batch, and each page then started its own process.
  - The worker has a **page lane**: a thread that takes only `render` jobs, all queued pages of one document together, and draws them in a child process that is already started. OCR and the images drawn in advance are paused meanwhile, because the container has one CPU.
  - A new file's first 8 important images are drawn **before its OCR**, or between two of its OCR pages, once its text is stored. This applies to a file a student opened in the last 15 minutes. The other images are still drawn when the worker has no job.
  - The web process tells the worker about a new job with a Postgres notification, so neither side waits for the next poll. Polling every second stays as the fallback.

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Keep originals, render on demand** | Renders only pages someone asks for; no new download; the worker stays credential-free | Originals use disk space | **Chosen** |
| B: Delete originals, render every page eagerly | Less disk for originals | Renders many pages nobody views; slower extraction; more CPU | Rejected |
| C: Delete originals, download again on demand | Least disk | Extra CMS traffic; a render needs a live student request in the web process | Rejected |

## Consequences

- **Positive:** Less CPU and image storage. `view_page` for a new page needs no CMS request, and for an important page it usually needs no drawing either (since 2026-12-24).
- **Negative / trade-offs:** The volume grows with the originals, and with the images of important pages, about 0.3 MB each. Storage size needs monitoring ([operations](../engineering/operations.md#monitoring)).
- **Follow-up work:** [T028](../tasks/T028-file-store-tables.md), [T029](../tasks/T029-file-download-in-web.md), [T037](../tasks/T037-pdf-page-rendering.md), [T038](../tasks/T038-pptx-slide-rendering.md) and [T040](../tasks/T040-view-page-tool.md) follow this decision.

## Evidence

None. This is a judgement call by the owner.

## Open points

None.

Resolved (2026-12-19):
- `view_page` images are PNG at about 150 DPI, with the long side about 1600 px; PPTX slides are scaled to the same long side. ([D07](D07-hybrid-file-reading-libreoffice.md#open-points), [T037](../tasks/T037-pdf-page-rendering.md) Q2)

## Related

- PRDs: [P04](../prd/P04-file-reading.md), [P08](../prd/P08-privacy-and-trust.md)
- TDRs: [D05](D05-postgres-storage-and-search.md), [D06](D06-shared-file-cache-access-rule.md), [D07](D07-hybrid-file-reading-libreoffice.md), [D09](D09-web-owns-cms-worker-has-no-credentials.md)
- Engineering: [data-model](../engineering/data-model.md#shared-file-cache), [architecture](../engineering/architecture.md#file-reading-flow)
