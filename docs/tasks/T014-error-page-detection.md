---
id: T014
title: CMS error-page detection
status: In Review
milestone: M2
related_prds: [P02]
related_decisions: [D01]
depends_on: [T008]
pr: "https://github.com/pierreofficial/mcp-giu/pull/96"
issue: 15
---

# T014: CMS error-page detection

**Related:** [P02](../prd/P02-courses-and-content.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: error page detection](../engineering/cms-reference.md#error-page-detection)  
**Depends on:** [T008](T008-cms-ntlm-client.md)

## What

Detect the CMS's "does not exist" page (served with HTTP 200) and raise a not-found error instead of parsing it.

## Why

Missing pages must be reported as not found, not as empty results (plan section 4c).

## How

1. Implement the check described in [cms-reference](../engineering/cms-reference.md#error-page-detection) in the `cms` module.
2. Run it on every HTML response before any parser.
3. Add a synthetic `does_not_exist` fixture and a test.
4. Every variant of the generic error page raises not found (Q1): add a synthetic fixture of the error page for an unknown course ID and a test.

## Acceptance criteria

- [x] The synthetic "does not exist" page raises not found (test). Evidence: `tests/unit/test_cms_error_page.py::test_error_page_raises_not_found[does_not_exist]` serves `tests/fixtures/cms/error_page/does_not_exist.html` from `FakeCms`; `CmsClient.get` raises `NotFound` (code `not_found`); `test_user_context_raises_not_found_and_keeps_the_session` shows the same through `UserContext.cms_get`, without invalidating the session. `pytest tests/unit`: 188 passed.
- [x] A normal page passes through unchanged (test). Evidence: `test_normal_page_passes_through_unchanged` (the home page text is returned as-is), `test_error_text_in_a_normal_page_passes` ("An error has occurred" in an announcement without `#lasterror2`) and `test_non_html_response_is_not_checked`. `pytest tests/unit`: 188 passed.
- [x] The synthetic error page without "does not exist" (unknown course ID) also raises not found (test, Q1). Evidence: `test_error_page_raises_not_found[unhandled_exception]` with `tests/fixtures/cms/error_page/unhandled_exception.html`. `pytest tests/unit`: 188 passed.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | The live CMS (checked 2026-12-19) serves one generic HTTP 200 error page: "An error has occurred" in `div.text-danger` and the .NET exception in `div#lasterror2`. A missing `.aspx` file shows "The file '...' does not exist.", but a course page with an unknown course ID shows the same page with an unhandled exception and no "does not exist" text. Should every generic error page raise not found, or only the "does not exist" variant (and what do the others raise)? | Answered | Every generic error page raises `NotFound` (`not_found`), whatever its message; it is detected by its structure (the "An error has occurred" heading and `#lasterror2`), and the exception text is never kept. (2026-12-19) |
