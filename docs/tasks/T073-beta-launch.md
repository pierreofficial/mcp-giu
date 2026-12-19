---
id: T073
title: Beta launch
status: Blocked
milestone: M8
related_prds: [P01]
related_decisions: []
depends_on: [T069, T070, T071, T072, T067]
pr: ""
issue: 74
---

# T073: Beta launch

**Related:** [P01](../prd/P01-product-overview.md)  
**Engineering:** [operations: launch checklist](../engineering/operations.md#launch-checklist), [operations: known risks](../engineering/operations.md#known-risks)  
**Depends on:** [T069](T069-production-deployment.md), [T070](T070-privacy-and-risk-page.md), [T071](T071-student-guide.md), [T072](T072-client-compatibility-check.md), [T067](T067-make-repo-public.md)

## What

Give a small beta group of students access and watch the known risks before the public launch.

## Why

The known risks (CMS load, university reaction) can only be tested in a beta (plan section 9).

## How

1. Invite the beta group.
2. Watch CMS errors, 401s and request rates against the caps.

## Acceptance criteria

- [ ] The beta group is using production.
- [ ] No unresolved alert from the beta period.

## Blockers

- The beta group is not chosen ([P01](../prd/P01-product-overview.md#open-questions)).

## Open questions

None.
