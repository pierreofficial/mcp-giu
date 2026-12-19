---
id: T002
title: Docker image with LibreOffice
status: In Progress
milestone: M1
related_prds: [P04]
related_decisions: [D03, D07, D09]
depends_on: [T001]
pr: ""
issue: 3
---

# T002: Docker image with LibreOffice

**Related:** [P04](../prd/P04-file-reading.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md), [D07](../tdr/D07-hybrid-file-reading-libreoffice.md), [D09](../tdr/D09-web-owns-cms-worker-has-no-credentials.md)  
**Engineering:** [architecture](../engineering/architecture.md)  
**Depends on:** [T001](T001-project-skeleton.md)

## What

Build one Docker image that contains the app and headless LibreOffice. The same image runs the `web` process and the `worker` process; the command selects which.

## Why

The plan uses one image for both processes and needs LibreOffice for slide images ([D07](../tdr/D07-hybrid-file-reading-libreoffice.md)). Dev runs the same Linux image as production.

## How

1. Write a `Dockerfile` on a Python 3.12 Linux base that installs the project with `uv`.
2. Install LibreOffice headless in the image.
3. Make the entry point accept the process to run (`web` or `worker`). The worker entry point can be a stub until [T027](T027-job-table-and-worker.md).
4. Keep secrets out of the image: no `.env` copied, no credentials at build time.

## Acceptance criteria

- [ ] The image builds locally.
- [ ] `soffice --headless --version` runs inside the image.
- [ ] `uv run pytest` passes inside the image.
- [ ] No secret or `.env` file is in the image.

## Blockers

None.

## Open questions

None.
