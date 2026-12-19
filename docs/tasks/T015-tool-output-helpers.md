---
id: T015
title: Tool output helpers
status: In Review
milestone: M2
related_prds: [P02, P04]
related_decisions: [D03]
depends_on: [T011]
pr: https://github.com/pierreofficial/mcp-giu/pull/103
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

- [x] Unit tests cover each helper. Evidence: `tests/unit/test_tool_output.py` (62 tests) covers `escape_markdown`, `code`, `heading`, `table`, `inline_id`, `tool_call`, `chunk_footer`, `cached_line`, `compose`, `error_text`, `tool_error` and `cms_errors` (each CMS and parser failure, the not-found sentence, unmapped exceptions left alone), including the rejected inputs. `list_courses` now uses the helpers and `tests/unit/test_courses_tool.py` passes unchanged. `pytest tests/unit`: 308 passed.
- [x] Error output never includes a stack trace (test). Evidence: `test_error_output_never_includes_a_stack_trace` calls two tools through an MCP client. Both raise a `requests.ConnectionError` five calls deep, with a CMS URL, a session token and a username in its message; one runs inside `cms_errors` and the other doesn't. Results: ``Error executing tool mapped: **Error `cms_unavailable`:** The CMS didn't answer. Try again later.`` and `Error executing tool crashed`, with no traceback, file, line, function name or exception text. `test_cms_errors_map_failures_and_drop_the_original` checks that each mapped error has no `__cause__` and a suppressed context.
- [x] The chunk footer is correct for first, middle and last chunks (test). Evidence: `test_chunk_footer_first_middle_and_last_chunks` (pages 1–20, 21–40 and 41–50 of 50: two copy-ready `Next` calls, then `End of file.`), `test_chunk_footer_without_a_known_total`, `test_chunk_footer_for_a_single_item`, `test_chunk_footer_rejects_inconsistent_chunks` (a missing or extra `Next` call, ranges past the total) and `test_compose_puts_the_cached_line_then_the_footer_last`.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Confirm the error codes in design-system (`not_found`, `ambiguous`, `auth_invalid`, `too_many_attempts`, `rate_limited`, `cms_unavailable`, `cms_paused`, `layout_changed`, `still_processing`). They are marked proposed. | Answered | Approved as is. (2026-12-19) |
