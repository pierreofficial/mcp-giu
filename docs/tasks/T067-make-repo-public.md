---
id: T067
title: Make the repository public
status: Done
milestone: M8
related_prds: [P08]
related_decisions: []
depends_on: [T066]
pr: ""
issue: 68
---

# T067: Make the repository public

**Related:** [P08](../prd/P08-privacy-and-trust.md)  
**Engineering:** [security: before the repository goes public](../engineering/security.md#before-the-repository-goes-public)  
**Depends on:** [T066](T066-security-review.md)

> **Note (2026-12-20):** The owner made the repository public before the [T066](T066-security-review.md) security review. T066 is still open and should still be completed.

## What

Switch the GitHub repository to public.

## Why

Planned for launch, after the security review (plan section 10).

## How

1. Confirm [T066](T066-security-review.md) is Done.
2. Change the visibility and check secret scanning and branch protection.

## Acceptance criteria

- [x] The repository is public.
- [x] Secret scanning is on.

## Blockers

None.

## Open questions

None.
