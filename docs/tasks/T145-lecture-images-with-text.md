---
id: T145
title: Important lecture drawings reach the AI with the text
status: In Progress
milestone: M10
related_prds: [P04, P10]
related_decisions: [D06, D07, D12, D14]
depends_on: [T144]
pr: ""
issue: 354
---

# T145: Important lecture drawings reach the AI with the text

**Related:** [P04](../prd/P04-file-reading.md), [P10](../prd/P10-file-reading-quality.md) (R13), [D06](../tdr/D06-shared-file-cache.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D12](../tdr/D12-keep-originals-render-on-demand.md), [D14](../tdr/D14-compact-complete-file-reading.md)  
**Engineering:** [data-model: shared file cache](../engineering/data-model.md#shared-file-cache), [design-system: pages and slides](../engineering/design-system.md#pages-and-slides)  
**Depends on:** [T144](T144-complete-file-reading.md)

## What

`read_file` attaches the images of the important pages of the part it returns, next to their text, so an explanation doesn't miss a drawing because the assistant didn't open it.

## Why

Owner request, for lectures of every faculty. In the 14 days before 2026-12-23 production answered 130 `read_file` calls and 2 `view_page` calls: a note that a page has a drawing isn't enough.

## How

1. The worker chooses the important pages of every stored file and draws them, when it has no job.
2. `read_file` attaches up to 3 of the images that are ready, and lists the other pages with `view_page` calls. It never waits.

## Acceptance criteria

- [ ] See issue #354.

## Blockers

None.

## Open questions

None.
