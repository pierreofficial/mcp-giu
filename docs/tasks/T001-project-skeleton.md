---
id: T001
title: Python project skeleton
status: In Progress
milestone: M1
related_prds: [P01]
related_decisions: [D03]
depends_on: []
pr: ""
issue: 2
---

# T001: Python project skeleton

**Related:** [P01](../prd/P01-product-overview.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md)  
**Engineering:** [architecture: planned code layout](../engineering/architecture.md#planned-code-layout), [dev-setup](../engineering/dev-setup.md)  
**Depends on:** none

## What

Create the Python project: a `uv` project on Python 3.12, the source package following the planned code layout, `pytest` wired up, and a `.gitignore` that ignores `.env` files.

## Why

Every later task needs a place to put code and run tests. The stack (Python 3.12, `uv`, `pytest`) is decided in [D03](../tdr/D03-python-fastmcp-streamable-http.md) and the plan's testing section.

## How

1. Create the `uv` project with Python 3.12 and the official `mcp` SDK as the first dependency.
2. Create the package folders from [architecture: planned code layout](../engineering/architecture.md#planned-code-layout). Update that section if the layout changes.
3. Add `pytest` as a dev dependency and one placeholder test.
4. Add `.gitignore` entries for `.env*`, virtual environments and caches.
5. Replace the planned commands in [dev-setup](../engineering/dev-setup.md) with the real ones.

## Acceptance criteria

- [ ] `uv sync` succeeds on a clean clone.
- [ ] `uv run pytest` runs and passes the placeholder test.
- [ ] `.env` files are ignored by git.
- [ ] dev-setup lists the real commands.

## Blockers

None.

## Open questions

None.
