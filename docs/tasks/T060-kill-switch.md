---
id: T060
title: Kill switch
status: Ready
milestone: M7
related_prds: [P01]
related_decisions: [D08]
depends_on: [T004, T008]
pr: ""
issue: 61
---

# T060: Kill switch

**Related:** [P01](../prd/P01-product-overview.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [operations: kill switch](../engineering/operations.md#kill-switch), [data-model: settings](../engineering/data-model.md#settings)  
**Depends on:** [T004](T004-database-access-and-migrations.md), [T008](T008-cms-ntlm-client.md)

## What

One setting that pauses all CMS traffic; tools return `cms_paused`.

## Why

If the university asks, all traffic must stop at once (plan section 4c).

## How

1. Add the `settings` table and a `cms_paused` flag.
2. The CMS client checks the flag before every request.
3. Document how to switch it in [operations](../engineering/operations.md#kill-switch).

## Acceptance criteria

- [ ] With the switch on, no CMS request is sent and tools return `cms_paused` (test).
- [ ] Switching it off restores traffic without a restart (test).

## Blockers

None.

## Open questions

None.
