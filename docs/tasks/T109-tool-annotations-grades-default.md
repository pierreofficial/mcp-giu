---
id: T109
title: Read-only tool annotations and grades box ticked by default
status: In Review
milestone: M13
related_prds: [P08, P11, P12]
related_decisions: [D16, D17]
depends_on: [T093]
pr: "https://github.com/pierreofficial/mcp-giu/pull/243"
issue: 242
---

# T109: Read-only tool annotations and grades box ticked by default

**Related:** [P08](../prd/P08-privacy-and-trust.md) (D12), [P11](../prd/P11-student-portal.md) (R9, R13, Q2), [P12](../prd/P12-public-website.md) (R8), [D16](../tdr/D16-portal-access.md) (decision 7, amended), [D17](../tdr/D17-static-website-on-azure-static-web-apps.md) (backlog)  
**Engineering:** [design-system: annotations](../engineering/design-system.md#annotations), [design-system: login and consent page](../engineering/design-system.md#login-and-consent-page), [design-system: privacy page](../engineering/design-system.md#privacy-page)  
**Depends on:** [T093](T093-get-midterm-results.md)

## What

Two owner requests from the [D17](../tdr/D17-static-website-on-azure-static-web-apps.md) backlog, approved as one task:

- Every MCP tool carries tool annotations that mark it read-only (`readOnlyHint: true`, `destructiveHint: false`), so AI apps can let the student approve the tools once instead of on every call.
- The "Let my assistant read my grades" box on the consent page is ticked when the page opens. The student can untick it, and grade access follows exactly what the form sends.

## Why

- Students are asked "Allow / Always allow" for each tool. With the annotations, Claude groups the tools under "Read-only tools", where the student can choose "Always allow" once, and ChatGPT treats them as read actions, which its App Directory submission requires ([P12](../prd/P12-public-website.md) R8, R10). The server can't approve calls for the client: the choice stays with the student.
- The owner decided that grade access is offered by default at sign-in, with opt-out (option B), instead of opt-in ([D16](../tdr/D16-portal-access.md) decision 7, amended 2026-12-21).

## How

1. Add `tools/annotations.py` with `READ_ONLY` (`readOnlyHint` true, `destructiveHint` false, `idempotentHint` true, `openWorldHint` true) for tools that read the CMS or the portal, and `READ_ONLY_LOCAL` (the same with `openWorldHint` false) for `search` and `search_archive`, which only read the server's own index and archive (Q1).
2. Register every tool with `@server.tool(annotations=...)`. In `tools/files.py` only the decorator lines change, to keep the overlap with [T101](T101-worker-priority-chunked-ocr.md) small.
3. Add a test that lists the server's tools and fails if one has no annotations, isn't read-only or is destructive.
4. On the consent page, show a new form with the grades box ticked. After a submit (an error or a check already running), show the box as it was sent. The backend keeps recording exactly what was sent: unticked means no grade access. No migration; students who signed in before keep their stored choice until they sign in again (Q2).
5. Update the box's hint in English and Arabic: untick it to keep grades private; connect again without it to turn access off later.
6. Update the docs that describe the box as unticked or opt-in: [design-system](../engineering/design-system.md#login-and-consent-page), [P08](../prd/P08-privacy-and-trust.md) D12, [P11](../prd/P11-student-portal.md) R9, R13 and Q2, [D16](../tdr/D16-portal-access.md) decision 7 (an amendment), [T093](T093-get-midterm-results.md), the privacy page plan in [T070](T070-privacy-and-risk-page.md), the roadmap and the data model. Document the annotations in the design system, the architecture, the README, the [add-mcp-tool skill](../../.github/skills/add-mcp-tool/SKILL.md) and the FAQ plan in [T106](T106-example-prompts-and-faq.md), and mark both [D17](../tdr/D17-static-website-on-azure-static-web-apps.md) backlog items done. Nowhere may the docs say the server approves calls itself.

## Acceptance criteria

- [x] Every registered tool has annotations with `readOnlyHint: true` and `destructiveHint: false`, and `idempotentHint` and `openWorldHint` set (`tests/unit/test_tool_annotations.py::test_every_registered_tool_is_annotated_read_only`, which fails on `main`).
- [x] The consent page opens with the grades box ticked (`test_the_grades_box_is_ticked_on_a_new_form`).
- [x] A sign-in with the box unticked gives no grade access, and a refused attempt shows the box unticked again (`test_grade_access_is_off_when_the_student_unticks_the_box`); a ticked box still turns it on (`test_ticking_the_grades_box_turns_grade_access_on`).
- [x] No migration: `users.grade_access_at` is unchanged, and each sign-in still sets or clears it.
- [x] The English and Arabic hints say how to keep grades private, and the docs listed in How step 6 describe the box as ticked by default with opt-out; none says the server approves calls.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Which annotations does each tool get? | Answered | Owner, 2026-12-21: all tools read-only and not destructive; `idempotentHint` and `openWorldHint` as fits each tool. Every tool is idempotent (a repeated call has no further effect); `openWorldHint` is true for tools that read the CMS or the portal, false for `search` and `search_archive`. |
| Q2 | How is the grades box ticked by default (option A: grade access on for everyone; option B: the box pre-ticked, the student can untick it)? | Answered | Owner, 2026-12-21: option B. The box is ticked when the page opens; the backend records exactly what was sent; no migration, and existing students keep their stored choice until they reconnect. |
