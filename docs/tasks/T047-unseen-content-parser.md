---
id: T047
title: Home page unseen-content parser
status: Ready
milestone: M5
related_prds: [P03]
related_decisions: [D01]
depends_on: [T013, T014]
pr: ""
issue: 48
---

# T047: Home page unseen-content parser

**Related:** [P03](../prd/P03-announcements-notifications.md), [D01](../tdr/D01-http-scraping-with-ntlm.md)  
**Engineering:** [cms-reference: open items](../engineering/cms-reference.md#open-items)  
**Depends on:** [T013](T013-live-smoke-test.md), [T014](T014-error-page-detection.md)

## What

Document the markup of the home page's unseen-content list and write its parser.

## Why

`overview` shows unseen content from the home page; its markup isn't documented yet ([cms-reference](../engineering/cms-reference.md#open-items)).

## How

1. Inspect the home page with the [live-cms-testing skill](../../.github/skills/live-cms-testing/SKILL.md). Reading must not mark anything seen.
2. Document the selectors in cms-reference and close the open item.
3. Write the parser and synthetic fixtures with the add-cms-parser skill.

## Acceptance criteria

- [ ] cms-reference documents the unseen list and the open item is closed.
- [ ] The parser passes on synthetic fixtures, including `layout_changed`.
- [ ] No request marks content seen (allow-list test).

## Blockers

None.

## Open questions

None.
