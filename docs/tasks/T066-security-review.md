---
id: T066
title: Security review
status: Blocked
milestone: M8
related_prds: [P08]
related_decisions: [D04, D08]
depends_on: [T064]
pr: ""
issue: 67
---

# T066: Security review

**Related:** [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md), [D08](../tdr/D08-read-only-request-allow-list.md)  
**Engineering:** [security: before the repository goes public](../engineering/security.md#before-the-repository-goes-public)  
**Depends on:** [T064](T064-staging-deployment.md)

## What

Run the security review of the code, the infrastructure and the git history before the repository goes public.

## Why

The repository becomes public before launch, only after a security review (plan section 10).

## How

1. Follow [security: before the repository goes public](../engineering/security.md#before-the-repository-goes-public).
2. Scan the whole git history for secrets and personal data.
3. Fix or record every finding.

## Acceptance criteria

- [ ] Every checklist item is done and recorded.
- [ ] No secret or personal data in the history.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Who performs the security review? | Open | |
