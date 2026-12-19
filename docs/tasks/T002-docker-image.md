---
id: T002
title: Docker image with LibreOffice
status: In Review
milestone: M1
related_prds: [P04]
related_decisions: [D03, D07, D09]
depends_on: [T001]
pr: "https://github.com/pierreofficial/mcp-giu/pull/85"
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

- [x] The image builds locally. Evidence: `docker build -t mcp-giu:test .` on a fresh checkout of the branch succeeded in about 55 s (Docker 29.4.2, linux/amd64, GitHub-hosted `ubuntu-latest`; the development machine had no running Docker engine). Base `python:3.12-slim-trixie`; image 892 MB on disk.
- [x] `soffice --headless --version` runs inside the image. Evidence: `docker run --rm mcp-giu:test soffice --headless --version` printed `LibreOffice 26.8.3.1 680(Build:1)`.
- [x] `uv run pytest` passes inside the image. Evidence: `docker run --rm --network none mcp-giu:test uv run pytest -v` (Python 3.12.16, as the non-root `app` user, no network): `5 passed`, no warnings, including `tests/unit/test_entrypoint.py` for `mcp-giu web`, `mcp-giu worker` and the usage error.
- [x] No secret or `.env` file is in the image. Evidence: canary files `.env`, `.env.local` and `src/giu_cms_mcp/.env` (holding `GIU_PASSWORD=T002-CANARY-<run id>`) were put in the build context before the build; in `docker export` of the container filesystem no `.env` path exists and the canary occurs 0 times; `/app` holds only `pyproject.toml`, `uv.lock`, `.python-version`, `src/`, `tests/` and `.venv/`; a secret-pattern grep of `/app` (outside `.venv`) found nothing; `docker inspect` env and `docker history` contain no credential and no build argument.

## Blockers

None.

## Open questions

None.
