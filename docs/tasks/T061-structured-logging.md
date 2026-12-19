---
id: T061
title: Structured logs without secrets
status: In Progress
milestone: M7
related_prds: [P08]
related_decisions: [D04]
depends_on: [T006]
pr: ""
issue: 62
---

# T061: Structured logs without secrets

**Related:** [P08](../prd/P08-privacy-and-trust.md), [D04](../tdr/D04-nt-hash-vault-per-connection-key.md)  
**Engineering:** [security: logging rules](../engineering/security.md#logging-rules)  
**Depends on:** [T006](T006-config-and-secret-types.md)

## What

Structured logging for web and worker that never contains passwords, hashes, keys, tokens, cookies or CMS content, with a test that fails if a secret appears.

## Why

Secrets never appear in logs in plain form ([security](../engineering/security.md#logging-rules)).

## How

1. Configure structured logs following the logging rules.
2. Add a test that runs a full login and tool call with known fake secrets and scans all log output for them.

## Acceptance criteria

- [ ] The scrub test passes and fails if a secret is logged deliberately.
- [ ] Logs contain no CMS page content.

## Blockers

None.

## Open questions

None.
