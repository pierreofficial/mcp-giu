---
id: T068
title: Domain and HTTPS
status: Blocked
milestone: M8
related_prds: [P07]
related_decisions: [D11]
depends_on: [T064]
pr: ""
issue: 69
---

# T068: Domain and HTTPS

**Related:** [P07](../prd/P07-student-login-and-onboarding.md), [D11](../tdr/D11-hosting-region-and-provider.md)  
**Engineering:** [operations: hosting](../engineering/operations.md#hosting)  
**Depends on:** [T064](T064-staging-deployment.md)

## What

Point the chosen domain at production with automatic TLS (Caddy or the provider's).

## Why

Students add the server URL as a custom connector; it needs a stable HTTPS domain.

## How

1. Register the domain, set DNS, enable automatic TLS.
2. Use it as the OAuth issuer URL.

## Acceptance criteria

- [ ] The domain serves the server over HTTPS with a valid certificate.

## Blockers

- The domain name is not chosen ([D11](../tdr/D11-hosting-region-and-provider.md)).

## Open questions

None.
