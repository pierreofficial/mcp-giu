---
id: T050
title: Isolation test suite
status: Ready
milestone: M5
related_prds: [P08]
related_decisions: [D06]
depends_on: [T041, T042, T044, T045]
pr: ""
issue: 51
---

# T050: Isolation test suite

**Related:** [P08](../prd/P08-privacy-and-trust.md), [D06](../tdr/D06-shared-file-cache-access-rule.md)  
**Engineering:** [testing: security and isolation tests](../engineering/testing.md#security-and-isolation-tests), [security: isolation](../engineering/security.md#isolation)  
**Depends on:** [T041](T041-per-user-cache.md), [T042](T042-file-access-rule.md), [T044](T044-search-tool.md), [T045](T045-announcement-change-tracking.md)

## What

Add a test suite with two fake users that calls every tool and proves neither ever sees the other's cache, announcement history, search results or files.

## Why

Per-user data must never be visible to another student; M5 is done only when isolation tests pass.

## How

1. Use the fake CMS with two accounts that see different courses and files.
2. Call every tool as each user and assert no leak.
3. Run in CI.

## Acceptance criteria

- [ ] The suite covers every tool.
- [ ] It fails if a `user_id` filter is removed (checked by a deliberate break once).
- [ ] It passes in CI.

## Blockers

None.

## Open questions

None.
