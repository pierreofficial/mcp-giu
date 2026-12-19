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

## Options considered

| Option | Pros | Cons | Verdict |
|---|---|---|---|
| **A: Keep originals, render on demand** | Renders only pages someone asks for; no new download; the worker stays credential-free | Originals use disk space | **Chosen** |
| B: Delete originals, render every page eagerly | Less disk for originals | Renders many pages nobody views; slower extraction; more CPU | Rejected |
| C: Delete originals, download again on demand | Least disk | Extra CMS traffic; a render needs a live student request in the web process | Rejected |

## Consequences

- **Positive:** Less CPU and image storage. `view_page` for a new page needs no CMS request.
- **Negative / trade-offs:** The volume grows with the originals. Storage size needs monitoring ([operations](../engineering/operations.md#monitoring)).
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
