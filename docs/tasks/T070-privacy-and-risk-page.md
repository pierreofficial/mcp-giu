---
id: T070
title: Privacy and risk page
status: Blocked
milestone: M8
related_prds: [P08]
related_decisions: [D04]
depends_on: [T053]
pr: ""
issue: 71
---

# T070: Privacy and risk page

**Related:** [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [design-system: privacy page](../engineering/design-system.md#privacy-page)  
**Depends on:** [T053](T053-login-page.md)

## What

Publish the privacy and risk page: what is stored and for how long, the stored-hash risk, that content goes to the student's AI provider, how to disconnect and delete.

## Why

Required before launch ([P08](../prd/P08-privacy-and-trust.md)).

## How

1. Write it from [P08](../prd/P08-privacy-and-trust.md) and design it per [design-system](../engineering/design-system.md#privacy-page).
2. Add the operator and contact details decided in Q1 and Q2.
3. Run the legal review decided in Q3.

## Acceptance criteria

- [ ] The page covers every item in P08.
- [ ] It is linked from the login page.
- [ ] It works on a phone-sized screen.

## Blockers

None.

## Open questions

| # | Question | Status | Answer |
|---|---|---|---|
| Q1 | Who is named as the operator on the privacy page? | Open | |
| Q2 | What is the contact channel for privacy and deletion requests? ([P08](../prd/P08-privacy-and-trust.md#open-questions)) | Open | |
| Q3 | Is a legal review of the privacy page needed, and by whom? ([P08](../prd/P08-privacy-and-trust.md#open-questions)) | Open | |
