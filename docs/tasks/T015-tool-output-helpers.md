---
id: T015
title: Tool output helpers
status: In Progress
milestone: M2
related_prds: [P02, P04]
related_decisions: [D03]
depends_on: [T011]
pr: ""
issue: 16
---

# T015: Tool output helpers

**Related:** [P02](../prd/P02-courses-and-content.md), [P04](../prd/P04-file-reading.md), [D03](../tdr/D03-python-fastmcp-streamable-http.md)  
**Engineering:** [design-system: mcp tool output conventions](../engineering/design-system.md#mcp-tool-output-conventions)  
**Depends on:** [T011](T011-stdio-dev-mode.md)

## What

Add shared helpers that every tool uses: Markdown headings and tables, inline IDs, the error format with stable codes, the chunk footer with a "Next" call, and the "cached N min ago" line.

## Why

Consistent output lets the AI chain tools reliably. The plan requires chunking with a "next" pointer; [design-system](../engineering/design-system.md#mcp-tool-output-conventions) defines the format.

## How

1. Implement helpers for headings, tables, ID formatting (`contentId: 1234`) and Markdown escaping.
2. Implement the error formatter with the approved codes in [design-system](../engineering/design-system.md#errors) (Q1).
3. Implement the chunk footer (always last, total when known, copy-ready next call, `End of ...` on the last chunk).
4. Update design-system if anything changes.

## Acceptance criteria

- [ ] Unit tests cover each helper.
- [ ] Error output never includes a stack trace (test).
- [ ] The chunk footer is correct for first, middle and last chunks (test).

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Confirm the error codes in design-system (`not_found`, `ambiguous`, `auth_invalid`, `too_many_attempts`, `rate_limited`, `cms_unavailable`, `cms_paused`, `layout_changed`, `still_processing`). They are marked proposed. | Answered | Approved as is. (2026-12-19) |
