---
id: T073
title: Beta launch
status: Blocked
milestone: M8
related_prds: [P01, P12]
related_decisions: []
depends_on: [T069, T070, T071, T072, T067, T104, T105, T106, T107, T108]
pr: ""
issue: 74
---

# T073: Beta launch

**Related:** [P01](../prd/P01-product-overview.md), [P12](../prd/P12-public-website.md)  
**Engineering:** [operations: launch checklist](../engineering/operations.md#launch-checklist), [operations: known risks](../engineering/operations.md#known-risks)  
**Depends on:** [T069](T069-production-deployment.md), [T070](T070-privacy-and-risk-page.md), [T071](T071-student-guide.md), [T072](T072-client-compatibility-check.md), [T067](T067-make-repo-public.md), [T104](T104-landing-page-and-site-design.md), [T105](T105-generated-tools-reference.md), [T106](T106-example-prompts-and-faq.md), [T107](T107-server-links-to-website.md), [T108](T108-website-custom-domain.md)

## What

Give a small beta group of students access and watch the known risks before the public launch.

## Why

The known risks (CMS load, university reaction) can only be tested in a beta (plan section 9).

## How

1. Invite the beta group with a link to the website, which has the guides, the privacy page and the support contact ([P12](../prd/P12-public-website.md)).
2. Watch CMS errors, 401s and request rates against the caps.

## Acceptance criteria

- [ ] The beta group is using production.
- [ ] No unresolved alert from the beta period.

## Blockers

- The beta group is not chosen ([P01](../prd/P01-product-overview.md#open-questions)).

## Open questions

None.
